"""Consolidated QC report built from inspection evidence (item 22) and fed to the EXISTING QC state machine.

For every post-generation category it records exactly one of the existing statuses, with the method and evidence:
    PASS                       a deterministic measurement passed, or a person passed it, or (for subjective,
                               non-must-match categories only) an AI review of listed frames passed it
    FAIL                       an open CONFIRMED defect (critical -> BLOCKER, major -> MAJOR, minor -> MINOR)
    UNVERIFIED                 no evidence, or an unresolved SUSPECTED defect on a mandatory requirement
    REQUIRES_HUMAN_INSPECTION  needs the owner's eyes/ears (voice, lip-sync, AI-only pass on a must-match category,
                               suspected non-mandatory defects)
    NOT_APPLICABLE             with the reason (e.g. no characters, no product, no claims, first segment)
UNVERIFIED never passes (studio.qc computes the outcome). "ready_for_owner" is not approval.
"""

import json
from pathlib import Path

from ..qc import FAIL, HUMAN, NA, PASS, POST_GENERATION_CATEGORIES, UNVERIFIED, evaluate_report
from . import engine
from .defects import DefectStore
from .media import InspectionError
from .review import MUST_MATCH, reviews

SEV = {"critical": "BLOCKER", "major": "MAJOR", "minor": "MINOR"}
VISUAL = ("character_consistency", "facial_expressions", "physical_realism", "wardrobe", "chronology",
          "product_appearance", "animation_style", "camera_continuity", "audience_engagement", "visual_artifacts")


def _check(cat, status, method, evidence, notes, severity=None, i=[0]):
    i[0] += 1
    c = {"check_id": f"P9-{cat}", "category": cat, "status": status, "method": method, "evidence": list(evidence),
         "notes": notes}
    if severity:
        c["severity"] = severity
    return c


def _ledger_claims(root, project, line_ids):
    _, _, ledger = engine.project_records(root, project)
    return [ln["line_id"] for ln in ledger.get("lines", []) if ln["line_id"] in line_ids and ln.get("contains_claim")]


