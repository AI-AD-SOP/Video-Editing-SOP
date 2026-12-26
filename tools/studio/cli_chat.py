"""Chat-first workflow commands (OD-012/OD-013). Run by Claude during a normal production chat.

studio workflow <project>                         one plain-language "where are we / what next" view
studio plan ready <project>                       record the internal production-readiness decision (not an approval)
studio review present-model <project> <MODEL> --reason "..."   suggest the video model; no clip before the answer (OD-080)
studio review present-sheet <project> <ASSET>     present the character sheet to the owner
studio review present-segment <project> <N>       present segment N (exact version, checks covered, ending)
studio review status [project]                    what is awaiting the owner + the latest owner reply
studio review approve <project> [--entry ID]      apply the owner's chat approval (verified hook record)
studio review changes <project> [--entry ID]      apply the owner's chat feedback (exact words saved)
studio review revalidate <project> --delegated    OD-066: re-approve unchanged later segments after an earlier change
studio review accept-supplied <project> <ASSET> --entry ID --name FILE   owner-supplied reference from chat
studio chat status | verify                       the hook-recorded owner message log
studio chat clean                                 OWNER ONLY: delete saved messages that prove no decision
studio deliver <project>                          copy the approved clips 01.mp4, 02.mp4 ... for CapCut
"""

import json


def _p(o):
    print(json.dumps(o, indent=2, default=str, ensure_ascii=False))


def cmd_workflow(s, a):
    from . import chat_review
    from .planning.state import plan_policy, plan_status, readiness_status
    from .status import next_action
    out = {"policy": plan_policy(s.root), "next": next_action(s, a.project)}
    try:
        ps = plan_status(s, a.project)
        out["plan"] = {"version": ps["plan_version"], "next": ps["next_action"],
                       "readiness": readiness_status(s, a.project)[1]}
    except Exception as e:  # noqa: BLE001
        out["plan"] = f"no plan yet ({e.__class__.__name__})"
    out["review"] = chat_review.status(s, a.project)
    d = s.conn.execute("SELECT uid, created_at, folder FROM segment_deliveries WHERE project=? ORDER BY id DESC LIMIT 1",
                       (a.project,)).fetchone()
    out["delivered"] = dict(d) if d else None
    _p(out)


def cmd_plan_ready(s, a):
    from .planning.state import record_production_readiness
    _p(record_production_readiness(s, a.project))


def cmd_review(s, a):
    from . import chat_review as R
    if a.rcmd == "status":
        _p(R.status(s, a.project))
    elif a.rcmd == "present-model":
        r = R.present_video_model(s, a.project, a.item, a.reason)
        print(r["displayed_text"])
        print(f"[{r['uid']}]")
    elif a.rcmd == "present-sheet":
        r = R.present_character_sheet(s, a.project, a.item)
        print(r["displayed_text"])
        print(f"[{r['uid']}]")
    elif a.rcmd == "present-segment":
        r = R.present_segment(s, a.project, int(a.item))
        print(r["displayed_text"])
        print(f"[{r['uid']}]")
    elif a.rcmd == "approve":
        _p(R.approve_delegated(s, a.project) if a.delegated else R.approve(s, a.project, entry_id=a.entry))
    elif a.rcmd == "changes":
        _p(R.request_changes(s, a.project, entry_id=a.entry))
    elif a.rcmd == "revalidate":
        if not a.delegated:
            raise SystemExit("owner: use `studio revalidate-all <project>`; Claude: --delegated (OD-066)")
        _p(R.revalidate_delegated(s, a.project))
    elif a.rcmd == "accept-supplied":
        _p(R.accept_supplied_asset(s, a.project, a.item, entry_id=a.entry, original_name=a.name))


def cmd_chat(s, a):
    from . import owner_chat
    if a.ccmd == "status":
        _p(owner_chat.status(s.root))
    elif a.ccmd == "clean":
        from .human import confirm_in_terminal
        keep, removed = owner_chat.clean_plan(s)
        conf = confirm_in_terminal(owner_chat.CLEAN_SUBJECT, f"Permanently delete {removed} saved chat messages. This "
                                   f"cannot be undone. {len(keep)} approvals and feedback messages are kept.")
        _p(owner_chat.clean(s, conf))
    else:
        ok, problems, good = owner_chat.verify_log(s.root)
        _p({"verified": ok, "entries": len(good), "problems": problems})


def cmd_deliver(s, a):
    from .delivery.segments_out import deliver_segments
    r = deliver_segments(s, a.project)
    print(f"Approved clips for CapCut: {r['clean_folder']}")
    for f in r["files"]:
        print(f"  {f['file']}  segment {f['segment']} v{f['version']}  {f['duration_seconds']:.2f} s  {f['resolution']}")
    print(f"Credits spent: {r['credits_spent_total']} ({r['paid_requests']} paid request(s), {r['paid_repairs']} "
          "repair(s)). Manifest and summary are next to the folder, not inside it.")


def register(sub, plan_sub=None):
    x = sub.add_parser("workflow", help="chat-first production status and next step")
    x.add_argument("project")
    x.set_defaults(fn=cmd_workflow)
    if plan_sub is not None:
        y = plan_sub.add_parser("ready", help="record the internal production-readiness decision (OD-012)")
        y.add_argument("project")
        y.set_defaults(fn=cmd_plan_ready)
    r = sub.add_parser("review", help="present items to the owner and apply their chat replies")
    r.add_argument("rcmd", choices=["status", "present-model", "present-sheet", "present-segment", "approve", "changes",
                                    "accept-supplied", "revalidate"])
    r.add_argument("project", nargs="?")
    r.add_argument("item", nargs="?")
    r.add_argument("--entry")
    r.add_argument("--reason", help="present-model: why this model fits the ad, in one plain sentence")
    r.add_argument("--name")
    r.add_argument("--delegated", action="store_true", help="OD-066: segment approval the owner delegated to Claude")
    r.set_defaults(fn=cmd_review)
    c = sub.add_parser("chat", help="the hook-recorded owner message log")
    c.add_argument("ccmd", choices=["status", "verify", "clean"])
    c.set_defaults(fn=cmd_chat)
    d = sub.add_parser("deliver", help="copy the approved segment clips, numbered, for CapCut")
    d.add_argument("project")
    d.set_defaults(fn=cmd_deliver)
