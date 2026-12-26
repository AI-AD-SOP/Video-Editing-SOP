"""Durable work queue shared by the dashboard, the local worker and the Claude controller (Phase 11, section 10).

Every dashboard action that does work becomes a task row (`dashboard_tasks`) with an explicit status:
    queued -> running -> completed | failed | blocked | uncertain
    waiting_for_controller   needs Claude (creative or paid work); a Claude session picks it up with `studio tasks`
    waiting_for_owner        needs the owner (an approval, a grant, a sign-in)
    cancel_requested / cancelled
Duplicates are refused by a unique "active" index on the dedupe key, so two tabs, a double click or a restart cannot
start the same work twice. Worker tasks are deterministic LOCAL operations that reuse the existing services (same
guards as the CLI); nothing here calls a paid provider. Paid generation stays inside the pipeline and needs the
controller; with the real budget at zero it is blocked there anyway.

Verified dispatch options (2026-11-24): the Claude Code CLI is installed (claude.exe). Launching it programmatically
(`claude -p`, the documented non-interactive mode) would start a separate session on the owner's Claude plan; that
needs the owner's authorization, so it is NOT enabled. Controller tasks are a queued hand-off instead.
"""

import hashlib
import json

from .. import db
from ..errors import StudioError

WORKER_KINDS = {
    "inspect_segment": "Inspect the current version (technical, audio, shots, local transcript, frames)",
    "run_qc": "Build the QC report from the inspection and record it",
    "inspect_transition": "Build the transition preview with the approved previous segment",
    "plan_repairs": "Plan least-destructive repairs for open defects",
    "apply_local_repair": "Apply a FREE local repair (levels 1-2) and re-inspect",
    "render_plan": "Render the mega context and owner overview from the plan",
    "compile_plan": "Compile segment briefs from the plan",
    "validate_plan": "Run deterministic plan validation and readiness",
    "analyze_reference": "Analyse a locally supplied reference ad (research only)",
    "assemble": "Assemble the approved segments into a draft advertisement and run the full-ad checks (local FFmpeg)",
    "audio_analysis": "Measure loudness per segment and propose an opt-in audio mix plan (nothing applied)",
}
CONTROLLER_KINDS = {
    "author_plan": "Write or revise the structured shot plan (mega context) for the locked script",
    "address_plan_feedback": "Revise the plan from the owner's feedback (never the script)",
    "address_segment_feedback": "Turn the owner's segment feedback into defects / a repair plan",
    "record_observation": "Record the evidence-backed observed ending of the approved segment",
    "generate_segment": "Generate the next segment through the pipeline (gates + budget)",
    "paid_repair": "Run a paid targeted repair through the pipeline (gates + budget)",
    "visual_review": "Independent visual QC review of the sampled frames (qc-reviewer; GPT only where routed and "
                     "authorized); records AI reviews, never human verdicts",
    "gpt_consult": "Consult GPT through the owner's ChatGPT plan where routing says it adds value",
    "complete_plan_draft": "Targeted completion of an incomplete GPT plan draft (bounded rounds)",
    "generate_character_sheet": "Generate a character sheet through the guarded asset pipeline",
}
PAID_CONTROLLER_KINDS = {"generate_segment", "paid_repair", "generate_character_sheet"}
ACTIVE = ("queued", "running", "waiting_for_controller", "waiting_for_owner", "cancel_requested")
FINAL = ("completed", "failed", "blocked", "uncertain", "cancelled")
BLOCK_CODES = {"PRE_GENERATION_GATE", "PAID_DISABLED", "CONFIG_UNAUTHORIZED", "QC_DEFECTS_OPEN", "NOT_EXECUTABLE",
               "NOT_INSPECTED", "WRONG_STATE", "ATTEMPTS_EXHAUSTED", "STALE_PLAN", "NO_PLAN", "NOT_SYNTHETIC",
               "TIMELINE_NOT_READY", "NOT_INSTALLED"}


class TaskError(StudioError):
    pass


def _key(kind, project, scope, payload):
    return f"{kind}:{project}:{scope}:" + hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def _event(studio, uid, frm, to, actor, detail=None):
    studio.conn.execute("INSERT INTO dashboard_task_events(task_uid, created_at, from_status, to_status, actor, detail) "
                        "VALUES (?,?,?,?,?,?)", (uid, studio.now_iso(), frm, to, actor, detail))


def get(studio, uid):
    r = studio.conn.execute("SELECT * FROM dashboard_tasks WHERE uid=?", (uid,)).fetchone()
    if r is None:
        raise TaskError("NOT_FOUND", f"task {uid} not found")
    d = dict(r)
    d["payload"] = json.loads(d.pop("payload_json"))
    d["result"] = json.loads(d["result_json"]) if d.get("result_json") else None
    d.pop("result_json", None)
    d["description"] = WORKER_KINDS.get(d["kind"]) or CONTROLLER_KINDS.get(d["kind"])
    return d


