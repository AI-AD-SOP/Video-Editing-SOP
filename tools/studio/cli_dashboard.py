"""`studio dashboard`, `studio tasks ...` and `studio worker` (Phase 11).

studio dashboard [--port 8765] [--no-browser] [--synthetic-owner]
    Starts the local dashboard on 127.0.0.1 and opens a ONE-TIME sign-in link in your normal browser. Owner decisions
    in the browser are allowed only when YOU start it in your own interactive terminal (or, for an isolated synthetic
    studio, with --synthetic-owner). Otherwise the page is view-only. Ctrl+C stops it.
studio tasks list|next|show|start|done|block|fail|cancel   the work queue (Claude picks up 'waiting for Claude' tasks)
studio worker [--once]                                       run queued LOCAL tasks without the dashboard
"""

import json
import sys
import time

from .errors import StudioError


def cmd_dashboard(s, a):
    from . import Studio
    from .dashboard.server import start
    from .human import is_interactive
    from .learning.store import is_production_root
    root = s.root
    s.close()
    synthetic = not is_production_root(root)
    if a.synthetic_owner:
        if not synthetic:
            raise StudioError("NOT_SYNTHETIC", "--synthetic-owner only works for an isolated synthetic studio "
                              "(STUDIO_HOME=examples/...)")
        owner = True
    else:
        owner = is_interactive(sys.stdin)
    srv, state, url = start(lambda: Studio(root), port=a.port, owner=owner, synthetic=synthetic, root=root,
                            open_browser=not a.no_browser)
    if a.print_url:
        print(url, flush=True)
    if not owner:
        print("NOTE: view-only session (not started from your own interactive terminal). Approvals are disabled.")
    try:
        while not state.stop.is_set():
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("Stopping the dashboard (queued work stays queued and resumes next time).")
    finally:
        state.stop.set()
        srv.shutdown()
        srv.server_close()


def _p(o):
    print(json.dumps(o, indent=2, default=str, ensure_ascii=False))


def cmd_tasks(s, a):
    from .dashboard import tasks as T
    if a.tcmd == "list":
        for t in T.list_tasks(s, a.project, a.status):
            print(f"{t['uid']}  {t['status']:<22} {t['executor']:<10} {t['project'] or '-':<28} {t['kind']:<24} "
                  f"{t['updated_at']}  {t['error'] or ''}")
    elif a.tcmd == "next":
        ts = [t for t in T.list_tasks(s, status="waiting_for_controller")]
        if not ts:
            print("No tasks are waiting for Claude.")
            return
        t = ts[-1]
        _p({**t, "how": "start it (`studio tasks start`), do the work with the normal skills and gates, then "
                        "`studio tasks done <uid> --note ...` (or block/fail with the reason)"})
    elif a.tcmd == "show":
        _p(T.get(s, a.uid))
    elif a.tcmd == "start":
        _p(T.transition(s, a.uid, "running", actor="claude-controller"))
    elif a.tcmd == "done":
        _p(T.transition(s, a.uid, "completed", actor="claude-controller", result={"note": a.note}))
    elif a.tcmd == "block":
        _p(T.transition(s, a.uid, "blocked", actor="claude-controller", error=a.reason))
    elif a.tcmd == "fail":
        _p(T.transition(s, a.uid, "failed", actor="claude-controller", error=a.reason))
    elif a.tcmd == "cancel":
        _p(T.cancel(s, a.uid, actor="cli"))


def cmd_worker(s, a):
    from .dashboard import tasks as T
    n = T.recover(s)
    if n:
        print(f"re-queued {n} interrupted local task(s)")
    print(f"ran {T.run_worker(s, max_tasks=1 if a.once else None)} local task(s)")


def register(sub):
    x = sub.add_parser("dashboard", help="open the local production dashboard in your browser")
    x.add_argument("--port", type=int, default=8765)
    x.add_argument("--no-browser", action="store_true")
    x.add_argument("--print-url", action="store_true", help="print the one-time sign-in link")
    x.add_argument("--synthetic-owner", action="store_true", help="owner session for an isolated SYNTHETIC studio")
    x.set_defaults(fn=cmd_dashboard)
    t = sub.add_parser("tasks", help="the dashboard work queue").add_subparsers(dest="tcmd", required=True)
    y = t.add_parser("list"); y.add_argument("--project"); y.add_argument("--status"); y.set_defaults(fn=cmd_tasks)  # noqa: E702
    t.add_parser("next", help="the oldest task waiting for Claude").set_defaults(fn=cmd_tasks)
    for name in ("show", "start", "cancel"):
        y = t.add_parser(name); y.add_argument("uid"); y.set_defaults(fn=cmd_tasks)  # noqa: E702
    y = t.add_parser("done"); y.add_argument("uid"); y.add_argument("--note", default=""); y.set_defaults(fn=cmd_tasks)  # noqa: E702
    for name in ("block", "fail"):
        y = t.add_parser(name); y.add_argument("uid"); y.add_argument("--reason", required=True)  # noqa: E702
        y.set_defaults(fn=cmd_tasks)
    x = sub.add_parser("worker", help="run queued local dashboard tasks")
    x.add_argument("--once", action="store_true"); x.set_defaults(fn=cmd_worker)  # noqa: E702
