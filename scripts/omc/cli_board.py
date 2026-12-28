import argparse
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

from omc import board, registry
from omc.captain import current_captain
from omc.config import default_home


def _ints(value: str) -> list[int]:
    try:
        return [int(p) for p in value.split(",") if p.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected comma-separated integers, got {value!r}") from None


def _out(obj) -> int:
    print(json.dumps(obj, indent=2))
    return 0


def _ctx(args) -> tuple[Path, str]:
    d = board.plan_dir(args.repo, args.plan)
    if args.board_command != "init" and not (d / board.CHECKLIST).exists():
        raise board.BoardError(
            f"plan {args.plan} has no board; run: omc board init --plan {args.plan} --title <title>"
        )
    return d, datetime.now().isoformat(timespec="seconds")


def _registered(args, result) -> int:
    home = Path(args.home).expanduser() if args.home else default_home()
    try:
        registry.register(home, args.repo, date.today().isoformat())
    except OSError as exc:
        print(f"warning: could not register repo: {exc}", file=sys.stderr)
    return _out(result)


def _with_waiting(checklist: dict) -> list[dict]:
    return [{**i, "waiting": board.waiting_on(checklist, i)} for i in checklist["items"]]


def cmd_init(args) -> int:
    d, now = _ctx(args)
    cl = board.init(d, args.plan, args.title, now, captain=current_captain(os.environ, now))
    return _registered(args, {"plan": cl["plan"], "title": cl["title"], "finished": cl["finished"]})


def cmd_item_add(args) -> int:
    d, now = _ctx(args)
    item = board.add_item(d, args.title, now, status=args.status, tags=args.tag or (),
                          waits_on=args.waits_on or (), note=args.note,
                          captain=current_captain(os.environ, now))
    return _registered(args, item)


def cmd_item_set(args) -> int:
    d, now = _ctx(args)
    item = board.set_item(d, args.id, now, status=args.status, add_tags=args.tag or (),
                          remove_tags=args.untag or (), waits_on=args.waits_on,
                          note=args.note, title=args.title,
                          captain=current_captain(os.environ, now))
    return _registered(args, item)


def cmd_item_list(args) -> int:
    d, _ = _ctx(args)
    items = _with_waiting(board.read_checklist(d))
    return _out([i for i in items if args.status in (None, i["status"])])


def cmd_worker_add(args) -> int:
    d, now = _ctx(args)
    worker = board.add_worker(d, args.name, now, role=args.role, harness=args.harness,
                              model=args.model, effort=args.effort, kind=args.kind,
                              where=args.where, session=args.session, items=args.item or ())
    return _registered(args, worker)


def cmd_worker_set(args) -> int:
    d, now = _ctx(args)
    worker = board.set_worker(d, args.name, now, state=args.state, items=args.item or (),
                              outcome=args.outcome, where=args.where)
    return _registered(args, worker)


def cmd_finish(args) -> int:
    d, now = _ctx(args)
    cl = board.finish(d, now, captain=current_captain(os.environ, now))
    return _registered(args, {"plan": cl["plan"], "title": cl["title"], "finished": cl["finished"]})


def cmd_show(args) -> int:
    d, _ = _ctx(args)
    cl = board.read_checklist(d)
    return _out({
        "plan": cl["plan"], "title": cl["title"], "finished": cl["finished"],
        "items": _with_waiting(cl), "workers": board.read_workers(d)["workers"],
    })


def register(sub) -> None:
    p = sub.add_parser("board", help="read and write plan state")
    bsub = p.add_subparsers(dest="board_command", required=True)

    def leaf(parent, name, func, help_=None):
        sp = parent.add_parser(name, help=help_)
        sp.add_argument("--repo", type=Path, default=Path("."))
        sp.add_argument("--home", type=Path)
        sp.add_argument("--plan", required=True)
        sp.set_defaults(func=func)
        return sp

    init = leaf(bsub, "init", cmd_init, "create the plan's board files")
    init.add_argument("--title", required=True)

    item = bsub.add_parser("item", help="add, change or list items")
    isub = item.add_subparsers(dest="item_command", required=True)
    add = leaf(isub, "add", cmd_item_add)
    add.add_argument("--title", required=True)
    add.add_argument("--waits-on", type=_ints)
    add.add_argument("--status", choices=board.STATUSES, default="new")
    add.add_argument("--tag", action="append")
    add.add_argument("--note", default="")
    iset = leaf(isub, "set", cmd_item_set)
    iset.add_argument("id", type=int)
    iset.add_argument("--status", choices=board.STATUSES)
    iset.add_argument("--tag", action="append")
    iset.add_argument("--untag", action="append")
    iset.add_argument("--waits-on", type=_ints)
    iset.add_argument("--note")
    iset.add_argument("--title")
    ilist = leaf(isub, "list", cmd_item_list)
    ilist.add_argument("--status", choices=board.STATUSES)

    worker = bsub.add_parser("worker", help="record or change workers")
    wsub = worker.add_subparsers(dest="worker_command", required=True)
    wadd = leaf(wsub, "add", cmd_worker_add)
    wadd.add_argument("name")
    wadd.add_argument("--role", required=True)
    wadd.add_argument("--harness", required=True)
    wadd.add_argument("--model", required=True)
    wadd.add_argument("--effort", default="default")
    wadd.add_argument("--kind", choices=board.KINDS, default="subagent")
    wadd.add_argument("--where", default="")
    wadd.add_argument("--session", default="")
    wadd.add_argument("--item", type=int, action="append")
    wset = leaf(wsub, "set", cmd_worker_set)
    wset.add_argument("name")
    wset.add_argument("--state", choices=board.WORKER_STATES)
    wset.add_argument("--item", type=int, action="append")
    wset.add_argument("--outcome")
    wset.add_argument("--where")

    leaf(bsub, "finish", cmd_finish, "mark the plan finished")
    leaf(bsub, "show", cmd_show, "print the whole plan state")
