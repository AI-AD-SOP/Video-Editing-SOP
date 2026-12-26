"""Revisions, downstream continuity and state reconstruction.

downstream_impact(): when segment k changes (a new approved version), decide for every later segment what is now
needed: updated observations, a revised transition check, a revised brief, owner revalidation of existing footage,
renewed approval, a targeted repair, or nothing. Existing footage is reused; nothing is regenerated automatically
(OD-007). Approved footage files are never overwritten (segments.py + read-only files + hash checks).

stale_records(): everything that no longer matches what it was bound to (observations, briefs, plan/asset
approvals, segment approvals awaiting revalidation).

continuity_status(): one call that reconstructs the whole continuity state from the database and files, for a new
session after a restart or context loss, ending in the next authorized action.
"""

import json
from pathlib import Path

from ..planning.state import plan_approval_status
from .approvals import all_asset_status
from .brief import brief_freshness
from .observations import assess, current_accepted


def _load(pdir, rel):
    p = pdir / rel
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def stale_records(studio, project):
    pdir = Path(studio.root) / "projects" / project
    out = {"observations": [], "briefs": [], "plan_approval": None, "asset_approvals": [], "segment_approvals": []}
    ok, why = plan_approval_status(studio, project)
    if not ok and "not approved" not in why:
        out["plan_approval"] = why
    for aid, st in all_asset_status(studio, project).items():
        if not st["valid"] and st["approval_id"] is not None:
            out["asset_approvals"].append(f"{aid}: {st['reason']}")
        elif "UNBACKED" in st["reason"]:
            out["asset_approvals"].append(f"{aid}: {st['reason']}")
    try:
        segs = studio.segments.list(project)
    except Exception:  # noqa: BLE001
        segs = []
    for s in segs:
        if s.state == "APPROVED":
            ok_s, why_s = studio.segments.approval_status(project, s.index)
            if not ok_s:
                out["segment_approvals"].append(f"segment {s.index}: {why_s}")
        rows = studio.conn.execute("SELECT o.uid, o.version_no, o.footage_sha256, a.id AS acc FROM continuity_observations o "
                                   "LEFT JOIN observation_acceptances a ON a.observation_uid=o.uid AND a.decision='accepted' "
                                   "WHERE o.project=? AND o.segment_index=?", (project, s.index)).fetchall()
        for r in rows:
            if r["acc"] and (r["version_no"] != s.approved_version or r["footage_sha256"] != s.approved_hash):
                out["observations"].append(f"{r['uid']} (segment {s.index} v{r['version_no']}): describes footage "
                                           "that is no longer the approved version")
        b = studio.conn.execute("SELECT brief_sha256 FROM generation_briefs WHERE project=? AND segment_index=? "
                                "ORDER BY id DESC LIMIT 1", (project, s.index)).fetchone()
        if b and s.state not in ("APPROVED",):
            okb, whyb = brief_freshness(studio, project, s.index, b["brief_sha256"])
            if not okb:
                out["briefs"].append(f"segment {s.index}: {whyb}")
    return out


def downstream_impact(studio, project, changed_index):
    """What each later segment needs after segment `changed_index` changed."""
    pdir = Path(studio.root) / "projects" / project
    plan, ledger = _load(pdir, "plan/shot-plan.json"), _load(pdir, "script/ledger.json")
    out = {"changed_segment": changed_index, "segments": {}}
    row, rec, why = current_accepted(studio, project, changed_index)
    for s in studio.segments.list(project):
        if s.index <= changed_index:
            continue
        needs = []
        if s.index == changed_index + 1:
            if row is None:
                needs.append(f"updated continuity observation of segment {changed_index} ({why})")
            else:
                a = assess(plan, ledger, rec)
                bad = [d for d in a["next"] if d.category not in ("not_applicable", "intentional_change",
                                                                   "minor_acceptable")]
                if bad:
                    needs.append("revised transition check: the new ending differs from what segment "
                                 f"{s.index} was planned/generated to start from ({len(bad)} item(s))")
                    if s.current_version:
                        needs.append(f"targeted repair of segment {s.index}'s opening may be required "
                                     "(owner inspects the transition preview first)")
        if s.current_version == 0:
            needs.append("revised generation brief (recompile; the old one is stale)")
        if s.state == "APPROVED" and studio.segments.needs_revalidation(project, s.index):
            needs.append("owner revalidation of the existing footage (studio approve; nothing is regenerated)")
            needs.append("renewed owner approval of the transition into this segment (inspect the preview)")
        out["segments"][s.index] = needs or ["no additional visual changes"]
    return out


def continuity_status(studio, project):
    """Reconstruct the complete continuity state after a restart (database + files only)."""
    from .gate import evaluate
    pdir = Path(studio.root) / "projects" / project
    ok, why = plan_approval_status(studio, project)
    segs = []
    for s in studio.segments.list(project):
        okc, _, whyc = current_accepted(studio, project, s.index)
        segs.append({"segment": s.index, "state": s.state, "current_version": s.current_version,
                     "approved_version": s.approved_version,
                     "accepted_observation": okc["uid"] if okc else None,
                     "observation_note": whyc})
    active = next((x for x in segs if x["state"] != "APPROVED" or x["accepted_observation"] is None), None)
    gate = None
    if active and active["state"] in ("PLANNED", "FAILED", "CHANGES_REQUESTED", "NOT_STARTED"):
        b = studio.conn.execute("SELECT brief_sha256 FROM generation_briefs WHERE project=? AND segment_index=? "
                                "ORDER BY id DESC LIMIT 1", (project, active["segment"])).fetchone()
        rep = evaluate(studio, project, active["segment"], params={"brief_sha256": b["brief_sha256"] if b else None})
        gate = {"segment": active["segment"], "passed": rep.passed,
                "failing": [f"{c['check']}: {c['detail']}" for c in rep.failures]}
    nxt = "all segments approved and observed" if active is None else None
    if active:
        if active["state"] == "APPROVED" and active["accepted_observation"] is None:
            nxt = (f"record an evidence-backed observation of approved segment {active['segment']} "
                   f"(studio continuity draft-observation / observe), then the OWNER runs studio continuity accept")
        elif gate and gate["failing"]:
            nxt = f"resolve before generating segment {active['segment']}: {gate['failing'][0]}"
        else:
            nxt = f"segment {active['segment']} is {active['state']}; see studio next {project}"
    return {"project": project, "plan_approval": {"valid": ok, "reason": why},
            "assets": all_asset_status(studio, project), "segments": segs, "gate": gate,
            "stale": stale_records(studio, project), "next_action": nxt}


__all__ = ["downstream_impact", "stale_records", "continuity_status"]
