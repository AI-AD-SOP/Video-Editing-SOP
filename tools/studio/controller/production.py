"""Production control (Phase 12 §11): one start / pause / stop / resume switch per project, and `advance()`, which
decides the NEXT SAFE STEP from stored state only and queues at most one task at a time.

Rules (the gates stay where they are; this only queues work that the gates will check again):
  * a segment that was generated gets inspected, then QC is built; checks needing a frame review go to Claude;
  * a segment awaiting approval waits for the owner (never auto-approved);
  * after the owner approves segment N, the observed ending is recorded (Claude) and must be ACCEPTED by the owner;
    only then is segment N+1 generation queued (Claude, through the pipeline: gate, budget guard, cost notice);
  * when every segment is validly approved, a draft assembly is built locally; the final approval is the owner's;
  * nothing is queued while another task of the project is active (no duplicates, no double spending);
  * a subscription usage limit pauses the controller until the owner resumes it.
"""

import json

from .. import db
from ..dashboard import tasks as T
from ..errors import StudioError

STATES = ("running", "paused", "stopped")
CONTROLLER = "_controller"


class ProductionError(StudioError):
    pass


def get_state(studio, project):
    r = studio.conn.execute("SELECT * FROM production_control WHERE project=?", (project,)).fetchone()
    return dict(r) if r else {"project": project, "state": "stopped", "updated_at": None, "updated_by": None}


def _event(studio, project, event, actor, detail=None):
    studio.conn.execute("INSERT INTO production_events(created_at, project, event, actor, detail) VALUES (?,?,?,?,?)",
                        (studio.now_iso(), project, event, actor, detail))


def set_state(studio, project, state, *, actor):
    if state not in STATES:
        raise ProductionError("BAD_STATE", f"state must be one of {STATES}")
    with db.transaction(studio.conn):
        studio.conn.execute("INSERT INTO production_control(project, state, updated_at, updated_by) VALUES (?,?,?,?) "
                            "ON CONFLICT(project) DO UPDATE SET state=excluded.state, updated_at=excluded.updated_at, "
                            "updated_by=excluded.updated_by", (project, state, studio.now_iso(), actor))
        _event(studio, project, f"state:{state}", actor)
    return get_state(studio, project)


def pause_for_limit(studio, detail):
    set_state(studio, CONTROLLER, "paused", actor="controller (usage limit)")
    with db.transaction(studio.conn):
        _event(studio, CONTROLLER, "usage_limit", "controller", detail[:400])


def is_paused_by_limit(studio):
    return get_state(studio, CONTROLLER)["state"] == "paused"


def events(studio, project, limit=50):
    return [dict(r) for r in studio.conn.execute("SELECT * FROM production_events WHERE project IN (?,?) ORDER BY id "
                                                 "DESC LIMIT ?", (project, CONTROLLER, limit))]


def _active(studio, project):
    return [dict(r) for r in studio.conn.execute(
        "SELECT uid, kind, status FROM dashboard_tasks WHERE project=? AND status IN (%s)" % ",".join("?" * len(T.ACTIVE)),
        (project, *T.ACTIVE))]


def _done_for(studio, project, kind, scope, version):
    for r in studio.conn.execute("SELECT payload_json FROM dashboard_tasks WHERE project=? AND kind=? AND scope=? AND "
                                 "status='completed'", (project, kind, scope)):
        if json.loads(r["payload_json"]).get("version") == version:
            return True
    return False


def _r(action, actor, detail, task=None):
    return {"action": action, "actor": actor, "detail": detail, "task": task}


def _queue(studio, kind, project, scope, payload, synthetic):
    t = T.enqueue(studio, kind, project, scope, payload, requested_by="production-control", synthetic=synthetic)
    return t["uid"]


