"""Repair execution, automatic re-inspection and bounded attempts (items 18-21).

execute_plan()  runs ONE stored plan:
    levels 1-2   local FFmpeg edit -> new version (no credits)
    levels 4-5   pipeline.generate_repair (gates + OD-011 cost notice + budget guard) -> splice -> new version
    level 6      pipeline.generate_segment (reason 'repair') -> new version
then verify_repair() re-inspects the new version and decides from evidence:
    succeeded    every originally measured defect is gone, nothing new is confirmed, both joins measure natural,
                 preserved footage still matches the original (SSIM), dialogue is not a confirmed mismatch, and no
                 original defect needs a person's review
    unverified   the measurable checks pass but a visual/voice item still needs a person or AI review
    failed       otherwise (the reason is recorded; the next plan must change strategy)
After MAX_ATTEMPTS failures for the same defects the work stops and the unresolved defects are reported.
Results are written to the learning engine (repairs, successes) with the evidence. A repair is never "successful"
without that evidence.
"""

import json

from .. import db
from . import engine, media, repair, replace, shots
from .defects import DefectStore

MAX_ATTEMPTS = 20    # OD-070: repair until clean; same cap as max_generation_attempts_per_segment in budget.json
SSIM_PRESERVED_MIN = 0.97
LEARN_LEVEL = {1: 1, 2: 1, 3: 2, 4: 3, 5: 4, 6: 5}


def _attempt(studio, plan_uid, kind, *, transaction_id=None, result_version_no=None, outcome, detail):
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM repair_attempts").fetchone()["n"]
        k = studio.conn.execute("SELECT COUNT(*) AS c FROM repair_attempts WHERE plan_uid=?", (plan_uid,)).fetchone()["c"]
        uid = f"RA-{n:06d}"
        studio.conn.execute("INSERT INTO repair_attempts(id, uid, created_at, plan_uid, attempt_no, kind, transaction_id, "
                            "result_version_no, outcome, detail_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (n, uid, studio.now_iso(), plan_uid, k + 1, kind, transaction_id, result_version_no, outcome,
                             json.dumps(detail, default=str)))
    return uid


def attempts_for_defects(studio, defect_uids):
    n = 0
    for row in studio.conn.execute("SELECT uid, defect_uids FROM repair_plans"):
        if set(json.loads(row["defect_uids"])) & set(defect_uids):
            n += studio.conn.execute("SELECT COUNT(*) AS c FROM repair_attempts WHERE plan_uid=? AND outcome != "
                                     "'succeeded'", (row["uid"],)).fetchone()["c"]
    return n


def _local_edit(plan, src, summary, out):
    checks = {d["check"] for d in plan["plan"]["defects"]}
    info = summary["technical"]["info"]
    words = (summary.get("dialogue") or {}).get("lines", [])
    if checks & {"codecs", "resolution", "aspect_ratio"}:
        return replace.conform(src, out)
    if "duration" in checks:
        exp = summary["technical"]["expect"].get("duration")
        if not exp or exp >= info["duration"]:
            raise media.InspectionError("NOT_LOCALLY_FIXABLE", "the clip is too short: content is never padded")
        last_word = max((w.get("end") or 0 for w in words), default=0)
        if last_word > exp:
            raise media.InspectionError("WOULD_CUT_DIALOGUE", "trimming to the planned duration would cut spoken words")
        return replace.trim_edges(src, out, start=0.0, end=exp)
    if "av_duration_match" in checks:
        return replace.trim_edges(src, out, start=0.0, end=info["video"]["duration"])
    if "unscripted_syllable_unreadable_lips" in checks or "unheard_talk_audible" in checks:
        a, b = plan["plan"]["interval"]
        # planned unheard talk may run a little longer than one syllable (still never a scripted line)
        return replace.duck_interval(src, out, start=a, end=b, fill=True,
                                     max_seconds=2.0 if "unheard_talk_audible" in checks else 0.6)
    if "week_card_missing" in checks:
        card = plan["plan"].get("card")
        if not card:
            raise media.InspectionError("NO_OWNER_DECISION", "an on-screen card needs the owner's decision and the ledger line")
        return replace.text_card(src, out, text=card["text"], start=card["start"], end=card["end"],
                                 y_frac=card.get("y_frac", 0.16))
    if "phone_text_missing" in checks:
        ph = plan["plan"].get("phone")
        if not ph:
            raise media.InspectionError("NO_OWNER_DECISION", "phone text needs the owner's decision and the ledger line")
        return replace.phone_text(src, out, sender=ph["sender"], message=ph["message"], start=ph["start"],
                                  end=ph["end"], center=ph["center"], angle_deg=ph["angle"], box=ph["box"])
    if "static_third_party_mark" in checks:
        region = plan["plan"].get("cover_region")
        if not region:
            raise media.InspectionError("NO_OWNER_DECISION", "covering a mark needs the owner's decision naming the defect")
        a, b = plan["plan"]["interval"]
        return replace.cover_static_mark(src, out, region=region, start=a, end=b)
    if "mirrored_screen_sides" in checks:
        wins = plan["plan"].get("mirror") or [{"interval": plan["plan"]["interval"]}]
        return replace.mirror_interval(src, out, windows=[(*w["interval"], w.get("keep_text") or []) for w in wins])
    if "lead_in_silence" in checks:
        _, b = plan["plan"]["interval"]
        if any(w.get("start") is not None and w["start"] < b for w in words):
            raise media.InspectionError("WOULD_CUT_DIALOGUE", "spoken words lie inside the head to be trimmed")
        return replace.trim_edges(src, out, start=b, end=info["duration"])
    if "cut_unusable_interval" in checks:
        a, b = plan["plan"]["interval"]
        if any(w.get("start") is not None and w["start"] < b and (w.get("end") or 0) > a for w in words):
            raise media.InspectionError("WOULD_CUT_DIALOGUE", "spoken words lie inside the stretch to be cut")
        return replace.cut_interval(src, out, start=a, end=b)
    if "end_on_earlier_shot_moment" in checks:
        a, _ = plan["plan"]["interval"]
        if any(w.get("end") is not None and w["end"] > a for w in words):
            raise media.InspectionError("WOULD_CUT_DIALOGUE", "spoken words lie after the new end")
        return replace.trim_tail(src, out, end=a)
    if "sound_cue_before_action" in checks:
        a, b = plan["plan"]["interval"]
        to = plan["plan"].get("move_to")
        n = b - a
        spoken = [w for w in words if w.get("start") is not None and any(
            w["start"] < y and (w.get("end") or 0) > x for x, y in ((a, b), (to or 0, (to or 0) + n)))]
        if to is None or spoken:
            raise media.InspectionError("WOULD_TOUCH_DIALOGUE", "no destination, or the moved stretches hold spoken words")
        return replace.move_sound_cue(src, out, start=a, end=b, to=to)
    if "join_level_jump" in checks:
        a, b = plan["plan"]["interval"]
        spoken = [w for w in words if w.get("start") is not None and w["start"] < b and (w.get("end") or 0) > a]
        if spoken:
            raise media.InspectionError("WOULD_TOUCH_DIALOGUE", "the ramp interval contains spoken words")
        return replace.join_level_ramp(src, out, join=a, until=b)
    raise media.InspectionError("NO_LOCAL_EDIT", f"no local edit is defined for {sorted(checks)}")


