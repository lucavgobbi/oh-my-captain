import json
import os
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

try:
    from starlette.testclient import TestClient
    from textual.widgets import Tree

    from omc_app.app import OmcApp
    from omc_app.board_cards import Card
    from omc_web.payloads import project_id
    from omc_web.server import create_app
except ImportError:
    raise unittest.SkipTest("web libraries or textual not installed")

from omc.board import plan_dir
from tests.demo import seed

TODAY = date(2026, 12, 26)
ORIGIN = "http://127.0.0.1:8642"
STALE_ENTRY = "File changed on disk; reloaded. Try again."
STALE_PLAN = "The plan changed on disk; try again."


class Demo:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        # The demo config scans ~/projects.
        home = mock.patch.dict(os.environ, {"HOME": str(self.root)})
        home.start()
        self.addCleanup(home.stop)
        self.ctx = seed(self.root)
        self.today = TODAY
        app = create_app(self.ctx, "k", 8642, use_herdr=False, today=lambda: self.today)
        self.client = TestClient(app, base_url=ORIGIN, follow_redirects=False, headers={"origin": ORIGIN})
        self.client.get("/", params={"key": "k"})
        projects = self.root / "projects"
        self.trail, self.recipe = projects / "trail-app", projects / "recipe-box"
        self.tid, self.rid = project_id(self.trail), project_id(self.recipe)

    def get(self, path, **params):
        response = self.client.get(path, params=params)
        self.assertEqual(response.status_code, 200, f"{path}: {response.text}")
        return response.json()

    def post(self, path, body, status=200):
        response = self.client.post(path, json=body)
        self.assertEqual(response.status_code, status, f"{path} {body}: {response.text}")
        return response.json()

    def memory(self, repo):
        return repo / ".oh-my-captain" / "memory.md"

    def files(self):
        return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def board(self, pid=None, **params):
        return self.get(f"/api/projects/{pid}/board" if pid else "/api/board", **params)