def build_report(studio, project, index, version_no=None):
    seg = studio.segments.get(project, index)
    vno = version_no or seg.current_version
    s = engine.latest_summary(studio, project, index, vno)
    if s is None:
        raise InspectionError("NOT_INSPECTED", "run the inspection first (studio inspect segment)")
    ver = studio.segments.version(seg, vno)
    if s["content_sha256"] != ver["content_hash"]:
        raise InspectionError("STALE_INSPECTION", "the inspection was made for different footage")
    open_defects = [d for d in DefectStore(studio).list(project, index, vno) if d["status"] == "open"]
    facts = s["plan_facts"]
    has_lines, has_chars, has_product = bool(facts["lines"]), bool(facts["characters"]), facts["product_present"]
    claims = _ledger_claims(studio.root, project, facts["lines"])
    tech_run = s["runs"]["technical"]
    checks = []
    for cat in POST_GENERATION_CATEGORIES:
        ds = [d for d in open_defects if d["category"] == cat]
        conf = [d for d in ds if d["verification"] == "confirmed" and d["severity"] in SEV]
        susp = [d for d in ds if d["verification"] in ("suspected", "hypothesis")]
        rv = reviews(studio, project, index, vno, cat)
        human_pass = [r for r in rv if r["reviewer_kind"] == "human" and r["verdict"] == "pass"]
        ai_pass = [r for r in rv if r["reviewer_kind"] == "ai" and r["verdict"] == "pass"]
        ev_def = [f"qc_defect:{d['uid']}" for d in ds]
        if conf:
            worst = min(conf, key=lambda d: ("critical", "major", "minor").index(d["severity"]))
            checks.append(_check(cat, FAIL, "human" if worst["detection_method"] == "human" else "deterministic",
                                 [f"qc_defect:{d['uid']}" for d in conf], "; ".join(d["description"] for d in conf)[:900],
                                 SEV[worst["severity"]]))
            continue
        if susp and cat in MUST_MATCH and any(d["severity"] in ("critical", "major") for d in susp) and not human_pass:
            checks.append(_check(cat, UNVERIFIED, "deterministic", ev_def,
                                 "unresolved suspected problem on a mandatory requirement: "
                                 + "; ".join(d["description"] for d in susp)[:800]))
            continue
        human_note = ("suspected, needs a person: " + "; ".join(d["description"] for d in susp)[:700]) if susp else ""
        if human_pass:
            checks.append(_check(cat, PASS, "human", [f"qc_review:{r['uid']}" for r in human_pass],
                                 "passed by a person" + (f" ({human_note})" if human_note else "")))
            continue
        # ---- category-specific evidence
        if cat == "technical_properties":
            checks.append(_check(cat, HUMAN if susp else PASS, "deterministic", [f"inspection_run:{tech_run}"] + ev_def,
                                 human_note or "all technical measurements met expectations"))
        elif cat == "audio_sync":
            a_ok = s["runs"].get("audio")
            if has_lines:
                checks.append(_check(cat, HUMAN, "human", [f"inspection_run:{a_ok}"] + ev_def,
                                     "levels measured; lip-sync needs a person (no verified local capability)"
                                     + (f"; {human_note}" if human_note else "")))
            else:
                checks.append(_check(cat, HUMAN if susp else PASS, "deterministic", [f"inspection_run:{a_ok}"] + ev_def,
                                     human_note or "no dialogue: audio present, A/V durations match, no clipping"))
        elif cat == "script_adherence":
            dres = s["dialogue"]
            if dres["overall"] == "unverified":
                checks.append(_check(cat, UNVERIFIED, "deterministic", [], f"no transcription: {dres.get('reason')}"))
            elif susp:
                checks.append(_check(cat, HUMAN, "deterministic", [f"inspection_run:{s['runs']['transcript']}"] + ev_def,
                                     human_note))
            elif dres["overall"] == "match":
                checks.append(_check(cat, PASS, "deterministic", [f"inspection_run:{s['runs']['transcript']}"],
                                     "every scripted word heard in order with high confidence" if has_lines else
                                     "no scripted dialogue and no speech transcribed"))
            else:
                checks.append(_check(cat, HUMAN, "deterministic", [f"inspection_run:{s['runs']['transcript']}"],
                                     f"transcript {dres['overall']}: a person should listen"))
        elif cat == "voice_consistency":
            checks.append(_check(cat, HUMAN, "human", ev_def, "voice identity/emotion need a person listening")
                          if has_lines else _check(cat, NA, "deterministic", [], "no dialogue in this segment"))
        elif cat == "claim_accuracy":
            if claims or has_product:
                checks.append(_check(cat, HUMAN, "human", ev_def,
                                     f"claims {claims or 'none'}; product visible: {has_product}. Clearance is enforced "
                                     "before generation; the owner confirms the visuals do not overstate anything"))
            else:
                checks.append(_check(cat, NA, "deterministic", [], "no claim lines and no product in this segment"))
        elif cat == "segment_transitions":
            tr = [r for r in rv if r["method"].startswith("transition_preview")]
            if index == 1:
                checks.append(_check(cat, NA, "deterministic", [], "first segment: no previous approved segment"))
            elif tr and all(r["verdict"] == "pass" for r in tr):
                checks.append(_check(cat, HUMAN, "ai_judgment", [f"qc_review:{r['uid']}" for r in tr],
                                     "AI reviewed the transition preview frames; the owner watches the preview"))
            else:
                checks.append(_check(cat, UNVERIFIED, "deterministic", ev_def, "transition not inspected yet "
                                     "(studio inspect transition)"))
        elif cat == "repair_boundaries":
            rep = studio.conn.execute("SELECT report_json FROM media_edits WHERE output_sha256=? ORDER BY id DESC",
                                      (s["content_sha256"],)).fetchone()
            if rep is None:
                checks.append(_check(cat, NA, "deterministic", [], "this version was not produced by a local repair"))
            else:
                b = json.loads(rep["report_json"]).get("boundaries", [])
                bad = [x for x in b if x["status"] != "natural"]
                checks.append(_check(cat, HUMAN if bad else PASS, "deterministic", ["media_edit:" + s["content_sha256"][:12]],
                                     f"{len(b)} boundary checks; not natural: {bad}" if bad else
                                     "both repair boundaries measured natural"))
        elif cat in VISUAL or cat == "shot_pacing":
            not_applicable = ((cat in ("character_consistency", "facial_expressions", "wardrobe") and not has_chars) or
                              (cat == "product_appearance" and not has_product))
            if not_applicable:
                checks.append(_check(cat, NA, "deterministic", [], "no characters in this segment" if cat !=
                                     "product_appearance" else "the product does not appear in this segment"))
            elif ai_pass and cat not in MUST_MATCH and not susp:
                cov = ai_pass[-1]["coverage"]
                checks.append(_check(cat, PASS, "ai_judgment", [f"qc_review:{r['uid']}" for r in ai_pass],
                                     f"AI judgment from {cov.get('distinct_times_viewed')} sampled frame time(s), "
                                     "not continuous viewing"))
            elif ai_pass:
                checks.append(_check(cat, HUMAN, "ai_judgment", [f"qc_review:{r['uid']}" for r in ai_pass] + ev_def,
                                     (human_note + "; " if human_note else "") + ("AI saw no problem in sampled frames; "
                                     "a must-match requirement needs the owner's confirmation" if cat in MUST_MATCH else
                                     "AI saw no problem; suspected items remain for a person")))
            elif susp:
                checks.append(_check(cat, HUMAN, "deterministic", ev_def, human_note))
            else:
                checks.append(_check(cat, UNVERIFIED, "deterministic", [], "not reviewed yet (frames extracted; no review "
                                     "record)"))
        else:
            checks.append(_check(cat, UNVERIFIED, "deterministic", [], "no inspection covers this category"))
    return {"schema_version": 1, "content_sha256": s["content_sha256"], "reviewer": "phase9-inspection-engine",
            "inspection_run": s["run_uid"], "checks": checks, "generated_at": studio.now_iso()}


