"""`studio provider ...` commands (Phase 8, Revana).

READ-ONLY (local files/database, no network):  config, models, estimate, validate, preview, references, uploads,
                                              tasks, task, spend, unresolved
LIVE, NOT BILLABLE (network; needs --live):    check-auth, credits, resume (status polling + download only)
OWNER ONLY (interactive terminal):            set-key (hidden input), reconcile (uncertain submissions)
BILLABLE:                                     none here. Paid generation happens only inside the pipeline
                                              (studio.pipeline.generate_segment) after the gate and budget guard.
"""

import json
from pathlib import Path

from . import credentials
from .errors import StudioError
from .human import confirm_in_terminal


def _p(o):
    print(json.dumps(o, indent=2, default=str, ensure_ascii=False))


def _reg(s):
    from .revana import registry
    return registry.load(s.root)


def _need_live(a):
    if not a.live:
        raise StudioError("LIVE_FLAG_REQUIRED", "this command contacts the provider; add --live (only with the owner's "
                                                "authorization for live account checks)")


def cmd_config(s, a):
    reg = _reg(s)
    cfg = s.budget.load_config()
    _p({"provider": "revana", "registry_version": reg["registry_version"], "verified_on": reg["verified_on"],
        "preferred_video_model": "seedance-2.5", "credential": credentials.key_status(s.root, s.environ),
        "paid_generation_enabled": cfg["paid_generation_enabled"], "max_credits_per_request": cfg["max_credits_per_request"],
        "unresolved_capabilities": reg["unresolved"],
        "note": "Revana is the media-generation provider only; Claude Code's own model/endpoint is unchanged."})


def cmd_models(s, a):
    reg = _reg(s)
    if a.model:
        _p(reg["models"][a.model])
        return
    for name, m in reg["models"].items():
        print(f"{name:32} {m['kind']:6} preferred={m.get('preferred')} production={m.get('authorized_for_production')} "
              f"live_verified={m.get('live_verified')}  ({m['source']})")


def cmd_set_key(s, a):
    credentials.interactive_set_key(s.root)


def _client(s):
    from .revana.provider import RevanaVideoProvider
    return RevanaVideoProvider(s)._client()


def _balance(s):
    return f"${_client(s).credits() * 0.005:.2f}"


def cmd_check_auth(s, a):
    _need_live(a)
    try:
        bal = _balance(s)
        print(f"Authentication OK (key {credentials.key_status(s.root, s.environ).get('masked')}). Balance: {bal}.")
    except StudioError as e:
        raise StudioError(e.code, credentials.redact(e.message))


def cmd_credits(s, a):
    _need_live(a)
    print(_balance(s))


def _build(s, a):
    from .revana.request import build_video_request
    b = s.conn.execute("SELECT brief_sha256 FROM generation_briefs WHERE project=? AND segment_index=? ORDER BY id DESC "
                       "LIMIT 1", (a.project, a.segment)).fetchone()
    return build_video_request(s.root, a.project, a.segment, brief_sha256=b["brief_sha256"] if b else None,
                               model=a.model)


def cmd_estimate(s, a):
    r = _build(s, a)
    _p({"model": r["model"], "mode": r.get("mode"), "estimate": r.get("estimate"), "conflicts": r["conflicts"],
        "notes": r.get("notes")})


def cmd_validate(s, a):
    r = _build(s, a)
    print(f"{r.get('segment_id')}: mode {r.get('mode')} ({r.get('mode_reason')})")
    for n in r.get("notes", []):
        print(f"  note: {n}")
    for c in r["conflicts"]:
        print(f"  CONFLICT: {c}")
    for alt in r.get("alternatives", []):
        print(f"  alternative: {alt}")
    if r["conflicts"]:
        raise StudioError("REQUEST_INVALID", f"{len(r['conflicts'])} conflict(s); nothing would be sent")
    print("  valid (dry run; nothing was sent)")


def cmd_preview(s, a):
    r = _build(s, a)
    from .revana import registry
    body = r.get("body", {})
    ep = registry.load(s.root)["endpoints"]
    _p({"DRY_RUN": "nothing sent", "endpoint": f"POST {ep['base_url']}{ep['create_task']['path']}", "body": body,
        "references_to_upload": r.get("slots"), "estimate": r.get("estimate"), "conflicts": r["conflicts"]})


def cmd_references(s, a):
    r = _build(s, a)
    _p({"mode": r.get("mode"), "slots": r.get("slots"), "alternatives": r.get("alternatives")})


def cmd_uploads(s, a):
    q = "SELECT uid, project, asset_ref, file_type, file_size, duration_seconds, uploaded_at, expires_at, status FROM provider_uploads"
    rows = s.conn.execute(q + (" WHERE project=?" if a.project else "") + " ORDER BY id",
                          (a.project,) if a.project else ()).fetchall()
    _p([dict(r) for r in rows])