def enqueue(studio, kind, project, scope, payload, *, requested_by, synthetic=False):
    """Create a task, or return the already active identical one (no duplicates)."""
    if kind in WORKER_KINDS:
        executor, status = "worker", "queued"
    elif kind in CONTROLLER_KINDS:
        executor, status = "controller", "waiting_for_controller"
    else:
        raise TaskError("UNKNOWN_KIND", kind)
    key = _key(kind, project, scope, payload)
    with db.transaction(studio.conn):
        old = studio.conn.execute("SELECT uid FROM dashboard_tasks WHERE dedupe_key=? AND status IN (%s)" %
                                  ",".join("?" * len(ACTIVE)), (key, *ACTIVE)).fetchone()
        if old:
            return {**get_raw(studio, old["uid"]), "duplicate": True}
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM dashboard_tasks").fetchone()["n"]
        uid, now = f"DT-{n:06d}", studio.now_iso()
        studio.conn.execute(
            "INSERT INTO dashboard_tasks(id, uid, created_at, updated_at, project, scope, kind, executor, payload_json, "
            "status, requested_by, dedupe_key, synthetic) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n, uid, now, now, project, scope, kind, executor, json.dumps(payload), status, requested_by, key,
             int(synthetic)))
        _event(studio, uid, None, status, requested_by)
    return {**get_raw(studio, uid), "duplicate": False}


def get_raw(studio, uid):
    return get(studio, uid)


def transition(studio, uid, to, *, actor, detail=None, result=None, error=None):
    allowed = {"queued": {"running", "cancelled", "blocked"}, "running": {"completed", "failed", "blocked", "uncertain",
                                                                          "cancel_requested", "queued",
                                                                          "waiting_for_controller", "waiting_for_owner"},
               "waiting_for_controller": {"running", "cancelled", "blocked", "waiting_for_owner", "completed", "failed"},
               "waiting_for_owner": {"completed", "cancelled", "waiting_for_controller", "blocked"},
               "cancel_requested": {"cancelled", "completed", "failed", "uncertain"}}
    with db.transaction(studio.conn):
        t = studio.conn.execute("SELECT status, attempts FROM dashboard_tasks WHERE uid=?", (uid,)).fetchone()
        if t is None:
            raise TaskError("NOT_FOUND", uid)
        if to not in allowed.get(t["status"], set()):
            raise TaskError("BAD_TRANSITION", f"{uid}: {t['status']} -> {to} is not allowed")
        now = studio.now_iso()
        studio.conn.execute(
            "UPDATE dashboard_tasks SET status=?, updated_at=?, result_json=COALESCE(?, result_json), "
            "error=COALESCE(?, error), started_at=CASE WHEN ?='running' THEN ? ELSE started_at END, "
            "finished_at=CASE WHEN ? IN ('completed','failed','blocked','uncertain','cancelled') THEN ? ELSE "
            "finished_at END, attempts=attempts + CASE WHEN ?='running' THEN 1 ELSE 0 END, "
            "lease_owner=CASE WHEN ? IN ('running','cancel_requested') THEN lease_owner ELSE NULL END WHERE uid=?",
            (to, now, json.dumps(result, default=str) if result is not None else None, error, to, now, to, now, to, to,
             uid))
        _event(studio, uid, t["status"], to, actor, detail or error)
    return get(studio, uid)


def list_tasks(studio, project=None, status=None, limit=100):
    q, p = "SELECT uid FROM dashboard_tasks WHERE 1=1", []
    if project:
        q += " AND project=?"
        p.append(project)
    if status:
        q += " AND status=?"
        p.append(status)
    return [get(studio, r["uid"]) for r in studio.conn.execute(q + " ORDER BY id DESC LIMIT ?", (*p, limit))]


def cancel(studio, uid, *, actor):
    t = get(studio, uid)
    if t["status"] in ("queued", "waiting_for_controller", "waiting_for_owner"):
        return transition(studio, uid, "cancelled", actor=actor, detail="cancelled before it started")
    if t["status"] == "running":
        return transition(studio, uid, "cancel_requested", actor=actor,
                          detail="stop requested; a local step already running finishes first. An external provider "
                                 "request already submitted is NOT cancelled by this (it is resumed and reconciled)")
    raise TaskError("NOT_CANCELLABLE", f"{uid} is {t['status']}")


LEASE_SECONDS = 300


def _lease_until(studio, seconds=LEASE_SECONDS):
    from datetime import timedelta
    return (studio.now() + timedelta(seconds=seconds)).isoformat(timespec="seconds")


