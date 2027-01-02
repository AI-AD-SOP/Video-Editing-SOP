"""THE mandatory pre-generation gate (Phase 7). Called by studio.pipeline.generate_segment before the budget guard.

Profile "segment_video" (every segment generation) verifies, in order:
     1 sop_integrity            official SOP present and byte-identical
     2 project_records          project files exist; synthetic projects never run in the real studio
    2b video_model              the person agreed to this project's video model in chat (OD-080)
     3 script_integrity         original script file, manifest and ledger fingerprints agree
     4 plan_current             the plan file equals its latest recorded version
     5 plan_approval            owner approved THIS plan + asset set + script ledger + settings (hash-bound)
     6 asset_approvals          owner approved (DB, hash-bound) every character sheet / product image this segment uses
     7 preflight                deterministic validation passes, production blockers included
     8 claims                   no unresolved claim affects this segment's lines
     9 previous_approval        segments 1..N-1 validly approved (the Phase 2 gate, re-checked)
    10 previous_ending          accepted, current observation of segment N-1 (n/a for segment 1)
    11 opening_compatibility    actual ending vs planned opening: no blocking/repair/inspection items; every plan
                                adjustment accepted by the owner
    12 transition_contracts     incoming contract and any fallback split in this segment are complete
    13 continuity_plan          planned-state reasoning for this segment has no blocking/repair findings
    14 learning                 every currently applicable critical lesson is addressed in the brief
    15 brief_current            the request carries the latest brief's sha and that brief's sources are unchanged
    16 references               essential references selected, approved and within provider limits
    17 provider_capabilities    provider capability profile verified (unknown until Phase 8 -> blocked)
    18 budget                   deferred to the budget guard, which runs next and is unchanged

Profile "reference_asset" (future character/reference image generation) needs only 1-3 and the budget guard, so the
first character sheet can be generated BEFORE anything is approved (no circular dependency).

Every run is logged in gate_runs. A failure raises GateBlocked("PRE_GENERATION_GATE", ...).
"""

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .. import db, sop
from ..errors import GateBlocked
from ..learning.store import is_production_root
from ..planning.state import current_version, plan_approval_status, plan_fingerprint
from .approvals import all_asset_status
from .brief import brief_freshness, critical_lessons_now
from .contracts import build_contracts, contract_completeness
from .observations import gate_view
from .reasoning import check_plan

PROFILES = ("segment_video", "reference_asset")


@dataclass
class GateReport:
    project: str
    segment_index: int
    profile: str
    checks: list = field(default_factory=list)

    @property
    def passed(self):
        return all(c["status"] in ("pass", "not_applicable", "deferred") for c in self.checks)

    @property
    def failures(self):
        return [c for c in self.checks if c["status"] == "fail"]

    def add(self, check, ok, detail="", status=None):
        self.checks.append({"check": check, "status": status or ("pass" if ok else "fail"), "detail": detail})

    def summary(self):
        f = self.failures
        return "all checks passed" if not f else "; ".join(f"{c['check']}: {c['detail']}" for c in f[:6]) + (
            f" (+{len(f) - 6} more)" if len(f) > 6 else "")

    def to_dict(self):
        return {**asdict(self), "passed": self.passed}


def _load(pdir, rel):
    p = pdir / rel
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    except json.JSONDecodeError:
        return None


