"""Persistent provider task state machine (survives restarts of Claude Code or the computer).

    prepared -> submitting -> submitted -> queued/generating -> succeeded -> downloaded
                    |              |                                |
                    |              +-> failed (provider said fail)  +-> download_failed (retry the download)
                    +-> rejected (documented rejection: no task)
                    +-> uncertain (may exist; the reservation stays held; OWNER reconciles)
    uncertain -> submitted (owner found the task id) | not_submitted (owner confirmed no task exists)
    submitted/queued/generating -> timed_out (no result after the documented 408 window / our limit; still resumable)

The intent row is written BEFORE the network call; the provider task id is written the instant it is returned.
Every transition is appended to provider_task_events.
"""

import json

from .. import db, human
from ..errors import StudioError

TERMINAL = {"downloaded", "failed", "rejected", "not_submitted"}
UNRESOLVED = {"prepared", "submitting", "submitted", "uncertain", "queued", "generating", "succeeded", "timed_out",
              "download_failed"}
ALLOWED = {
    "prepared": {"submitting", "failed"},
    "submitting": {"submitted", "rejected", "uncertain"},
    "submitted": {"queued", "generating", "succeeded", "failed", "timed_out"},
    "queued": {"queued", "generating", "succeeded", "failed", "timed_out"},
    "generating": {"generating", "succeeded", "failed", "timed_out"},
    "timed_out": {"queued", "generating", "succeeded", "failed", "timed_out"},
    "succeeded": {"downloaded", "download_failed", "failed"},
    "download_failed": {"downloaded", "download_failed", "failed"},
    "uncertain": {"submitted", "not_submitted"},
}


class TaskError(StudioError):
    pass


def create(studio, *, project, segment_index, target_version, category, provider, model, mode, request, prompt_sha,
           fingerprint, transaction_id, brief_sha, plan_sha, estimate, repair_scope=None, asset_id=None, synthetic=False):
    now = studio.now_iso()
    with db.transaction(studio.conn):
        uid = f"KT-{studio.conn.execute('SELECT COALESCE(MAX(id),0)+1 FROM provider_tasks').fetchone()[0]:05d}"
        studio.conn.execute(
            "INSERT INTO provider_tasks(uid, project, segment_index, target_version, asset_id, category, repair_scope_json, "
            "provider, model, mode, request_json, prompt_sha256, request_fingerprint, transaction_id, brief_sha256, "
            "plan_sha256, state, credits_estimated, synthetic, created_at, updated_at) VALUES "
            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'prepared',?,?,?,?)",
            (uid, project, segment_index, target_version, asset_id, category, json.dumps(repair_scope or {}), provider,
             model, mode, json.dumps(request), prompt_sha, fingerprint, transaction_id, brief_sha, plan_sha, estimate,
             int(synthetic), now, now))
        studio.conn.execute("INSERT INTO provider_task_events(task_uid, from_state, to_state, detail, created_at) "
                            "VALUES (?,?,?,?,?)", (uid, None, "prepared", "request intent recorded", now))
    return uid


def get(studio, uid):
    r = studio.conn.execute("SELECT * FROM provider_tasks WHERE uid=?", (uid,)).fetchone()
    if r is None:
        raise TaskError("NO_SUCH_TASK", uid)
    return dict(r)


def move(studio, uid, to, detail="", **fields):
    with db.transaction(studio.conn):
        t = get(studio, uid)
        if to not in ALLOWED.get(t["state"], set()):
            raise TaskError("BAD_TASK_TRANSITION", f"{uid}: {t['state']} -> {to} is not allowed")
        fields.update(state=to, updated_at=studio.now_iso())
        sets = ", ".join(f"{k}=?" for k in fields)
        studio.conn.execute(f"UPDATE provider_tasks SET {sets} WHERE uid=?", (*fields.values(), uid))
        studio.conn.execute("INSERT INTO provider_task_events(task_uid, from_state, to_state, detail, created_at) "
                            "VALUES (?,?,?,?,?)", (uid, t["state"], to, str(detail)[:1000], studio.now_iso()))
    return get(studio, uid)


def note(studio, uid, **fields):
    """Update bookkeeping fields without a state change (poll counters, next poll time)."""
    with db.transaction(studio.conn):
        fields["updated_at"] = studio.now_iso()
        sets = ", ".join(f"{k}=?" for k in fields)
        studio.conn.execute(f"UPDATE provider_tasks SET {sets} WHERE uid=?", (*fields.values(), uid))


def unresolved(studio, project=None):
    q, p = "SELECT * FROM provider_tasks WHERE state IN (%s)" % ",".join("?" * len(UNRESOLVED)), list(UNRESOLVED)
    if project:
        q += " AND project=?"
        p.append(project)
    return [dict(r) for r in studio.conn.execute(q + " ORDER BY id", p)]


def for_transaction(studio, tx_id):
    r = studio.conn.execute("SELECT * FROM provider_tasks WHERE transaction_id=? ORDER BY id DESC LIMIT 1",
                            (tx_id,)).fetchone()
    return dict(r) if r else None


def reconcile_subject(uid, decision, task_id):
    return f"provider-reconcile:{uid}:{decision}:{task_id or '-'}"


def reconcile_uncertain(studio, uid, confirmation, *, found_task_id=None, not_submitted=False):
    """OWNER ONLY. After checking the provider's task log (the Logs page on revana.si), record what really happened."""
    t = get(studio, uid)
    if t["state"] != "uncertain":
        raise TaskError("NOT_UNCERTAIN", f"{uid} is {t['state']}")
    if bool(found_task_id) == bool(not_submitted):
        raise TaskError("BAD_RECONCILIATION", "give exactly one: --found-task-id or --not-submitted")
    decision = "found" if found_task_id else "not_submitted"
    human.require(confirmation, reconcile_subject(uid, decision, found_task_id))
    if found_task_id:
        return move(studio, uid, "submitted", f"owner reconciled: task {found_task_id} exists",
                    provider_task_id=found_task_id)
    t = move(studio, uid, "not_submitted", "owner confirmed no task was created")
    if t["transaction_id"]:
        studio.budget.mark_failed(t["transaction_id"], actual_cost=0, error="owner confirmed the uncertain submission "
                                                                            "created no task")
    if t["segment_index"] and t["category"] != "character_asset":
        try:
            studio.segments.mark_generation_failed(t["project"], t["segment_index"], "uncertain submission: no task")
        except StudioError:
            pass
    return t


def events(studio, uid):
    return [dict(r) for r in studio.conn.execute("SELECT * FROM provider_task_events WHERE task_uid=? ORDER BY id",
                                                 (uid,))]


__all__ = ["create", "get", "move", "note", "unresolved", "for_transaction", "reconcile_uncertain", "events",
           "TERMINAL", "UNRESOLVED", "TaskError"]