def cmd_tasks(s, a):
    rows = s.conn.execute("SELECT uid, project, segment_index, category, model, mode, state, provider_task_id, "
                          "credits_estimated, credits_consumed, updated_at FROM provider_tasks"
                          + (" WHERE project=?" if a.project else "") + " ORDER BY id",
                          (a.project,) if a.project else ()).fetchall()
    _p([dict(r) for r in rows])


def cmd_task(s, a):
    from .revana import tasks as T
    t = T.get(s, a.uid)
    t["request_json"] = credentials.redact(t["request_json"])[:3000] + "..."
    t["result_json"] = credentials.redact(t["result_json"] or "")
    _p({"task": t, "events": T.events(s, a.uid)})


def cmd_unresolved(s, a):
    from .revana import tasks as T
    _p([{k: t[k] for k in ("uid", "project", "segment_index", "state", "provider_task_id", "error_message", "updated_at")}
        for t in T.unresolved(s, a.project)])


def cmd_spend(s, a):
    rows = s.conn.execute("SELECT id, project, segment_index, provider, model, status, estimated_micro, actual_micro, "
                          "external_task_id, created_at FROM budget_transactions"
                          + (" WHERE project=?" if a.project else "") + " ORDER BY id",
                          (a.project,) if a.project else ()).fetchall()
    out = [{**dict(r), "estimated_credits": r["estimated_micro"] / 1e6 if r["estimated_micro"] is not None else None,
            "actual_credits": r["actual_micro"] / 1e6 if r["actual_micro"] is not None else None} for r in rows]
    _p({"transactions": out, "summary": s.budget.summary()})


def cmd_resume(s, a):
    _need_live(a)
    from .pipeline import resume_generation
    from .revana.provider import RevanaVideoProvider
    v = resume_generation(s, RevanaVideoProvider(s), a.project, a.segment)
    print(f"Segment {a.segment}: version {v} downloaded and registered (GENERATED). It still needs QC and your review.")


def cmd_reconcile(s, a):
    from .revana import tasks as T
    t = T.get(s, a.uid)
    decision = "found" if a.found_task_id else "not_submitted"
    desc = (f"RECONCILE uncertain submission {a.uid} ({t['project']} segment {t['segment_index']})\n"
            f"  You checked the Logs page on revana.si and found: "
            f"{'task ' + a.found_task_id if a.found_task_id else 'NO task for this request'}\n"
            "  'not submitted' releases the held credits; 'found' resumes monitoring that task.")
    conf = confirm_in_terminal(T.reconcile_subject(a.uid, decision, a.found_task_id), desc)
    T.reconcile_uncertain(s, a.uid, conf, found_task_id=a.found_task_id, not_submitted=a.not_submitted)
    print("Recorded.")


def register(sub):
    pv = sub.add_parser("provider", help="Revana provider (Phase 8)").add_subparsers(dest="pvcmd", required=True)
    pv.add_parser("config", help="provider configuration (no secrets)").set_defaults(fn=cmd_config)
    x = pv.add_parser("models", help="verified capability registry")
    x.add_argument("--model"); x.set_defaults(fn=cmd_models)  # noqa: E702
    x = pv.add_parser("set-key", help="OWNER ONLY: store a provider API key with hidden input")
    x.set_defaults(fn=cmd_set_key)
    for name, fn in (("check-auth", cmd_check_auth), ("credits", cmd_credits)):
        x = pv.add_parser(name, help="LIVE, read-only account call (needs --live)")
        x.add_argument("--live", action="store_true"); x.set_defaults(fn=fn)  # noqa: E702
    for name, fn, h in (("estimate", cmd_estimate, "conservative cost estimate (dry run)"),
                        ("validate", cmd_validate, "validate the provider request (dry run)"),
                        ("preview", cmd_preview, "show the exact request that would be sent (dry run)"),
                        ("references", cmd_references, "references and mode the request would use (dry run)")):
        x = pv.add_parser(name, help=h)
        x.add_argument("project"); x.add_argument("segment", type=int); x.add_argument("--model")  # noqa: E702
        x.set_defaults(fn=fn)
    for name, fn in (("uploads", cmd_uploads), ("tasks", cmd_tasks), ("unresolved", cmd_unresolved), ("spend", cmd_spend)):
        x = pv.add_parser(name)
        x.add_argument("project", nargs="?"); x.set_defaults(fn=fn)  # noqa: E702
    x = pv.add_parser("task", help="one task with its event history (URLs redacted)")
    x.add_argument("uid"); x.set_defaults(fn=cmd_task)  # noqa: E702
    x = pv.add_parser("resume", help="LIVE, not billable: resume monitoring/downloading a submitted segment")
    x.add_argument("project"); x.add_argument("segment", type=int); x.add_argument("--live", action="store_true")  # noqa: E702
    x.set_defaults(fn=cmd_resume)
    x = pv.add_parser("reconcile", help="OWNER ONLY: settle an uncertain submission after checking the provider's log page")
    x.add_argument("uid"); x.add_argument("--found-task-id"); x.add_argument("--not-submitted", action="store_true")  # noqa: E702
    x.set_defaults(fn=cmd_reconcile)


__all__ = ["register"]
_ = Path