def run_qc(studio, project, index):
    """Build the report and pass it through the existing state machine (GENERATED -> QC_IN_PROGRESS -> ...)."""
    from ..segments import GENERATED, QC_IN_PROGRESS
    seg = studio.segments.get(project, index)
    report = build_report(studio, project, index)
    outcome = evaluate_report(report, expected_hash=report["content_sha256"])   # preview; raises if malformed
    if seg.state == GENERATED:
        studio.segments.start_qc(project, index)
        seg = studio.segments.get(project, index)
    elif studio.segments.can_requalify(project, index):
        # the previous automated outcome rested on defects since decided with evidence; a person's request stays
        studio.segments.requalify_qc(project, index)
        seg = studio.segments.get(project, index)
    if seg.state != QC_IN_PROGRESS:
        return {"report": report, "outcome": outcome.__dict__, "recorded": False,
                "note": f"segment is {seg.state}; QC report computed but not recorded"}
    outcome = studio.segments.record_qc(project, index, report)
    d = engine.evidence_dir(studio.root, project, index, seg.current_version, report["content_sha256"])
    d.mkdir(parents=True, exist_ok=True)
    k = 1
    while (d / f"qc-report-{k}.json").exists():
        k += 1
    (d / f"qc-report-{k}.json").write_text(json.dumps({"report": report, "outcome": outcome.__dict__}, indent=1),
                                           encoding="utf-8")
    return {"report": report, "outcome": outcome.__dict__, "recorded": True,
            "state": studio.segments.get(project, index).state, "file": str((d / f"qc-report-{k}.json").relative_to(studio.root))}


__all__ = ["build_report", "run_qc"]
