"""Phase 12 commands.

studio assemble <project> [--dry-run]           timeline preview, or build a new draft (local FFmpeg, no spending)
studio final status <project>                   assemblies, states, checks, staleness
studio final approve <project> <ASM>            OWNER ONLY (terminal confirmation; or the dashboard)
studio final request-changes <project> <ASM> --feedback "..."   OWNER ONLY
studio final export <project> <ASM>             copy the owner-approved bytes to outputs/ with an audit report
studio audio-plan <project>                     measure + propose an OPT-IN mix plan (nothing applied)
studio production start|pause|stop|resume|status|next <project>
studio controller status | run-once | authorize (OWNER ONLY) | revoke
"""

import json

from .errors import StudioError


def _p(o):
    print(json.dumps(o, indent=2, default=str, ensure_ascii=False))


def cmd_assemble(s, a):
    from .delivery import assemble as A, timeline as T
    if a.dry_run:
        print(T.preview_text(T.compile_timeline(s, a.project)))
        return
    r = A.assemble(s, a.project, actor="cli")
    print(f"{r['uid']}: {r['state']} ({r['render']['mode']}: {r['render']['why']})")
    for c in r["qc"]["checks"]:
        print(f"  {c['status']:<15} {c['check']:<32} {str(c['detail'])[:110]}")


def cmd_final(s, a):
    from .delivery import assemble as A, final as F
    from .human import confirm_in_terminal
    if a.fcmd == "status":
        A.refresh_staleness(s, a.project)
        for r in A.list_assemblies(s, a.project):
            print(f"{r['uid']}  #{r['assembly_no']} {r['variant']:<14} {r['state']:<24} {r['output_ref'] or ''}")
        return
    if a.fcmd == "export":
        _p(F.export(s, a.uid, actor="cli"))
        return
    pkg = F.review_package(s, a.uid)
    if a.fcmd == "approve":
        if not pkg["can_approve"]:
            raise StudioError("NOT_READY", "; ".join(pkg["reasons"]))
        desc = [f"FINAL APPROVAL of {a.uid} ({a.project})", f"draft bytes {pkg['output_sha256']}",
                f"inputs {pkg['inputs_sha256']}", "You confirm you personally checked:"] + \
            [f"  - {c['detail']}" for c in pkg["attest"]]
        conf = confirm_in_terminal(pkg["subject"], "\n".join(desc))
        _p(F.approve_final(s, a.uid, conf, attest={c["check"]: True for c in pkg["attest"]})["state"])
    elif a.fcmd == "request-changes":
        conf = confirm_in_terminal(F.changes_subject(s, a.uid), f"Request changes to {a.uid}: {a.feedback}")
        print("feedback", F.request_final_changes(s, a.uid, conf, feedback=a.feedback))


def cmd_audio_plan(s, a):
    from .delivery import audio_post, load_profile
    an = audio_post.analyze(s, a.project)
    _p({"analysis": an, "proposal": audio_post.propose(an, profile=load_profile(s.root)),
        "note": "nothing was applied; a variant is built only when someone explicitly opts in"})


def cmd_production(s, a):
    from .controller import production as P
    if a.pcmd in ("start", "resume"):
        _p(P.set_state(s, a.project, "running", actor="cli"))
        _p(P.advance(s, a.project, actor="cli"))
    elif a.pcmd in ("pause", "stop"):
        _p(P.set_state(s, a.project, "paused" if a.pcmd == "pause" else "stopped", actor="cli"))
    elif a.pcmd == "status":
        _p({"state": P.get_state(s, a.project), "next": P.next_step(s, a.project), "events": P.events(s, a.project, 10)})
    elif a.pcmd == "next":
        _p(P.next_step(s, a.project))


def cmd_controller(s, a):
    from pathlib import Path
    from .controller import adapter as C, production as P
    if a.ccmd == "status":
        _p(C.status(s))
    elif a.ccmd == "run-once":
        ad = C.get_adapter(s)
        if ad.mode == "manual":
            print("Manual queue: open Claude Code in this folder and run `studio tasks next` (live automation is not "
                  "authorized).")
            return
        _p(ad.process_next(s, worker_id="cli"))
    elif a.ccmd == "resume-after-limit":
        _p(P.set_state(s, P.CONTROLLER, "running", actor="cli"))
    elif a.ccmd in ("authorize", "revoke"):
        from .human import confirm_in_terminal
        p = Path(s.root) / "config" / "controller.json"
        cfg = C.load_config(s.root)
        if a.ccmd == "authorize":
            sub = "controller-authorize:claude_cli:" + (a.words or "")[:60]
            conf = confirm_in_terminal(sub, "Allow the dashboard to run the official Claude Code CLI (`claude -p`) "
                                            "with YOUR subscription login for queued tasks (fixed prompts, restricted "
                                            "tools, no API key). Your words: " + (a.words or ""))
            cfg["mode"] = "claude_cli"
            cfg["live_cli"].update(enabled=True, authorized_by_owner={"words": a.words, "channel": conf.channel,
                                                                      "at": s.now_iso()})
        else:
            cfg["mode"] = "manual"
            cfg["live_cli"].update(enabled=False, authorized_by_owner=None)
        p.write_text(json.dumps(cfg, indent=1) + "\n", encoding="utf-8")
        _p(C.status(s))


def register(sub):
    x = sub.add_parser("assemble", help="assemble approved segments into a draft advertisement")
    x.add_argument("project")
    x.add_argument("--dry-run", action="store_true")
    x.set_defaults(fn=cmd_assemble)
    f = sub.add_parser("final", help="final review, approval (owner) and export").add_subparsers(dest="fcmd",
                                                                                                 required=True)
    y = f.add_parser("status"); y.add_argument("project"); y.set_defaults(fn=cmd_final)  # noqa: E702
    for name in ("approve", "export", "request-changes"):
        y = f.add_parser(name); y.add_argument("project"); y.add_argument("uid")  # noqa: E702
        if name == "request-changes":
            y.add_argument("--feedback", required=True)
        y.set_defaults(fn=cmd_final)
    x = sub.add_parser("audio-plan", help="measure loudness and propose an opt-in audio mix plan")
    x.add_argument("project")
    x.set_defaults(fn=cmd_audio_plan)
    pr = sub.add_parser("production", help="start/pause/stop/resume automatic preparation of work")
    pr.add_argument("pcmd", choices=["start", "pause", "stop", "resume", "status", "next"])
    pr.add_argument("project")
    pr.set_defaults(fn=cmd_production)
    c = sub.add_parser("controller", help="how 'waiting for Claude' tasks are processed")
    c.add_argument("ccmd", choices=["status", "run-once", "authorize", "revoke", "resume-after-limit"])
    c.add_argument("--words", help="authorize: the owner's own words, recorded verbatim")
    c.set_defaults(fn=cmd_controller)