def execute_plan(studio, project, index, plan_uid, *, provider=None, model=None, params=None, transcriber=None):
    plan = repair.get_plan(studio, plan_uid)
    if plan["status"] != "proposed":
        raise media.InspectionError("NOT_EXECUTABLE", f"plan {plan_uid} is {plan['status']}: "
                                    + "; ".join(plan["plan"].get("blockers") or [plan["plan"].get("verification_needed") or ""]))
    if attempts_for_defects(studio, plan["defect_uids"]) >= MAX_ATTEMPTS:
        repair.set_status(studio, plan_uid, "unresolved")
        raise media.InspectionError("ATTEMPTS_EXHAUSTED", f"{MAX_ATTEMPTS} repair attempts already failed for these "
                                    "defects: stopping and reporting them to the owner")
    seg = studio.segments.get(project, index)
    from ..segments import CHANGES_REQUESTED, FAILED
    if seg.state not in (CHANGES_REQUESTED, FAILED):
        raise media.InspectionError("WRONG_STATE", f"segment is {seg.state}; a repair starts from CHANGES_REQUESTED "
                                    "(QC found a blocking defect, or the owner requested changes)")
    _, ver, src, sha = engine.locate(studio, project, index)
    if sha != plan["source_sha256"]:
        raise media.InspectionError("STALE_PLAN", "the plan was made for different footage")
    summary = engine.latest_summary(studio, project, index, ver["version_no"])
    edit_uid, tx = None, None
    card = plan["plan"].get("card") or {}
    if card.get("from_version"):
        # a misplaced card is re-done on the earlier clean version (never stacked on the burned-in text)
        fv = int(card["from_version"])
        if not 1 <= fv < ver["version_no"]:
            raise media.InspectionError("BAD_SOURCE", f"card source version {fv} must be an earlier version")
        src = studio.segments.abs_path(studio.segments.version(seg, fv)["file_path"])
    if plan["level"] <= 2 or (plan["level"] == 3 and plan["plan"].get("cover_region")):
        studio.segments.begin_generation(project, index)
        try:
            out, report, args = _local_edit(plan, src, summary, studio.segments.footage_path(
                project, index, studio.segments.next_version_no(project, index)))
        except Exception as e:
            studio.segments.mark_generation_failed(project, index, str(e))
            _attempt(studio, plan_uid, "local_edit", outcome="failed", detail={"error": str(e)})
            repair.set_status(studio, plan_uid, "failed")
            raise
        edit_uid = replace.record_edit(studio, project=project, segment_index=index, operation=report["operation"],
                                       source=src, inputs=[], output=out, args=args, report=report)
        new_v = studio.segments.register_generated_version(project, index, out)
        kind = "local_edit"
    elif plan["level"] in (4, 5):
        from ..pipeline import generate_repair
        new_v, edit_uid = generate_repair(studio, provider, project, index, plan_uid, model=model, params=params or {})
        kind = "generation"
    elif plan["level"] == 6:
        from ..pipeline import generate_segment
        new_v = generate_segment(studio, provider, project, index, model=model,
                                 params={**(params or {}), "category": "full_regeneration"}, reason="repair",
                                 purpose=f"full regeneration for {plan_uid}")
        kind = "generation"
    else:
        raise media.InspectionError("NOT_EXECUTABLE", "level-3 asset corrections need the owner's decision")
    row = studio.conn.execute("SELECT transaction_id FROM segment_versions sv JOIN segments s ON s.id = sv.segment_id "
                              "JOIN projects p ON p.id = s.project_id WHERE p.name=? AND s.idx=? AND sv.version_no=?",
                              (project, index, new_v)).fetchone() if kind == "generation" else None
    tx = row["transaction_id"] if row else None
    repair.set_status(studio, plan_uid, "applied", result_version_no=new_v)
    return verify_repair(studio, project, index, plan_uid, new_v, kind=kind, edit_uid=edit_uid, transaction_id=tx,
                         transcriber=transcriber)