def claim_next(studio, executor="worker", *, worker_id="worker", kinds=None):
    """Atomically take the oldest claimable task for this executor (one active per project+scope) and LEASE it to
    `worker_id`. Worker tasks start 'queued'; controller tasks start 'waiting_for_controller'."""
    start = "queued" if executor == "worker" else "waiting_for_controller"
    kq = f" AND kind IN ({','.join('?' * len(kinds))})" if kinds else ""
    with db.transaction(studio.conn):
        r = studio.conn.execute(
            "SELECT uid, project, scope, status FROM dashboard_tasks t WHERE executor=? AND status=?" + kq +
            " AND NOT EXISTS (SELECT 1 FROM dashboard_tasks u WHERE u.status='running' AND u.project IS t.project AND "
            "u.scope=t.scope) ORDER BY id LIMIT 1", (executor, start, *(kinds or ()))).fetchone()
        if r is None:
            return None
        now = studio.now_iso()
        n = studio.conn.execute("UPDATE dashboard_tasks SET status='running', started_at=?, updated_at=?, "
                                "attempts=attempts+1, lease_owner=?, lease_expires_at=?, heartbeat_at=? WHERE uid=? AND "
                                "status=?", (now, now, worker_id, _lease_until(studio), now, r["uid"], start)).rowcount
        if n != 1:
            return None
        _event(studio, r["uid"], start, "running", worker_id)
    return get(studio, r["uid"])


def heartbeat(studio, uid, worker_id):
    """Extend the lease; False if this worker no longer owns the task (it must stop)."""
    with db.transaction(studio.conn):
        n = studio.conn.execute("UPDATE dashboard_tasks SET heartbeat_at=?, lease_expires_at=? WHERE uid=? AND "
                                "status IN ('running','cancel_requested') AND lease_owner=?",
                                (studio.now_iso(), _lease_until(studio), uid, worker_id)).rowcount
    return n == 1


def recover(studio, *, force=False):
    """After a restart: LOCAL worker tasks whose lease expired (or that predate leases) are re-queued; tasks a live
    worker still holds are left alone. Controller tasks are NEVER re-run automatically: paid ones become 'uncertain'
    (reconcile first), others return to 'waiting_for_controller'."""
    n, now = 0, studio.now_iso()
    rows = studio.conn.execute("SELECT uid, executor, kind, lease_expires_at FROM dashboard_tasks WHERE status IN "
                               "('running','cancel_requested')").fetchall()
    for r in rows:
        expired = force or r["lease_expires_at"] is None or r["lease_expires_at"] < now
        if not expired:
            continue
        with db.transaction(studio.conn):
            if r["executor"] == "worker":
                to, why = "queued", "re-queued after a restart (local, idempotent; lease expired)"
            elif r["kind"] in PAID_CONTROLLER_KINDS:
                to, why = "uncertain", ("interrupted while a paid step may have been submitted: NOT re-run; reconcile "
                                        "the provider request first (studio provider resume / reconcile)")
            else:
                to, why = "waiting_for_controller", "returned to the Claude queue after an interruption"
            studio.conn.execute("UPDATE dashboard_tasks SET status=?, updated_at=?, lease_owner=NULL, "
                                "lease_expires_at=NULL WHERE uid=?", (to, now, r["uid"]))
            _event(studio, r["uid"], "running", to, "recovery", why)
        n += 1
    return n


def run_one(studio, task):
    """Execute ONE worker task through the existing services. Returns the final task row."""
    from . import worker_ops
    try:
        result = worker_ops.run(studio, task["kind"], task["project"], task["payload"])
    except StudioError as e:
        to = "blocked" if e.code in BLOCK_CODES else "failed"
        return transition(studio, task["uid"], to, actor="worker", error=f"{e.code}: {e}")
    except Exception as e:  # noqa: BLE001 - a local failure is recorded, never hidden
        return transition(studio, task["uid"], "failed", actor="worker", error=f"{type(e).__name__}: {str(e)[:500]}")
    cur = get(studio, task["uid"])
    if cur["status"] == "cancel_requested":
        return transition(studio, task["uid"], "completed", actor="worker", result=result,
                          detail="completed before the stop request took effect")
    return transition(studio, task["uid"], "completed", actor="worker", result=result)


def run_worker(studio, *, max_tasks=None, worker_id="worker"):
    done = 0
    while max_tasks is None or done < max_tasks:
        t = claim_next(studio, worker_id=worker_id)
        if t is None:
            break
        run_one(studio, t)
        done += 1
        try:
            from ..controller.production import advance_all
            advance_all(studio, actor=worker_id)
        except StudioError:
            pass
    return done


__all__ = ["enqueue", "get", "list_tasks", "transition", "cancel", "claim_next", "recover", "run_one", "run_worker",
           "WORKER_KINDS", "CONTROLLER_KINDS", "TaskError"]