class ApiTest(Demo, unittest.TestCase):
    def test_each_view(self):
        nav = self.get("/api/nav")
        self.assertEqual(nav["title"], "oh-my-captain — trail-app")
        lessons = self.get("/api/lessons")
        self.assertEqual(lessons["groups"], ["user", "tool:claude", "tool:herdr", "tool:opencode"])
        self.assertEqual(set(lessons), {"groups", "raw", "sections"})
        self.assertEqual(
            set(lessons["sections"][0]["entries"][0]), {"raw", "text", "date", "group", "expires", "expired"}
        )
        self.assertEqual(self.get(f"/api/projects/{self.tid}/memory")["groups"], ["user", "project"])
        config = self.get("/api/config")
        self.assertIsNone(config["error"])
        self.assertEqual(
            [e["ref"] for e in config["resolved"]["roles"]["review"]], ["claude:medium", "opencode:small"]
        )
        self.assertIn("claude:medium", self.get(f"/api/projects/{self.tid}/override")["raw"])
        self.assertEqual(self.get(f"/api/projects/{self.rid}/override"), {"raw": "none"})
        self.assertEqual(len(self.get("/api/archive")["rows"][0]), 5)
        pending = self.get("/api/pending")
        self.assertIsNone(pending["error"])
        self.assertEqual(len(pending["rows"][0]), 3)
        for board in (self.board(), self.board(self.tid)):
            self.assertEqual(
                set(board), {"summary", "unreadable", "filters", "columns", "tree", "lanes", "items"}
            )
        plan = self.get(f"/api/projects/{self.tid}/plans/v2")
        self.assertEqual([f["name"] for f in plan["files"]], ["plan.md", "checklist.md", "workers.md"])
        self.assertIn("<h1>", plan["files"][0]["html"])
        self.assertEqual(
            [f["name"] for f in plan["folder"]], ["review-step-2.md", "tile-cache-notes.md"]
        )
        self.assertEqual(set(self.get("/api/themes")), {"current", "themes"})

    def test_nav_nodes(self):
        def walk(nodes):
            for node in nodes:
                yield node
                yield from walk(node["children"])

        nodes = list(walk(self.get("/api/nav")["nodes"]))
        self.assertEqual(len({n["key"] for n in nodes}), len(nodes))
        views = [n["view"] for n in nodes if n["view"]]
        self.assertIn({"name": "board-all"}, views)
        self.assertIn({"name": "plan", "project": self.tid, "plan": "v2"}, views)
        self.assertIn({"name": "memory", "project": self.rid}, views)

    def test_entry_add_edit_delete(self):
        def changed(before):
            return [p for p, body in self.files().items() if before.get(p) != body and p.suffix != ".lock"]

        before = self.files()
        self.post("/api/entries/add", {"kind": "memory", "project": self.rid, "text": " new \n one ", "group": "user"})
        self.assertEqual(changed(before), [self.memory(self.recipe)])
        self.assertTrue(self.memory(self.recipe).read_text().endswith("- [2026-12-26][user] new one\n"))

        before = self.files()
        self.post("/api/entries/edit", {
            "kind": "memory", "project": self.rid, "raw": "- [2026-12-26][user] new one",
            "section": None, "text": "two", "group": "tool:", "tool": "herdr",
        })
        self.assertEqual(changed(before), [self.memory(self.recipe)])
        self.assertIn("- [2026-12-26][tool:herdr] two", self.memory(self.recipe).read_text())

        before = self.files()
        self.post("/api/entries/delete", {"kind": "memory", "project": self.rid, "raw": "- [2026-12-26][tool:herdr] two"})
        self.assertEqual(changed(before), [self.memory(self.recipe)])
        self.assertNotIn("two", self.memory(self.recipe).read_text())

    def test_lesson_moves_only_when_another_group_is_picked(self):
        entry = self.get("/api/lessons")["sections"][0]["entries"][0]
        body = {"kind": "lesson", "raw": entry["raw"], "section": entry["group"], "text": "moved"}
        self.post("/api/entries/edit", {**body, "group": "tool:herdr"})
        sections = {s["name"]: [e["text"] for e in s["entries"]] for s in self.get("/api/lessons")["sections"]}
        self.assertIn("moved", sections["tool:herdr"])
        self.assertNotIn("moved", sections["user"])

    def test_scopeless_memory_keeps_no_scope(self):
        self.memory(self.recipe).write_text("- bare\n")
        body = {"kind": "memory", "project": self.rid, "raw": "- bare", "section": None, "text": "still bare"}
        self.post("/api/entries/edit", {**body, "group": None})
        self.assertEqual(self.memory(self.recipe).read_text(), "- still bare\n")

    def test_refused_groups_write_nothing(self):
        raw = self.get(f"/api/projects/{self.tid}/memory")["sections"][0]["entries"][0]["raw"]
        add = {"kind": "memory", "project": self.tid, "text": "x"}
        edit = {**add, "raw": raw, "section": None}
        lesson = {"kind": "lesson", "text": "x"}
        before = self.files()
        for path, body in (
            ("add", {**add, "group": "user]\n- [user] injected"}),
            ("add", {**add, "group": "tool:a\nb"}),
            ("add", {**add, "group": "tool:", "tool": "a\n- b"}),
            ("add", {**add, "group": "nope"}),
            ("add", {**add, "group": 5}),
            ("add", {**add, "group": ["user"]}),
            ("add", {**add, "group": None}),
            ("add", add),
            ("add", {**lesson, "group": "user\n## tool:x"}),
            ("add", {**lesson, "group": "new section"}),
            ("add", {**lesson, "group": None}),
            ("edit", {**edit, "group": None}),
            ("edit", {**edit, "group": "tool:x\n"}),
        ):
            error = self.post(f"/api/entries/{path}", body, 400)
            self.assertEqual(error["code"], "invalid")
        self.assertEqual(self.files(), before)

    def test_refusals(self):
        add = {"kind": "memory", "project": self.tid, "text": "x", "group": "user"}
        ignore = {"project": self.tid, "plan": "v2", "item": 1, "ignored": True, "rev": 1}
        before = self.files()
        error = self.post("/api/entries/add", {**add, "text": "  "}, 400)
        self.assertEqual(error, {"code": "invalid", "message": "Text is required."})
        gone = {**add, "raw": "- not there", "section": None}
        for path in ("edit", "delete"):
            error = self.post(f"/api/entries/{path}", gone, 409)
            self.assertEqual(error, {"code": "stale", "message": STALE_ENTRY})
        self.assertEqual(self.post("/api/ignore", ignore, 409), {"code": "stale", "message": STALE_PLAN})

        for path, body in (
            ("/api/entries/add", {**add, "project": "nope"}),
            ("/api/ignore", {**ignore, "project": "nope"}),
            ("/api/ignore", {**ignore, "plan": "v9"}),
            ("/api/ignore", {**ignore, "plan": ".."}),
            ("/api/ignore", {**ignore, "plan": "v1/../v2"}),
            ("/api/ignore", {**ignore, "plan": "v1"}),
            ("/api/ignore", {**ignore, "item": 99}),
        ):
            self.assertEqual(self.post(path, body, 404)["code"], "unknown", body)
        for path in (
            "/api/projects/nope/memory", "/api/projects/nope/board", "/api/projects/nope/override",
            f"/api/projects/{self.tid}/plans/v9", f"/api/projects/{self.tid}/plans/%2E%2E",
            f"/api/projects/{self.tid}/plans/v1%2F..%2Fv2",
        ):
            response = self.client.get(path)
            self.assertEqual((response.status_code, response.json()["code"]), (404, "unknown"), path)

        for path, body in (
            ("/api/entries/add", []),
            ("/api/entries/add", "x"),
            ("/api/entries/add", {**add, "text": 1}),
            ("/api/entries/add", {**add, "kind": "other"}),
            ("/api/entries/add", {**add, "project": 1}),
            ("/api/entries/add", {**add, "expires": "2026-02-30"}),
            ("/api/entries/add", {**add, "expires": None}),
            ("/api/entries/edit", {**add, "raw": "r"}),
            ("/api/entries/delete", {**add, "raw": None}),
            ("/api/ignore", {**ignore, "item": "1"}),
            ("/api/ignore", {**ignore, "item": True}),
            ("/api/ignore", {**ignore, "ignored": 1}),
            ("/api/ignore", {**ignore, "rev": None}),
            ("/api/theme", {"name": "nope"}),
            ("/api/theme", {"name": "ansi-dark"}),
            ("/api/theme", {}),
        ):
            self.assertEqual(self.post(path, body, 400)["code"], "invalid", body)
        self.assertEqual(self.client.post("/api/ignore", content=b"{").status_code, 400)
        self.assertEqual(self.client.post("/api/ignore", content=b"\xff").status_code, 400)
        self.assertEqual(self.files(), before)

    def test_tree_groups_and_card_workers(self):
        every = self.board()
        groups = {(g["project"], g["plan"]): g["label"] for g in every["tree"]}
        self.assertTrue(groups[(self.tid, "v2")].startswith("trail-app · v2"))
        self.assertEqual([(g["project"], g["plan"]) for g in self.board(self.tid)["tree"]], [(None, "")])
        item = every["items"][f"{self.tid}/v2/2"]
        self.assertEqual(item["card_workers"], ["▶ opencode/small picker", "▶ codex/medium review-picker"])
        self.assertEqual(every["items"][f"{self.tid}/v2/1"]["card_workers"], [])

    @unittest.skipIf(os.geteuid() == 0, "root ignores permissions")
    def test_unreadable_project_has_a_tree_group(self):
        plans = self.recipe / ".oh-my-captain" / "plans"
        plans.chmod(0)
        self.addCleanup(plans.chmod, 0o755)
        group = self.board()["tree"][-1]
        self.assertEqual(
            (group["project"], group["plan"], group["label"]), (self.rid, "", "recipe-box (unreadable)")
        )

    def test_ignore(self):
        item = self.board()["items"][f"{self.tid}/v2/1"]
        body = {"project": self.tid, "plan": "v2", "item": 1, "ignored": True, "rev": item["rev"]}
        self.post("/api/ignore", body)
        self.assertTrue(self.board()["items"][f"{self.tid}/v2/1"]["ignored"])

    def test_deleted_project(self):
        shutil.rmtree(self.recipe)
        add = {"kind": "memory", "project": self.rid, "text": "x", "group": "user"}
        self.assertEqual(self.post("/api/entries/add", add, 410)["code"], "gone")
        ignore = {"project": self.rid, "plan": "v1", "item": 1, "ignored": True, "rev": 1}
        self.assertEqual(self.post("/api/ignore", ignore, 410)["code"], "gone")
        self.assertFalse(self.recipe.exists())
        self.get("/api/nav")
        self.board()

    def test_past_midnight(self):
        def expired():
            entries = [e for s in self.get("/api/lessons")["sections"] for e in s["entries"]]
            return [e["expired"] for e in entries]

        def done():
            return self.board()["columns"][-1]["count"]

        path = self.ctx.lessons_path
        path.write_text("## user\n- [expires:2026-12-26] a\n")
        self.assertEqual(expired(), [False])
        before = done()
        self.today = date(2027, 6, 1)
        self.assertEqual(expired(), [True])
        self.assertGreater(before, 0)
        self.assertEqual(done(), 0)
        self.post("/api/entries/add", {"kind": "memory", "project": self.tid, "text": "late", "group": "user"})
        self.assertIn("- [2027-06-01][user] late", self.memory(self.trail).read_text())

    def test_bad_file_is_contained(self):
        self.memory(self.recipe).write_bytes(b"- [user] \xff\xfe\n")
        self.assertIsNotNone(self.get("/api/pending")["error"])
        self.get("/api/nav")
        self.board()
        self.get(f"/api/projects/{self.rid}/memory")
        self.get("/api/lessons")
        self.get("/api/config")

    def test_bad_plan_files_are_contained(self):
        (plan_dir(self.recipe, "v1") / "checklist.json").write_bytes(b"\xff")
        locked = self.trail / ".oh-my-captain" / "plans" / "v2" / "checklist.md"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o644)
        self.get("/api/nav")
        self.assertEqual([p["plan"] for p in self.board()["unreadable"]], ["v1"])
        self.get(f"/api/projects/{self.tid}/plans/v2")

    def test_bad_user_config_is_contained(self):
        self.ctx.user_config.write_bytes(b"\xff")
        self.assertIsNotNone(self.get("/api/config")["error"])
        self.get("/api/themes")
        self.get("/api/nav")

    def test_html_is_text(self):
        (plan_dir(self.trail, "v2") / "plan.md").write_text("<script>x</script>\n\n[a](javascript:x)\n")
        html = self.get(f"/api/projects/{self.tid}/plans/v2")["files"][0]["html"]
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertNotIn('href="javascript', html)
        path = plan_dir(self.trail, "v2") / "checklist.json"
        data = json.loads(path.read_text())
        data["items"][0]["title"] = "<img src=x>"
        path.write_text(json.dumps(data))
        self.assertEqual(self.board()["items"][f"{self.tid}/v2/1"]["title"], "<img src=x>")

    def test_themes(self):
        payload = self.get("/api/themes")
        names = [t["name"] for t in payload["themes"]]
        self.assertIn("nord", names)
        self.assertNotIn("ansi-dark", names)
        self.assertNotIn("ansi-light", names)
        self.assertEqual(payload["current"], "textual-dark")
        for theme in payload["themes"]:
            for value in theme["vars"].values():
                self.assertNotIn("auto", value)
                self.assertRegex(value, r"^(#|color-mix\(|transparent$)")
        self.post("/api/theme", {"name": "nord"})
        self.assertIn('theme = "nord"', self.ctx.user_config.read_text())
        self.assertIn("[consolidate]", self.ctx.user_config.read_text())
        self.assertEqual(self.get("/api/themes")["current"], "nord")
        self.ctx.user_config.write_text('[app]\ntheme = "ansi-light"\n')
        self.assertEqual(self.get("/api/themes")["current"], "textual-light")
        self.assertEqual(self.ctx.user_config.read_text(), '[app]\ntheme = "ansi-light"\n')

    def test_reload_finds_new_projects(self):
        shutil.copytree(self.recipe, self.root / "projects" / "new-one")
        labels = lambda: [n["label"] for n in self.get("/api/nav")["nodes"]]
        self.assertNotIn("new-one", labels())
        self.post("/api/reload", {})
        self.assertIn("new-one", labels())