def _same(d, f):
    if d["check_id"] != f["check_id"]:
        return False
    if d["start_s"] is None or f["start_s"] is None:
        return True
    return (f["start_s"] < (d["end_s"] or d["start_s"]) + 0.3) and ((f["end_s"] or f["start_s"]) > d["start_s"] - 0.3)


def verify_repair(studio, project, index, plan_uid, new_version, *, kind, edit_uid=None, transaction_id=None,
                  transcriber=None):
    plan = repair.get_plan(studio, plan_uid)
    ds = DefectStore(studio)
    summary = engine.inspect_segment(studio, project, index, new_version, transcriber=transcriber)
    new_defects = ds.list(project, index, new_version, status="open")
    originals = [ds.get(u) for u in plan["defect_uids"]]
    resolved, remaining, needs_review = [], [], []
    for d in originals:
        if d["detection_method"] in ("ai_judgment", "human"):
            needs_review.append(d["uid"])
            continue
        (remaining if any(_same(d, f) for f in new_defects) else resolved).append(d["uid"])
    old_fps = {(d["check_id"], round(d["start_s"] or -1, 1)) for d in ds.list(project, index, plan["source_version_no"])}
    introduced = [f for f in new_defects if (f["check_id"], round(f["start_s"] or -1, 1)) not in old_fps
                  and not any(_same(o, f) for o in originals)]
    introduced_confirmed = [f["uid"] for f in introduced if f["verification"] == "confirmed"]
    boundaries, preserved = [], []
    if edit_uid:
        rep = json.loads(studio.conn.execute("SELECT report_json FROM media_edits WHERE uid=?",
                                             (edit_uid,)).fetchone()["report_json"])
        preserved = rep.get("preserved", [])
        if rep.get("operation") == "splice":
            _, ver, path, _sha = engine.locate(studio, project, index, new_version)
            proj, plan_json, _ = engine.project_records(studio.root, project)
            cuts = [w["start"] for w in shots.planned_windows(plan_json, index)[1:]]
            body = plan["plan"]
            a0, b0 = rep["interval"]
            cont = body.get("continuity") or {}
            if cont.get("start_on_cut"):      # the join was placed on a detected hard cut on purpose
                cuts.append(a0)
            if cont.get("end_on_cut"):
                cuts.append(b0)
            # a replacement that ran to the end of the take has no end join: nothing of the old footage follows it
            # (its tail is kept in full, so the old end time now lies inside the new footage)
            preserved_after = [x for x in (body.get("footage_preserved") or []) if isinstance(x, list) and x[0] >= b0 - 1e-3]
            check_iv = rep["interval"] if preserved_after else [a0, float("inf")]
            words = []
            run = summary["runs"].get("transcript")
            if summary["transcript"]["available"] and run:
                from .cache import InspectionCache
                words = InspectionCache(studio).get(run)["result"].get("words", [])
            boundaries = replace.boundary_report(path, check_iv, engine.evidence_dir(
                studio.root, project, index, new_version, summary["content_sha256"]) / "boundaries",
                planned_cut_times=cuts, words=words)
            rep["boundaries"] = boundaries
            replace.record_edit(studio, project=project, segment_index=index, operation="boundary_inspection",
                                source=path, inputs=[], output=path, args=[], report={"boundaries": boundaries,
                                                                                     "of_edit": edit_uid})
    bad_bounds = [b for b in boundaries if b["status"] == "discontinuous"]
    unsure_bounds = [b for b in boundaries if b["status"] == "suspicious"]
    bad_preserved = [p for p in preserved if p.get("ssim") is not None and p["ssim"] < SSIM_PRESERVED_MIN]
    dialogue_bad = summary["dialogue"]["overall"] == "mismatch_confirmed"
    reasons = []
    if remaining:
        reasons.append(f"original defect(s) still measured: {remaining}")
    if introduced_confirmed:
        reasons.append(f"new confirmed defect(s): {introduced_confirmed}")
    if bad_bounds:
        reasons.append("join(s) not natural: " + "; ".join(f"{b['t']}s {b['reasons']}" for b in bad_bounds))
    if bad_preserved:
        reasons.append(f"preserved footage changed (SSIM below {SSIM_PRESERVED_MIN}): {bad_preserved}")
    if dialogue_bad:
        reasons.append("the dialogue is now a confirmed mismatch")
    if reasons:
        outcome = "failed"
    elif needs_review or unsure_bounds or [f for f in introduced if f["verification"] != "confirmed"]:
        outcome = "unverified"
        reasons.append("measurable checks passed; still needs review: "
                       + ", ".join(needs_review + [f["uid"] for f in introduced if f["verification"] != "confirmed"]
                                   + [f"join at {b['t']}s ({'; '.join(b['reasons'])})" for b in unsure_bounds]))
    else:
        outcome = "succeeded"
    suggestion = None
    if bad_bounds:
        suggestion = "widen the replacement to the next shot boundary or a natural pause (change of strategy)"
    elif remaining:
        suggestion = "escalate one repair level or change the references; never repeat the same strategy"
    detail = {"new_version": new_version, "resolved": resolved, "remaining": remaining, "needs_review": needs_review,
              "introduced": [f["uid"] for f in introduced], "boundaries": boundaries, "preserved": preserved,
              "dialogue": summary["dialogue"]["overall"], "inspection_run": summary["run_uid"], "reasons": reasons,
              "suggestion": suggestion}
    att = _attempt(studio, plan_uid, kind, transaction_id=transaction_id, result_version_no=new_version, outcome=outcome,
                   detail=detail)
    status = {"succeeded": "succeeded", "failed": "failed", "unverified": "applied"}[outcome]
    if outcome == "failed" and attempts_for_defects(studio, plan["defect_uids"]) >= MAX_ATTEMPTS:
        status = "unresolved"
        detail["stop"] = f"{MAX_ATTEMPTS} attempts failed: stop and report to the owner; no further automatic spending"
    repair.set_status(studio, plan_uid, status, result_version_no=new_version)
    for u in resolved:
        ds.mark(u, "repaired", actor="repair-loop", note=f"resolved in v{new_version} by {plan_uid} (measured, {att})")
    _learn(studio, plan, originals, outcome, detail, att)
    return {"plan": plan_uid, "attempt": att, "outcome": outcome, **detail, "plan_status": status}


