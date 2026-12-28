"""Both interfaces offer every view and action in omc.features, less the listed exceptions."""
import importlib.util
import re
import tempfile
import unittest
from pathlib import Path

from omc.data import Context
from omc.features import ACTIONS, EXCEPTIONS, VIEWS

HAS_TEXTUAL = importlib.util.find_spec("textual") is not None

if HAS_TEXTUAL:
    from omc_app.app import OmcApp
    from omc_app.board_view import BoardView
    from omc_app.views import LessonsView, MemoryView

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "scripts" / "omc_web" / "static"


def expected(interface: str, names: tuple[str, ...]) -> set[str]:
    return {name for name in names if (interface, name) not in EXCEPTIONS}


class TerminalParityTest(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(HAS_TEXTUAL, "needs Textual")
    async def test_terminal_has_every_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = OmcApp(Context(home=Path(tmp) / "home", folder=Path(tmp)), use_herdr=False)
            async with app.run_test():
                ids = {view.id for view in app.query("#views > *")}
        self.assertEqual(ids, {f"view-{name}" for name in expected("terminal", VIEWS)})

    @unittest.skipUnless(HAS_TEXTUAL, "needs Textual")
    def test_terminal_has_every_action(self):
        names = {re.sub(r"^(?:entry|board)\('(\w+)'\)$", r"\1", b.action) for b in OmcApp.BINDINGS}
        self.assertEqual(names, expected("terminal", ACTIONS))


    @unittest.skipUnless(HAS_TEXTUAL, "needs Textual")
    def test_terminal_actions_have_methods(self):
        missing = []
        for binding in OmcApp.BINDINGS:
            group, name = re.match(r"(?:(entry|board)\(')?(\w+)", binding.action).groups()
            # The names action_entry and action_board look up.
            if name == "focus_filter":
                targets = [(view, name) for view in (LessonsView, MemoryView, BoardView)]
            elif group == "entry":
                targets = [(view, f"{name}_entry") for view in (LessonsView, MemoryView)]
            else:
                targets = [(BoardView if group == "board" else OmcApp, f"action_{name}")]
            missing += [f"{cls.__name__}.{method}" for cls, method in targets if not hasattr(cls, method)]
        self.assertEqual(missing, [])


class PageParityTest(unittest.TestCase):
    def test_page_has_every_view(self):
        text = (STATIC / "js" / "views.js").read_text(encoding="utf-8")
        body = re.search(r"export const VIEWS = \{(.*?)\n\};", text, re.DOTALL).group(1)
        names = set(re.findall(r'^ *"?([\w-]+)"?\s*[:,]', body, re.MULTILINE))
        self.assertEqual(names, expected("web", VIEWS))

    def test_page_has_every_action(self):
        names = set()
        for path in (STATIC / "index.html", *(STATIC / "js").glob("*.js")):
            # Not after "[": a selector that looks a control up isn't a control.
            names.update(re.findall(r'(?<!\[)data-action(?:="|": ")(\w+)"', path.read_text(encoding="utf-8")))
        self.assertEqual(names, expected("web", ACTIONS))


class ExceptionsTest(unittest.TestCase):
    def test_exceptions_documented(self):
        lines = (REPO / "AGENTS.md").read_text(encoding="utf-8").splitlines()
        for (interface, name), reason in EXCEPTIONS.items():
            self.assertTrue(
                any(f"`{name}` ({interface})" in line and reason in line for line in lines),
                f"AGENTS.md doesn't list the {interface} exception {name!r}: {reason}",
            )


if __name__ == "__main__":
    unittest.main()