def next_step(studio, project):
    """Pure decision (no writes): what should happen next, and who acts."""
    from ..delivery import assemble as A
    from ..segments import (APPROVED, AWAITING_APPROVAL, CHANGES_REQUESTED, FAILED, GENERATED, GENERATING,
                            NOT_STARTED, PLANNED, QC_IN_PROGRESS, REPAIRING)
    active = _active(studio, project)
    if active:
        return _r("wait", "system", f"task {active[0]['uid']} ({active[0]['kind']}) is {active[0]['status']}")
    if studio.budget.summary()["pending_count"]:
        return _r("reconcile", "owner", "a paid request is pending: reconcile it before anything new is submitted")
    segs = studio.segments.list(project)
    if not segs:
        return _r("plan", "claude", "no segments registered yet (plan first)")
    for s in segs:
        ok, why = studio.segments.approval_status(project, s.index)
        if ok:
            continue
        v = s.current_version
        sc = f"SEG{s.index:02d}"
        if s.state == APPROVED:
            return _r("revalidate", "owner", f"segment {s.index}: {why}")
        if s.state == GENERATED:
            from ..inspection.engine import latest_summary
            try:
                summ = latest_summary(studio, project, s.index, v)
            except StudioError:
                summ = None
            if summ:
                return _r("queue", "worker", "build the QC report", ("run_qc", sc, {"segment": s.index, "version": v}))
            return _r("queue", "worker", "inspect the new footage",
                      ("inspect_segment", sc, {"segment": s.index, "version": v}))
        if s.state == QC_IN_PROGRESS:
            from ..dashboard.api import review_package
            pkg = review_package(studio, project, s.index)
            if pkg["can_approve"]:
                return _r("owner_review", "owner", f"segment {s.index}: your checks and approval")
            if _done_for(studio, project, "visual_review", sc, v):
                return _r("blocked", "claude", f"segment {s.index}: checks still incomplete after the visual review: "
                          + "; ".join(pkg["reasons"]))
            return _r("queue", "controller", "independent visual review of sampled frames",
                      ("visual_review", sc, {"segment": s.index, "version": v}))
        if s.state == AWAITING_APPROVAL:
            return _r("owner_review", "owner", f"segment {s.index} is waiting for your review")
        if s.state == CHANGES_REQUESTED:
            if _done_for(studio, project, "address_segment_feedback", sc, v):
                return _r("blocked", "claude", f"segment {s.index}: feedback addressed; a repair decision is needed")
            return _r("queue", "controller", "turn the owner's feedback into a repair plan",
                      ("address_segment_feedback", sc, {"segment": s.index, "version": v}))
        if s.state in (GENERATING, REPAIRING):
            return _r("reconcile", "claude", f"segment {s.index} has a request in flight: resume/reconcile it")
        if s.state == FAILED:
            return _r("blocked", "claude", f"segment {s.index} failed ({s.last_error}); diagnose before retrying")
        if s.state == NOT_STARTED:
            return _r("plan", "claude", f"segment {s.index} is not planned yet")
        if s.state == PLANNED:
            if s.index > 1:
                from ..continuity.observations import current_accepted
                row, _, why_o = current_accepted(studio, project, s.index - 1)
                if row is None:
                    prev = studio.segments.get(project, s.index - 1)
                    rec = studio.conn.execute(
                        "SELECT uid FROM continuity_observations WHERE project=? AND segment_index=? AND version_no=? "
                        "AND footage_sha256=? ORDER BY id DESC LIMIT 1",
                        (project, s.index - 1, prev.approved_version, prev.approved_hash)).fetchone()
                    if rec:
                        return _r("owner_accept_observation", "owner",
                                  f"accept the recorded ending of segment {s.index - 1} ({rec['uid']})")
                    return _r("queue", "controller", f"record the observed ending of segment {s.index - 1}",
                              ("record_observation", f"SEG{s.index - 1:02d}",
                               {"segment": s.index - 1, "version": prev.approved_version}))
            from ..continuity.gate import evaluate
            fails = {c["check"]: c["detail"] for c in evaluate(studio, project, s.index).failures}
            from ..planning.state import plan_policy
            owner_checks = ("asset_approvals", "claims", "sop_integrity", "previous_approval") + (
                () if plan_policy(studio.root) == "automated_production_readiness" else ("plan_approval",))
            owner = [k for k in fails if k in owner_checks]
            if owner:
                return _r("owner_gate", "owner", "approvals needed before generation: " + ", ".join(owner))
            return _r("queue", "controller", f"generate segment {s.index} through the pipeline (cost notice)",
                      ("generate_segment", sc, {"segment": s.index}))
        return _r("blocked", "owner", f"segment {s.index} is {s.state}")
    A.refresh_staleness(studio, project)
    asm = studio.conn.execute("SELECT uid, state FROM assemblies WHERE project=? AND state NOT IN ('stale','failed') "
                              "ORDER BY id DESC LIMIT 1", (project,)).fetchone()
    if asm is None:
        return _r("queue", "worker", "assemble the approved segments into a draft", ("assemble", "delivery", {}))
    st = asm["state"]
    if st == "ready_for_owner_review":
        return _r("owner_final_review", "owner", f"final review of {asm['uid']}")
    if st == "blocked":
        return _r("blocked", "claude", f"{asm['uid']} has blocking findings: plan local fixes or a scoped repair")
    if st in ("approved", "exported"):
        return _r("done", "owner", f"{asm['uid']} is {st}")
    return _r("wait", "system", f"{asm['uid']} is {st}")


def advance(studio, project, *, actor="production-control"):
    """If the project is RUNNING, queue the next safe task (at most one). Returns the decision."""
    if get_state(studio, project)["state"] != "running":
        return _r("idle", "system", "production is not running for this project")
    d = next_step(studio, project)
    if d["action"] == "queue":
        kind, scope, payload = d["task"]
        synthetic = bool(json.loads((studio.root / "projects" / project / "project.json").read_text(
            encoding="utf-8")).get("synthetic")) if (studio.root / "projects" / project / "project.json").is_file() \
            else False
        uid = _queue(studio, kind, project, scope, payload, synthetic)
        with db.transaction(studio.conn):
            _event(studio, project, "queued", actor, f"{uid} {kind}: {d['detail']}")
        d = {**d, "queued": uid}
    return d


def advance_all(studio, *, actor="production-control"):
    out = {}
    for r in studio.conn.execute("SELECT project FROM production_control WHERE state='running' AND project!=?",
                                 (CONTROLLER,)).fetchall():
        try:
            out[r["project"]] = advance(studio, r["project"], actor=actor)
        except StudioError as e:
            out[r["project"]] = _r("error", "system", f"{e.code}: {e}")
    return out


__all__ = ["get_state", "set_state", "next_step", "advance", "advance_all", "events", "pause_for_limit",
           "is_paused_by_limit"]