def _learn(studio, plan, originals, outcome, detail, att):
    lo = {"succeeded": "succeeded", "failed": "failed", "unverified": "partial"}[outcome]
    ev = [f"repair_attempt:{att}", f"inspection_run:{detail['inspection_run']}"]
    for d in originals:
        if not d.get("learning_defect_uid"):
            continue
        try:
            rep = studio.learning.record_repair(defect_uid=d["learning_defect_uid"], repair_level=LEARN_LEVEL[plan["level"]],
                                                description=f"{plan['plan']['level_name']} ({plan['uid']})",
                                                instructions_ref=f"repair_plan:{plan['uid']}",
                                                result_version_no=detail["new_version"], synthetic=bool(plan["synthetic"]))
            studio.learning.verify_repair(rep["uid"], outcome=lo, evidence=ev, verified_by="phase9-reinspection")
        except Exception as e:  # noqa: BLE001 - learning must not hide the repair result
            detail.setdefault("learning_errors", []).append(str(e)[:200])
    if outcome == "succeeded":
        try:
            studio.learning.record_success(kind="repair_strategy", project=plan["project"],
                                           description=f"{plan['plan']['level_name']} fixed "
                                                       f"{[d['check_id'] for d in originals]} (measured)",
                                           evidence=ev, segment_index=plan["segment_index"],
                                           version_no=detail["new_version"], synthetic=bool(plan["synthetic"]))
        except Exception as e:  # noqa: BLE001
            detail.setdefault("learning_errors", []).append(str(e)[:200])


__all__ = ["execute_plan", "verify_repair", "MAX_ATTEMPTS", "attempts_for_defects"]


def dim_region_by_owner(studio, project, index, *, region, start, end, decision_id, reason, from_version=None):
    """Dim a small static light in the current version under an owner decision (config/owner_decisions.json, topic
    'dim_region', naming this project and segment). Local and free; registered as a new version; the result is
    inspected and QC'd like any other version."""
    import json as _json
    from ..segments import CHANGES_REQUESTED, FAILED
    if not (reason or "").strip():
        raise media.InspectionError("NO_REASON", "say why the region is dimmed (the owner's words)")
    f = studio.root / "config" / "owner_decisions.json"
    od = _json.loads(f.read_text(encoding="utf-8-sig")) if f.exists() else []
    ods = od.get("decisions", od) if isinstance(od, dict) else od
    d = next((x for x in ods if isinstance(x, dict) and x.get("id") == decision_id), None)
    if not d or d.get("status") != "active" or d.get("topic") != "dim_region" or d.get("project") != project \
            or int(d.get("segment", -1)) != int(index):
        raise media.InspectionError("NO_OWNER_DECISION", f"{decision_id} is not an active owner 'dim_region' decision "
                                    f"for {project} segment {index}")
    seg = studio.segments.get(project, index)
    if seg.state not in (CHANGES_REQUESTED, FAILED):
        raise media.InspectionError("WRONG_STATE", f"segment is {seg.state}; a local edit starts from CHANGES_REQUESTED")
    if from_version is not None and not 0 < int(from_version) <= seg.current_version:
        raise media.InspectionError("BAD_VERSION", f"version {from_version} is not a version of segment {index}")
    _, _, src, _ = engine.locate(studio, project, index, int(from_version) if from_version else None)
    out = studio.segments.footage_path(project, index, studio.segments.next_version_no(project, index))
    studio.segments.begin_generation(project, index)
    try:
        out, report, args = replace.dim_region(src, out, region=region, start=start, end=end)
    except Exception as e:
        studio.segments.mark_generation_failed(project, index, f"local dim failed: {e}")
        raise
    report = dict(report, owner_decision=decision_id, reason=reason)
    edit_uid = replace.record_edit(studio, project=project, segment_index=index, operation="dim_region", source=src,
                                   inputs=[], output=out, args=args, report=report)
    new_v = studio.segments.register_generated_version(project, index, out)
    return {"new_version": new_v, "edit": edit_uid, "region": list(region), "interval": [start, end],
            "note": "owner-approved local dim; run inspect segment / qc before presenting"}