class ContainedTest(Demo, unittest.TestCase):
    def test_locked_project(self):
        if os.geteuid() == 0:
            self.skipTest("root ignores permissions")
        mode = self.recipe.stat().st_mode
        self.recipe.chmod(0)
        self.addCleanup(self.recipe.chmod, mode)
        app = create_app(self.ctx, "k", 8642, use_herdr=False)  # a start with it locked
        for client in (self.client, TestClient(app, base_url=ORIGIN, headers={"origin": ORIGIN})):
            client.get("/", params={"key": "k"})
            self.assertEqual(client.post("/api/reload", json={}).status_code, 200)
            nav = client.get("/api/nav").json()
            self.assertEqual(nav["nodes"][-1]["text"], "recipe-box  (unreadable)")
            board = client.get("/api/board").json()
            self.assertEqual([p["project"] for p in board["unreadable"]], [self.rid])
            self.assertEqual(len(client.get("/api/pending").json()["rows"]), 2)

    def test_unexpected_error_is_json(self):
        app = create_app(self.ctx, "k", 8642, use_herdr=False)
        client = TestClient(app, base_url=ORIGIN, raise_server_exceptions=False)
        client.get("/", params={"key": "k"})
        with mock.patch("omc_web.payloads.nav", side_effect=RuntimeError("boom")):
            response = client.get("/api/nav")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {"code": "failed", "message": "boom"})
        self.assertIn("content-security-policy", response.headers)

    def test_wrong_shaped_config(self):
        for text in ('harness = "x"\n', 'app = "x"\n', '[consolidate]\nroots = 1\n'):
            self.ctx.user_config.write_text(text)
            for path in ("/api/config", "/api/themes", "/api/nav", "/api/pending"):
                self.get(path)
        self.ctx.user_config.write_text('app = "x"\n')
        self.assertEqual(self.post("/api/theme", {"name": "nord"}, 500)["code"], "failed")
        self.assertEqual(self.ctx.user_config.read_text(), 'app = "x"\n')

    def test_non_finite_floats_stay_valid_json(self):
        self.ctx.user_config.write_text("x = nan\ny = [inf, -inf]\n")

        def refuse(constant):
            self.fail(f"{constant} is not JSON")

        merged = json.loads(self.client.get("/api/config").text, parse_constant=refuse)["merged"]
        self.assertEqual((merged["x"], merged["y"]), ("nan", ["inf", "-inf"]))

    def test_pending_does_not_ask_herdr(self):
        with mock.patch("omc.discover.herdr_pane_cwds", return_value=[]) as herdr:
            app = create_app(self.ctx, "k", 8642)
            client = TestClient(app, base_url=ORIGIN, headers={"origin": ORIGIN})
            client.get("/", params={"key": "k"})
            herdr.reset_mock()
            rows = client.get("/api/pending").json()["rows"]
            herdr.assert_not_called()
            client.post("/api/reload", json={})
            herdr.assert_called_once()
        self.assertEqual(rows, self.get("/api/pending")["rows"])
        self.assertEqual(len(rows), 3)

    def test_edit_in_deleted_project_is_gone(self):
        raw = self.get(f"/api/projects/{self.rid}/memory")["sections"][0]["entries"][0]["raw"]
        shutil.rmtree(self.recipe)
        body = {"kind": "memory", "project": self.rid, "raw": raw, "section": None,
                "text": "x", "group": "project"}
        self.assertEqual(self.post("/api/entries/edit", body, 410)["code"], "gone")
        self.assertFalse(self.recipe.exists())