def evaluate(studio, project, index, *, provider=None, params=None, profile="segment_video", stop_early=False):
    """Run every check and return a GateReport (does not raise)."""
    from ..planning.validate import validate_project_plan
    from ..validation import file_sha256
    r = GateReport(project, index, profile)
    params = params or {}
    pdir = Path(studio.root) / "projects" / project
    try:
        sop.verify_active(studio.root)
        r.add("sop_integrity", True)
    except Exception as e:  # noqa: BLE001
        r.add("sop_integrity", False, getattr(e, "message", str(e)))
    proj = _load(pdir, "project.json")
    if proj is None:
        r.add("project_records", False, f"projects/{project}/project.json missing or invalid")
        return r
    if proj.get("synthetic") and is_production_root(studio.root):
        r.add("project_records", False, "a synthetic project cannot generate in the real studio")
    else:
        r.add("project_records", True)
    if profile == "segment_video":                          # OD-080: the person agreed to the video model
        from ..chat_review import video_model_status
        if proj.get("synthetic"):
            r.add("video_model", True, "synthetic project", status="not_applicable")
        else:
            r.add("video_model", *video_model_status(studio, project))
    ledger, man = _load(pdir, "script/ledger.json"), _load(pdir, "assets/manifest.json")
    if ledger is None or man is None:
        r.add("script_integrity", False, "script ledger or asset manifest missing")
        return r
    src = next((a for a in man.get("assets", []) if a.get("asset_id") == ledger.get("source_asset_id")), None)
    if src is None:
        r.add("script_integrity", False, "the locked script is not registered")
    elif src.get("sha256") != ledger.get("source_sha256"):
        r.add("script_integrity", False, "the registered script differs from the one the ledger was locked from")
    elif not (pdir / src["path"]).is_file() or file_sha256(pdir / src["path"]) != src["sha256"]:
        r.add("script_integrity", False, "the original script file was modified or removed")
    else:
        r.add("script_integrity", True)
    if profile == "reference_asset":
        r.add("budget", True, "checked next by the budget guard", status="deferred")
        return r

    plan = _load(pdir, "plan/shot-plan.json")
    cur = current_version(studio, project)
    if plan is None or cur is None:
        r.add("plan_current", False, "no recorded creative plan version")
        return r
    r.add("plan_current", plan_fingerprint(plan) == cur["plan_sha256"],
          "" if plan_fingerprint(plan) == cur["plan_sha256"] else "the plan changed after its last recorded version")
    ok, why = plan_approval_status(studio, project)
    r.add("plan_approval", ok, "" if ok else why)
    seg = next((g for g in plan.get("segments", []) if g.get("index") == index), None)
    if seg is None:
        r.add("segment_exists", False, f"the plan has no segment {index}")
        return r
    shots = [s for s in plan["shots"] if s.get("segment_id") == seg["segment_id"]]
    assets_st = all_asset_status(studio, project)
    needed = set()
    chars = {c["character_id"]: c for c in plan.get("characters", [])}
    for s in shots:
        for c in s.get("characters", []):
            needed |= set(chars.get(c["character_id"], {}).get("identity_asset_ids", []))
        if (s.get("product") or {}).get("appears"):
            needed |= set((s.get("product") or {}).get("asset_ids", []) or (plan.get("product") or {}).get("asset_ids", []))
        needed |= set((s.get("generation") or {}).get("essential_refs", []))
    bad = [f"{a}: {assets_st.get(a, {}).get('reason', 'not registered')}" for a in sorted(needed)
           if not assets_st.get(a, {}).get("valid")]
    r.add("asset_approvals", not bad, "; ".join(bad))
    issues = validate_project_plan(studio.root, project)
    hard = [i for i in issues if i.severity in ("BLOCKER", "MAJOR")]
    r.add("preflight", not hard, "; ".join(f"{i.code} {i.ref}" for i in hard[:5]) + (" ..." if len(hard) > 5 else ""))
    claims = _load(pdir, "claims/register.json") or {"claims": []}
    seg_lines = {l["line_id"] for s in shots for l in (s.get("audio") or {}).get("lines", [])}
    from ..claims_clearance import status as claim_status
    open_claims = []
    for c in claims.get("claims", []):
        if set(c.get("line_ids", [])) & seg_lines:
            ok_c, why_c = claim_status(studio, project, c["claim_id"])
            if not ok_c:
                open_claims.append(why_c)
    r.add("claims", not open_claims, f"claim(s) affecting this segment are not cleared: {'; '.join(open_claims)}. "
          f"The person clears them all at once in their own command window: studio claims clear-all {project}"
          if open_claims else "")
    from .reviews import gate_check as review_gate
    ok_r, why_r = review_gate(studio, project)
    r.add("review_findings", ok_r, "" if ok_r else why_r)
    prev_bad = []
    for i in range(1, index):
        ok_i, why_i = studio.segments.approval_status(project, i)
        if not ok_i:
            prev_bad.append(why_i)
    r.add("previous_approval", not prev_bad, "; ".join(prev_bad))
    gv = gate_view(studio, project, index, plan, ledger)
    if not gv["applicable"]:
        r.add("previous_ending", True, "segment 1: no previous footage required", status="not_applicable")
        r.add("opening_compatibility", True, "segment 1 starts from its planned opening", status="not_applicable")
    else:
        r.add("previous_ending", not gv.get("missing"), gv.get("missing") or gv.get("observation", ""))
        st = gv.get("stops", [])
        r.add("opening_compatibility", not gv.get("missing") and not st,
              "; ".join(f"{d.category}: {d.code} {d.entity}.{d.field} ({d.reason})" for d in st[:4])
              or ("not evaluated: " + gv["missing"] if gv.get("missing") else ""))
    if index > 1:   # Phase 9: QC evidence of the previous approved segment (defects found after approval block)
        prev = studio.segments.get(project, index - 1)
        blockers = studio.conn.execute(
            "SELECT uid, description FROM qc_defects WHERE project=? AND segment_index=? AND version_no=? AND "
            "status='open' AND verification='confirmed' AND severity IN ('critical','major')",
            (project, index - 1, prev.approved_version)).fetchall() if prev.approved_version else []
        insp = studio.conn.execute(
            "SELECT uid FROM inspection_runs WHERE project=? AND segment_index=? AND version_no=? AND "
            "analyzer IN ('segment_inspection','transition') ORDER BY id DESC LIMIT 1",
            (project, index - 1, prev.approved_version)).fetchone() if prev.approved_version else None
        r.add("previous_qc", not blockers, ("open confirmed defects on the approved previous segment: " +
                                            "; ".join(f"{b['uid']} {b['description'][:60]}" for b in blockers)) if blockers
              else (f"latest inspection {insp['uid']}" if insp else "no Phase 9 inspection recorded for the previous "
                                                                     "segment (QC report and owner approval exist)"))
    else:
        r.add("previous_qc", True, "segment 1", status="not_applicable")
    from ..multimodel.arbitration import gate_status   # Phase 10: unresolved major findings of independent reviewers
    ok_mm, why_mm = gate_status(studio, project)
    r.add("model_review_findings", ok_mm, why_mm)
    from ..multimodel.consult import gpt_step              # OD-072: GPT helps write every segment's prompt
    r.add("gpt_prompt", *gpt_step(studio, project, "prompt_specialist", f"prompt:{project}:SEG{index:02d}"))
    contracts = build_contracts(plan, ledger)
    rel = [c for c in contracts if c["to"] == seg["shot_ids"][0] or (c["fallback_split"] and c["from_segment"] ==
                                                                      seg["segment_id"])]
    incomplete = [f"{c['contract_id']}: {m}" for c in rel for m in contract_completeness(c)]
    r.add("transition_contracts", not incomplete, "; ".join(incomplete[:4]))
    found, _ = check_plan(plan, ledger)
    mine = set(seg["shot_ids"])
    bad_c = [d for d in found if d.category in ("blocking", "requires_repair") and (
        not d.where or d.area in ("dialogue", "claims") or any(x in mine for x in d.where.split("->")))]
    r.add("continuity_plan", not bad_c, "; ".join(f"{d.code} {d.entity}" for d in bad_c[:5]))
    brief_sha = params.get("brief_sha256")
    pinfo = provider.capability_profile() if provider is not None and hasattr(provider, "capability_profile") else None
    ok_b, why_b = brief_freshness(studio, project, index, brief_sha, profile=pinfo)
    r.add("brief_current", ok_b, "" if ok_b else why_b)
    brief = _load(pdir, f"plan/briefs/SEG{index:02d}.continuity.json")
    if brief and ok_b and brief.get("brief_sha256") == brief_sha:
        inc = brief.get("incoming_transition") or {}
        crit = critical_lessons_now(studio, plan, seg, inc.get("classification"), proj.get("brand", "everwell"), project,
                                    getattr(provider, "name", None), params.get("model"))
        decided = {l["uid"] for l in brief.get("lessons", []) if (l.get("decision") or {}).get("decision")}
        missing = sorted(crit - decided)
        r.add("learning", not missing, f"critical lesson(s) not addressed in the brief: {', '.join(missing)}"
              if missing else "")
        refs = brief.get("references", {})
        r.add("references", refs.get("status") != "BLOCKED", "; ".join(refs.get("conflicts", [])[:3]))
    else:
        r.add("learning", False, "cannot check lessons without a current brief")
        r.add("references", False, "cannot check references without a current brief")
    from ..revana.tasks import unresolved as unresolved_tasks
    pending = [t["uid"] + ":" + t["state"] for t in unresolved_tasks(studio, project)]
    r.add("no_unresolved_tasks", not pending, ("unresolved provider task(s) must be settled first (resume or owner "
                                               "reconciliation; nothing is resubmitted): " + ", ".join(pending)) if pending else "")
    if provider is not None and hasattr(provider, "validate_request"):
        probs = provider.validate_request(project, index, params)
        r.add("provider_request", not probs, "; ".join(probs[:4]))
    if pinfo is None or not pinfo.get("verified"):
        r.add("provider_capabilities", False, "provider capabilities are unverified (resolved in Phase 8); "
                                              "unknown capabilities never pass")
    elif pinfo.get("synthetic") and is_production_root(studio.root):
        r.add("provider_capabilities", False, "a synthetic test provider profile cannot be used in the real studio")
    else:
        r.add("provider_capabilities", True, pinfo.get("name", ""))
    r.add("budget", True, "checked next by the budget guard (unchanged)", status="deferred")
    return r


def log(studio, report):
    with db.transaction(studio.conn):
        studio.conn.execute("INSERT INTO gate_runs(project, segment_index, profile, passed, report_json, created_at) "
                            "VALUES (?,?,?,?,?,?)", (report.project, report.segment_index, report.profile,
                                                     int(report.passed), json.dumps(report.to_dict(), default=str),
                                                     studio.now_iso()))


def assert_ready(studio, project, index, *, provider=None, params=None, profile="segment_video"):
    if profile not in PROFILES:
        raise GateBlocked("PRE_GENERATION_GATE", f"unknown gate profile {profile}")
    report = evaluate(studio, project, index, provider=provider, params=params, profile=profile)
    log(studio, report)
    if not report.passed:
        raise GateBlocked("PRE_GENERATION_GATE", f"segment {index} of '{project}' is not ready: {report.summary()}")
    return report


__all__ = ["evaluate", "assert_ready", "GateReport", "PROFILES"]