def paint_text_by_owner(studio, project, index, *, text, start, end, font, decision_id, reason, from_version=None,
                        more=()):
    """Hand-letter `text` on a plain tile between `start` and `end` under an owner decision (topic 'paint_text',
    naming this project and segment). Local and free; registered as a new version; inspected and QC'd like any other."""
    import json as _json
    from ..segments import CHANGES_REQUESTED, FAILED
    if not (reason or "").strip():
        raise media.InspectionError("NO_REASON", "say why the text is painted (the owner's words)")
    f = studio.root / "config" / "owner_decisions.json"
    od = _json.loads(f.read_text(encoding="utf-8-sig")) if f.exists() else []
    ods = od.get("decisions", od) if isinstance(od, dict) else od
    d = next((x for x in ods if isinstance(x, dict) and x.get("id") == decision_id), None)
    if not d or d.get("status") != "active" or d.get("topic") != "paint_text" or d.get("project") != project \
            or int(index) not in [int(x) for x in d.get("segments", [])]:
        raise media.InspectionError("NO_OWNER_DECISION", f"{decision_id} is not an active owner 'paint_text' decision "
                                    f"for {project} segment {index}")
    seg = studio.segments.get(project, index)
    if seg.state not in (CHANGES_REQUESTED, FAILED):
        raise media.InspectionError("WRONG_STATE", f"segment is {seg.state}; a local edit starts from CHANGES_REQUESTED")
    if from_version is not None and not 0 < int(from_version) <= seg.current_version:
        raise media.InspectionError("BAD_VERSION", f"version {from_version} is not a version of segment {index}")
    _, _, src, _ = engine.locate(studio, project, index, int(from_version) if from_version else None)
    out = studio.segments.footage_path(project, index, studio.segments.next_version_no(project, index))
    studio.segments.begin_generation(project, index)
    try:
        out, report, args = replace.paint_tracked_text(src, out, text=text, start=start, end=end, font=font,
                                                        more=more)
    except Exception as e:
        studio.segments.mark_generation_failed(project, index, f"local text paint failed: {e}")
        raise
    report = dict(report, owner_decision=decision_id, reason=reason)
    edit_uid = replace.record_edit(studio, project=project, segment_index=index, operation="paint_tracked_text",
                                   source=src, inputs=[], output=out, args=args, report=report)
    new_v = studio.segments.register_generated_version(project, index, out)
    return {"new_version": new_v, "edit": edit_uid, "text": text, "painted": report["painted_span"],
            "note": "owner-requested local lettering; run inspect segment / qc before presenting"}


RESPLICE_MAX_OFFSET = 2.0    # seconds of a replacement's head that may be skipped
RESPLICE_STRETCH = (0.88, 1.12)   # picture-only retime of one replaced shot (pre-recorded narration only)
RESPLICE_SILENCE_DB = -30.0   # ...only if every 50 ms window of it is below this level (no words)


def resplice_replacement(studio, project, index, plan_uid, *, replacement_in, reason, replacement_out=None,
                         extend_out=None):
    """Re-splice an already generated (paid) repair replacement into the SAME source version, taking it from
    `replacement_in` seconds in (local, free). Used when the generated take ran longer than its slot and the fixed
    start-aligned splice cut a line at the end, while its head is measured silence (Robert SEG09 RP-000151: "You can't
    what?" fell past the 14.5 s join; the first second of the take was room tone). Never generates, never pads; the
    skipped head must be speech-free by measurement; the result is inspected and QC'd like any other version."""
    from ..segments import CHANGES_REQUESTED, FAILED
    from .audio import windows_db
    from .repair import get_plan
    if not (reason or "").strip():
        raise media.InspectionError("NO_REASON", "say why the replacement is re-spliced")
    off = float(replacement_in)
    if not (0 < off or (extend_out is not None and off == 0)) or off > RESPLICE_MAX_OFFSET:
        raise media.InspectionError("BAD_OFFSET", f"offset must be in (0, {RESPLICE_MAX_OFFSET}] s")
    seg = studio.segments.get(project, index)
    if seg.state not in (CHANGES_REQUESTED, FAILED):
        raise media.InspectionError("WRONG_STATE", f"segment is {seg.state}; a re-splice starts from CHANGES_REQUESTED "
                                    "or FAILED")
    rp = get_plan(studio, plan_uid)
    if rp["project"] != project or rp["segment_index"] != index or not rp.get("result_version_no"):
        raise media.InspectionError("BAD_PLAN", f"{plan_uid} is not an executed repair of {project} segment {index}")
    repl = studio.root / "projects" / project / "derived" / "repairs" / plan_uid / \
        f"replacement-v{rp['result_version_no']}.mp4"
    if not repl.exists():
        raise media.InspectionError("NO_REPLACEMENT", f"{repl} is missing")
    levels = windows_db(media.pcm_mono(repl, 8000), 8000, 50)
    head = levels[:max(1, int(off / 0.05))]
    # pre-recorded narration (segments[].audio_slice): the take's own sound is discarded in the edit, so its head holds
    # no words to lose (eli5 SEG03 RP-000364: -28 dB generated room tone blocked keeping v2's stairs shot)
    prerec = _prerecorded(studio, project, index)
    # a replaced interval with no scripted line has no words to lose in its head (Reunion SEG01 RP-000410: dribbling)
    wordless = not rp["plan"].get("exact_dialogue")
    if not prerec and not wordless and (not head or max(head) >= RESPLICE_SILENCE_DB):
        raise media.InspectionError("HEAD_NOT_SILENT", f"the first {off:.2f}s of the replacement is not measured "
                                    f"silence (loudest {max(head) if head else 'n/a'} dB): it may hold words")
    _, _, src, _ = engine.locate(studio, project, index, rp["source_version_no"])
    if media.sha256(src) != rp["source_sha256"]:
        raise media.InspectionError("STALE_FILE", "the repair's source version changed since the repair")
    a, b = rp["plan"]["footage_replaced"]
    stretch = None
    if replacement_out is not None:
        # picture-only retime (pre-recorded narration): the replacement's [in, out] span - one whole shot that the
        # edit model returned a little shorter or longer - fills the original slot exactly, so the segment keeps its
        # length and nothing is padded or cut (eli5 SEG01 RP-000373: edit returned S013 at 2.08 s for a 2.29 s slot)
        if not prerec:
            raise media.InspectionError("NOT_PRERECORDED", "a retimed re-splice is allowed only when the narration is "
                                        "pre-recorded (the take's sound is discarded)")
        stretch = (b - a) / (float(replacement_out) - off)
        if not RESPLICE_STRETCH[0] <= stretch <= RESPLICE_STRETCH[1]:
            raise media.InspectionError("BAD_STRETCH", f"retime factor {stretch:.3f} is outside {RESPLICE_STRETCH}")
        tmp = repl.parent / f"retimed-{off:.3f}-{float(replacement_out):.3f}.mp4"
        if not tmp.exists():
            # -t before -i limits the INPUT span; after -i it would cut the stretched output short
            media.ffmpeg("-v", "error", "-ss", f"{off:.4f}", "-t", f"{float(replacement_out) - off:.4f}", "-i", str(repl),
                         "-an", "-vf", f"setpts={stretch:.6f}*(PTS-STARTPTS)", "-c:v", "libx264", "-crf", "16",
                         "-pix_fmt", "yuv420p", str(tmp))
        repl, off = tmp, 0.0
    length = None
    if extend_out is not None:
        # run a wordless shot on in its own take until its action ends (the segment grows; nothing is padded)
        length = float(extend_out) - off
        if not wordless or stretch:
            raise media.InspectionError("NOT_WORDLESS", "only a replaced interval with no scripted line may run on")
        if not (b - a) < length <= (b - a) + RESPLICE_MAX_EXTEND:
            raise media.InspectionError("BAD_EXTEND", f"the run-on must lengthen the slot by at most "
                                        f"{RESPLICE_MAX_EXTEND} s")
    out = studio.segments.footage_path(project, index, studio.segments.next_version_no(project, index))
    studio.segments.begin_generation(project, index)
    try:
        out, report, args = replace.splice(src, repl, out, start=a, end=b, replacement_in=off, replacement_len=length)
    except Exception as e:
        studio.segments.mark_generation_failed(project, index, f"local re-splice failed: {e}")
        raise
    report = dict(report, operation="resplice", plan=plan_uid, reason=reason, head_max_db=round(max(head), 1) if head else None,
                  retime_factor=round(stretch, 4) if stretch else None)
    edit_uid = replace.record_edit(studio, project=project, segment_index=index, operation="resplice", source=src,
                                   inputs=[repl], output=out, args=args, report=report)
    new_v = studio.segments.register_generated_version(project, index, out)
    return {"new_version": new_v, "source_version": rp["source_version_no"], "plan": plan_uid,
            "replacement_in": off, "edit": edit_uid,
            "note": "same paid replacement, spliced from a later point; run inspect segment / qc before presenting"}