class TerminalParityTest(Demo, unittest.IsolatedAsyncioTestCase):
    def app(self):
        return OmcApp(self.ctx, today=TODAY, use_herdr=False)

    async def test_nav_matches_terminal(self):
        def terminal(node):
            group = node.allow_expand
            return (node.label.plain, group and node.is_expanded, [terminal(c) for c in node.children])

        def web(node):
            return (node["text"], node["expanded"], [web(c) for c in node["children"]])

        app = self.app()
        async with app.run_test(size=(160, 50)) as pilot:
            await pilot.pause()
            shown = [terminal(n) for n in app.query_one("#nav", Tree).root.children]
        self.assertEqual([web(n) for n in self.get("/api/nav")["nodes"]], shown)

    async def test_board_matches_terminal(self):
        def web(board):
            titles = lambda keys: [board["items"][k]["title"] for k in keys]
            return [
                titles(c["items"]) + titles([k for g in c["groups"] for k in g["items"]])
                for c in board["columns"]
            ]

        async def terminal(pilot, view):
            view._expanded = {(i.repo, i.plan) for i in view.data.items}
            view.request_render()
            await pilot.pause()
            return [[c.item.title for c in column.query(Card)] for column in view.query(".column")]

        app = self.app()
        async with app.run_test(size=(200, 60)) as pilot:
            await pilot.pause()
            every = app.query_one("#view-board-all")
            self.assertEqual(await terminal(pilot, every), web(self.board()))
            # recipe-box and garden-log both have a v1, so the repo filter has work to do.
            every.repo_filter, every.plan_filter = str(self.recipe), "v1"
            shared = {i["project"] for i in self.board(plan="v1")["items"].values()}
            self.assertGreater(len(shared), 1)
            filtered = self.board(repo=self.rid, plan="v1")
            self.assertEqual((filtered["filters"]["repo"], filtered["filters"]["plan"]), (self.rid, "v1"))
            self.assertEqual({i["project"] for i in filtered["items"].values()}, {self.rid})
            self.assertEqual(await terminal(pilot, every), web(filtered))
            self.assertEqual({i["badge"] for i in filtered["items"].values()}, {""})


if __name__ == "__main__":
    unittest.main()
