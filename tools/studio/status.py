"""Resume support: compute the next authorized production action from stored state only (SOP Section 02).

Never infer approval from chat history. Read the database and the files.
"""

from . import segments as S
from . import sop as sop_mod


def next_action(studio, project: str) -> dict:
    """Return {'segment', 'state', 'actor', 'action', 'blockers'} for the first unfinished segment."""
    blockers = []
    try:
        sop_mod.verify_active(studio.root)
    except sop_mod.SopIntegrityError as e:
        blockers.append(f"SOP: {e.message}")
    pending = studio.budget.summary()["pending_count"]
    if pending:
        blockers.append(f"{pending} paid request(s) still pending; reconcile them before any new submission")

    segs = studio.segments.list(project)
    if not segs:
        return {"segment": None, "state": None, "actor": "claude", "blockers": blockers,
                "action": "No segments registered yet. Complete intake, mega context, shot plan and preflight."}
    for seg in segs:
        ok, why = studio.segments.approval_status(project, seg.index)
        if ok:
            continue
        st = seg.state
        if st == S.APPROVED:  # approved but no longer valid
            if studio.segments.needs_revalidation(project, seg.index):
                return _r(seg, "owner", f"Owner revalidates segment {seg.index}: studio approve {project} {seg.index}",
                          blockers, why)
            return _r(seg, "owner", f"Approval of segment {seg.index} is invalid ({why}). Owner must review.",
                      blockers, why)
        if st in (S.PLANNED, S.FAILED, S.CHANGES_REQUESTED) and seg.index > 1:
            try:
                from .continuity.observations import current_accepted
                row, _, why_o = current_accepted(studio, project, seg.index - 1)
            except Exception:  # noqa: BLE001  (project without continuity records)
                row, why_o = True, ""
            if row is None:
                return _r(seg, "claude", f"Record an evidence-backed observation of approved segment {seg.index - 1} "
                          f"(studio continuity draft-observation {project} {seg.index - 1} --extract-frame), then the "
                          f"OWNER accepts it (studio continuity accept {project} OBS-...). Reason: {why_o}",
                          blockers, why)
        if st in (S.PLANNED, S.FAILED, S.CHANGES_REQUESTED):
            try:
                from .continuity.gate import evaluate
                rep = {c["check"]: c["detail"] for c in evaluate(studio, project, seg.index).failures}
            except Exception:  # noqa: BLE001
                rep = {}
            owner = []
            from .planning.state import plan_policy
            chat = plan_policy(studio.root) == "automated_production_readiness"
            if "asset_approvals" in rep:
                owner.append("approve the character sheet in chat after Claude presents it (owner-supplied references "
                             "are accepted from the message that supplied them)" if chat else
                             f"approve the required assets after looking at them (studio asset status {project}; "
                             f"studio asset approve {project} <ASSET_ID>)")
            if "video_model" in rep:
                return _r(seg, "claude", f"Suggest the video model and wait for the answer (studio review present-model "
                          f"{project} <model> --reason ...; OD-080). Gate items: " + ", ".join(rep), blockers, why)
            if "plan_approval" in rep and chat:
                return _r(seg, "claude", f"Validate the plan and record the internal production-readiness decision "
                          f"(studio plan ready {project}; OD-012). Gate items: " + ", ".join(rep), blockers, why)
            if "plan_approval" in rep:
                owner.append(f"read plan/creative-overview.md, then studio plan approve {project}")
            if owner:
                return _r(seg, "owner", "Owner: " + "; then ".join(owner) + ". Other gate items: "
                          + ", ".join(k for k in rep if k not in ("asset_approvals", "plan_approval")), blockers, why)
        actions = {
            S.NOT_STARTED: ("claude", "Plan this segment (shot plan + preflight), then mark it PLANNED."),
            S.PLANNED: ("claude", f"Compile the continuity brief (studio continuity brief {project} {seg.index}), "
                                  f"dry-run the gate (studio continuity ready {project} {seg.index}), then generate "
                                  "through the pipeline (gate + budget guard)."),
            S.FAILED: ("claude", f"Diagnose the failure ({seg.last_error}); retry only within limits or escalate."),
            S.CHANGES_REQUESTED: ("claude", "Record the defect, choose the least destructive repair, then repair."),
            S.GENERATING: ("claude", "A generation is in flight. Reconcile its status before doing anything else."),
            S.REPAIRING: ("claude", "A repair is in flight. Reconcile its status before doing anything else."),
            S.GENERATED: ("claude", "Run technical and creative QC on the actual footage."),
            S.QC_IN_PROGRESS: ("claude", "Complete QC. Unverified required checks keep the segment here."),
            S.AWAITING_APPROVAL: ("owner",
                                  f"Claude presents segment {seg.index} (studio review present-segment {project} "
                                  f"{seg.index}); the owner replies 'approve' or describes changes in chat (terminal "
                                  f"fallback: studio approve {project} {seg.index})"),
        }
        actor, action = actions.get(st, ("owner", f"Unexpected state {st}; stop and ask the owner."))
        return _r(seg, actor, action, blockers, why)
    return {"segment": None, "state": "ALL_APPROVED", "actor": "claude", "blockers": blockers,
            "action": f"All segments approved. Deliver the individual approved clips (studio deliver {project}); "
                      "a combined advertisement is optional and only on the owner's request (studio assemble)."}


def _r(seg, actor, action, blockers, why):
    return {"segment": seg.index, "state": seg.state, "actor": actor, "action": action,
            "blockers": blockers, "detail": why}