RESPLICE_MAX_EXTEND = 1.5  # seconds a wordless repaired shot may run on
COMPOSITE_EDGE_DB = -20.0  # a piece may not start/end on a 50 ms window louder than this (mid-word)


def _prerecorded(studio, project, index):
    """True when the segment's narration is pre-recorded (segments[].audio_slice): the take's own sound is discarded
    in the edit, so a cut through it loses no words."""
    pf = studio.root / "projects" / project / "plan" / "shot-plan.json"
    return pf.is_file() and any(g.get("index") == index and g.get("audio_slice")
                                for g in json.loads(pf.read_text(encoding="utf-8")).get("segments", []))


def composite_takes(studio, project, index, pieces, *, reason):
    """Build a NEW version from intervals of this segment's OWN earlier versions, in order (local, free). Used when
    one take got some shots right and another take the others (Robert SEG05 v17/v18, owner FB-000076/77). Cuts are
    snapped to the frame grid; one controlled encode; 15 ms audio fades at each join. Never generates, never pads,
    never uses approved footage of another segment; refuses a cut through speech. Inspected and QC'd like any
    other version. pieces: [(version_no, start_s, end_s), ...]"""
    import subprocess
    from .audio import windows_db
    from ..segments import CHANGES_REQUESTED, FAILED
    if not (reason or "").strip():
        raise media.InspectionError("NO_REASON", "say why the takes are combined")
    if len(pieces) < 2:
        raise media.InspectionError("BAD_PIECES", "a composite needs at least two pieces")
    seg = studio.segments.get(project, index)
    if seg.state not in (CHANGES_REQUESTED, FAILED):
        raise media.InspectionError("WRONG_STATE", f"segment is {seg.state}; a composite starts from CHANGES_REQUESTED "
                                    "or FAILED")
    srcs, args, levels = [], [], {}
    prerec = _prerecorded(studio, project, index)   # eli5 SEG05: generated room tone blocked a free retime
    for v, a, b in pieces:
        if not 0 < int(v) <= seg.current_version:
            raise media.InspectionError("BAD_VERSION", f"version {v} is not a version of segment {index}")
        _, _, src, sha = engine.locate(studio, project, index, int(v))
        if media.sha256(src) != sha:
            raise media.InspectionError("STALE_FILE", f"v{v} differs from its registered hash")
        fps = media.probe(src)["video"]["fps"]
        a, b = round(float(a) * fps) / fps, round(float(b) * fps) / fps
        if not 0 <= a < b:
            raise media.InspectionError("BAD_PIECES", f"bad interval {a}-{b} in v{v}")
        lv = levels.setdefault(src, windows_db(media.pcm_mono(src, 8000), 8000, 50))
        edges = ([] if a == 0 else [int(a / 0.05)]) + ([int(b / 0.05) - 1] if int(b / 0.05) < len(lv) else [])
        loud = [round(lv[i] , 1) for i in edges if 0 <= i < len(lv) and lv[i] >= COMPOSITE_EDGE_DB]
        if loud and not prerec:
            raise media.InspectionError("CUT_THROUGH_SPEECH", f"v{v} {a:.3f}-{b:.3f}: edge window {loud} dB")
        srcs.append(src); args.append((int(v), a, b))
    out = studio.segments.footage_path(project, index, studio.segments.next_version_no(project, index))
    studio.segments.begin_generation(project, index)
    try:
        cmd, fc = ["ffmpeg", "-y", "-loglevel", "error"], []
        for i, (src, (v, a, b)) in enumerate(zip(srcs, args)):
            cmd += ["-i", str(src)]
            d = b - a
            fc.append(f"[{i}:v]trim=start={a}:end={b},setpts=PTS-STARTPTS[v{i}]")
            fc.append(f"[{i}:a]atrim=start={a}:end={b},asetpts=PTS-STARTPTS,afade=t=in:d=0.015,"
                      f"afade=t=out:st={max(0.0, d - 0.015):.4f}:d=0.015[a{i}]")
        n = len(args)
        fc.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]")
        out.parent.mkdir(parents=True, exist_ok=True)
        cmd += ["-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "16",
                "-preset", "slow", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(out)]
        subprocess.run(cmd, check=True)
    except Exception as e:
        studio.segments.mark_generation_failed(project, index, f"local composite failed: {e}")
        raise
    report = {"operation": "composite_takes", "pieces": [list(p) for p in args], "reason": reason,
              "duration": media.probe(out)["duration"]}
    edit_uid = replace.record_edit(studio, project=project, segment_index=index, operation="composite_takes",
                                   source=srcs[0], inputs=srcs[1:], output=out, args=cmd[4:], report=report)
    new_v = studio.segments.register_generated_version(project, index, out)
    return {"new_version": new_v, **report, "edit": edit_uid,
            "note": "one controlled encode of the segment's own takes; run inspect segment / qc before presenting"}


def grade_interval(studio, project, index, *, start, end, contrast, brightness, saturation, reason):
    """Colour-match one shot of the current version (local, free); everything else is kept. Same state rules as
    every local edit; the result is inspected and QC'd like any other version."""
    from ..segments import CHANGES_REQUESTED, FAILED
    if not (reason or "").strip():
        raise media.InspectionError("NO_REASON", "say why the shot is graded (e.g. the owner's words)")
    seg = studio.segments.get(project, index)
    if seg.state not in (CHANGES_REQUESTED, FAILED):
        raise media.InspectionError("WRONG_STATE", f"segment is {seg.state}; a grade starts from CHANGES_REQUESTED "
                                    "or FAILED")
    _, ver, src, sha = engine.locate(studio, project, index, seg.current_version)
    out = studio.segments.footage_path(project, index, studio.segments.next_version_no(project, index))
    studio.segments.begin_generation(project, index)
    try:
        out, report, args = replace.grade_interval(src, out, start=start, end=end, contrast=contrast,
                                                   brightness=brightness, saturation=saturation)
    except Exception as e:
        studio.segments.mark_generation_failed(project, index, f"local grade failed: {e}")
        raise
    report = dict(report, reason=reason, source_version=seg.current_version)
    edit_uid = replace.record_edit(studio, project=project, segment_index=index, operation="grade_interval", source=src,
                                   inputs=[], output=out, args=args, report=report)
    new_v = studio.segments.register_generated_version(project, index, out)
    return {"new_version": new_v, "source_version": seg.current_version, "edit": edit_uid,
            "note": "one shot colour-matched; run inspect segment / qc before presenting"}


def clean_audio(studio, project, index, *, reason, fill=None, from_version=None):
    """Denoise the current version's soundtrack (local, free); the picture is copied bit for bit. Starts from
    CHANGES_REQUESTED or FAILED like every local edit; the result is inspected and QC'd like any other version."""
    from ..segments import CHANGES_REQUESTED, FAILED
    if not (reason or "").strip():
        raise media.InspectionError("NO_REASON", "say why the sound is cleaned (e.g. the owner's words)")
    seg = studio.segments.get(project, index)
    if seg.state not in (CHANGES_REQUESTED, FAILED):
        raise media.InspectionError("WRONG_STATE", f"segment is {seg.state}; a clean-up starts from CHANGES_REQUESTED "
                                    "or FAILED")
    src_v = int(from_version or seg.current_version)  # e.g. re-clean from the original, not a cleaned copy
    _, ver, src, sha = engine.locate(studio, project, index, src_v)
    out = studio.segments.footage_path(project, index, studio.segments.next_version_no(project, index))
    studio.segments.begin_generation(project, index)
    try:
        out, report, args = replace.clean_audio(src, out, fill=fill)
    except Exception as e:
        studio.segments.mark_generation_failed(project, index, f"local audio clean-up failed: {e}")
        raise
    report = dict(report, reason=reason, source_version=src_v)
    edit_uid = replace.record_edit(studio, project=project, segment_index=index, operation="clean_audio", source=src,
                                   inputs=[], output=out, args=args, report=report)
    new_v = studio.segments.register_generated_version(project, index, out)
    return {"new_version": new_v, "source_version": src_v, "edit": edit_uid,
            "note": "same picture, denoised sound; run inspect segment / qc before presenting"}


def carry_sound(studio, project, index, *, from_version, until, reason):
    """Current version's picture with an EARLIER version's sound up to `until` seconds (local, free): finishes a word
    that a repair join on a picture cut clipped. The switch point must be measured quiet in both versions, so it can
    never cut speech. Starts from CHANGES_REQUESTED or FAILED; inspected and QC'd like any other version."""
    from .audio import windows_db
    from ..segments import CHANGES_REQUESTED, FAILED
    if not (reason or "").strip():
        raise media.InspectionError("NO_REASON", "say why the earlier sound is kept")
    seg = studio.segments.get(project, index)
    if seg.state not in (CHANGES_REQUESTED, FAILED):
        raise media.InspectionError("WRONG_STATE", f"segment is {seg.state}; this starts from CHANGES_REQUESTED or FAILED")
    if not 0 < int(from_version) < seg.current_version:
        raise media.InspectionError("BAD_VERSION", f"version {from_version} is not an earlier version of segment {index}")
    _, _, cur, _ = engine.locate(studio, project, index, seg.current_version)
    _, _, old, sha = engine.locate(studio, project, index, int(from_version))
    if media.sha256(old) != sha:
        raise media.InspectionError("STALE_FILE", f"v{from_version} differs from its registered hash")
    k = int(float(until) / 0.05)
    for src in (cur, old):
        lv = windows_db(media.pcm_mono(src, 8000), 8000, 50)
        if k >= len(lv) or lv[k] >= COMPOSITE_EDGE_DB:
            raise media.InspectionError("CUT_THROUGH_SPEECH", f"the sound at {until} s is not quiet in {src.name}")
    out = studio.segments.footage_path(project, index, studio.segments.next_version_no(project, index))
    studio.segments.begin_generation(project, index)
    try:
        out, report, args = replace.carry_sound(cur, old, out, until=until)
    except Exception as e:
        studio.segments.mark_generation_failed(project, index, f"local sound carry failed: {e}")
        raise
    report = dict(report, reason=reason, sound_from_version=int(from_version))
    edit_uid = replace.record_edit(studio, project=project, segment_index=index, operation="carry_sound", source=cur,
                                   inputs=[old], output=out, args=args, report=report)
    new_v = studio.segments.register_generated_version(project, index, out)
    return {"new_version": new_v, "edit": edit_uid, **report,
            "note": "same picture; run inspect segment / qc before presenting"}


def time_card(studio, project, index, *, text, reason, start=0.3, end=3.0, rewind=1.0, from_version=None):
    """Burn the script's own on-screen text over the opening with a rewind look (local, free). The text must appear
    word for word in the locked script ledger; nothing else may be written on screen."""
    import json as _json
    from ..segments import CHANGES_REQUESTED, FAILED
    if not (reason or "").strip():
        raise media.InspectionError("NO_REASON", "say why the card is added (the owner's words)")
    led = _json.loads((studio.root / "projects" / project / "script" / "ledger.json").read_text(encoding="utf-8"))
    if not text.strip() or not any(text in ln.get("text", "") for ln in led.get("lines", [])):
        raise media.InspectionError("NOT_IN_SCRIPT", f"'{text}' is not on-screen text from the locked script")
    seg = studio.segments.get(project, index)
    if seg.state not in (CHANGES_REQUESTED, FAILED):
        raise media.InspectionError("WRONG_STATE", f"segment is {seg.state}; a card starts from CHANGES_REQUESTED or FAILED")
    src_v = int(from_version or seg.current_version)
    _, ver, src, sha = engine.locate(studio, project, index, src_v)
    out = studio.segments.footage_path(project, index, studio.segments.next_version_no(project, index))
    studio.segments.begin_generation(project, index)
    try:
        out, report, args = replace.time_card(src, out, text=text, start=start, end=end, rewind=rewind)
    except Exception as e:
        studio.segments.mark_generation_failed(project, index, f"time card failed: {e}")
        raise
    report = dict(report, reason=reason, source_version=src_v)
    edit_uid = replace.record_edit(studio, project=project, segment_index=index, operation="time_card", source=src,
                                   inputs=[], output=out, args=args, report=report)
    new_v = studio.segments.register_generated_version(project, index, out)
    return {"new_version": new_v, "source_version": src_v, "edit": edit_uid,
            "note": "script on-screen text + rewind look; sound and timing unchanged; run inspect segment / qc"}


def restore_version(studio, project, index, from_version, *, reason):
    """Restore an earlier version's exact bytes as a NEW version (local, free). Used when the owner chooses an earlier
    take over later repairs. Never touches approved footage; the earlier file must still match its registered hash.
    The restored version is inspected and QC'd like any other version."""
    import shutil
    from ..segments import CHANGES_REQUESTED, FAILED
    if not (reason or "").strip():
        raise media.InspectionError("NO_REASON", "say why the earlier version is restored (e.g. the owner's words)")
    seg = studio.segments.get(project, index)
    if seg.state not in (CHANGES_REQUESTED, FAILED):
        raise media.InspectionError("WRONG_STATE", f"segment is {seg.state}; a restore starts from CHANGES_REQUESTED "
                                    "or FAILED")
    # the current version is allowed too: the owner reopened it, then chose to keep it as is (Robert SEG06/SEG10,
    # 2026-12-02); the copy is still a new version that only the owner can approve
    if not 0 < int(from_version) <= seg.current_version:
        raise media.InspectionError("BAD_VERSION", f"version {from_version} is not an existing version of segment {index}")
    _, ver, src, sha = engine.locate(studio, project, index, int(from_version))
    out = studio.segments.footage_path(project, index, studio.segments.next_version_no(project, index))
    studio.segments.begin_generation(project, index)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
        if media.sha256(out) != sha:
            raise media.InspectionError("COPY_MISMATCH", "the restored copy does not match the earlier version's bytes")
    except Exception as e:
        studio.segments.mark_generation_failed(project, index, str(e))
        raise
    report = {"operation": "restore_version", "from_version": int(from_version), "sha256": sha, "reason": reason}
    edit_uid = replace.record_edit(studio, project=project, segment_index=index, operation="restore_version",
                                   source=src, inputs=[], output=out, args=["restore", from_version], report=report)
    new_v = studio.segments.register_generated_version(project, index, out)
    return {"new_version": new_v, "from_version": int(from_version), "sha256": sha, "edit": edit_uid,
            "note": "byte-identical copy of an earlier version; run inspect segment / qc before presenting"}
