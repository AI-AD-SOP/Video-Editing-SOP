"""Continuity records: PLANNED states (from the shot plan) vs OBSERVED states (from actual footage).

SOP Section 09: never assume the generator followed the plan. The observed ending of the latest
*accepted* segment is the source for the next segment's beginning.

Observation values are either the string "unknown" or {"value": ..., "evidence": [{"type", "ref", ...}]}.
A known value without evidence is invalid. Unknown is a status, not a pass.

This module does the deterministic part: structure, evidence, hash binding and simple carry-forward
checks. Visual/audio comparison of real frames is a later phase (Continuity Engine, Phase 7).
"""

from ..validation import (BLOCKER, INFO, MAJOR, MINOR, UNKNOWN, Enum, Issue, check_fields, spoken_lines)

EVIDENCE_TYPES = {"frame", "excerpt", "audio", "transcript", "owner_statement", "metadata"}
RECORD_STATUS = {"candidate", "accepted"}

OBSERVED_SPEC = {
    "schema_version": int, "kind": Enum({"observed"}), "project_id": str, "segment_id": str, "segment_index": int,
    "version_no": int, "source_sha256": str, "status": Enum(RECORD_STATUS), "recorded_at": str, "recorded_by": str,
    "ending_state": {
        "story_day": None, "story_time": None, "location_id": None, "characters": list, "props": list,
        "products": list,
        "environment": {"layout": None, "lighting": None, "color": None},
        "camera": {"position": None, "composition": None, "screen_direction": None, "movement": None},
        "last_completed_action": None, "last_spoken_line_id": None,
        "audio": {"ambience": None, "voice_reference": None},
        "end_frame_ref": None,
    },
    "accepted_deviations": list,
}
OBS_CHARACTER_KEYS = ("character_id", "face_hair_grooming", "wardrobe_state_id", "accessories", "emotional_state",
                      "posture", "body_orientation", "screen_position", "gaze", "hands", "held_objects")
DEVIATION_SPEC = {"field": str, "planned": str, "observed": str, "impact": str, "accepted_by_owner": bool}


def is_unknown(v):
    return v == UNKNOWN


def value_of(v):
    return None if is_unknown(v) or not isinstance(v, dict) else v.get("value")


def _check_observation(v, ref, issues):
    if is_unknown(v):
        return
    if not isinstance(v, dict) or "value" not in v:
        issues.append(Issue(BLOCKER, "BAD_OBSERVATION", "use 'unknown' or {value, evidence}", ref))
        return
    ev = v.get("evidence")
    if not isinstance(ev, list) or not ev:
        issues.append(Issue(BLOCKER, "OBSERVATION_WITHOUT_EVIDENCE",
                            "a known observation needs evidence; otherwise record 'unknown'", ref))
        return
    for e in ev:
        if not isinstance(e, dict) or e.get("type") not in EVIDENCE_TYPES or not str(e.get("ref", "")).strip():
            issues.append(Issue(BLOCKER, "BAD_EVIDENCE", f"evidence needs type in {sorted(EVIDENCE_TYPES)} and ref", ref))


def _walk_observations(spec, record, ref, issues):
    for key, expected in spec.items():
        where = f"{ref}.{key}"
        if key not in record:
            issues.append(Issue(BLOCKER, "MISSING_FIELD", f"required field '{key}' is missing", where))
        elif isinstance(expected, dict):
            if not isinstance(record[key], dict):
                issues.append(Issue(BLOCKER, "NOT_AN_OBJECT", "expected an object", where))
            else:
                _walk_observations(expected, record[key], where, issues)
        elif expected is None:
            _check_observation(record[key], where, issues)
        elif expected is list and not isinstance(record[key], list):
            issues.append(Issue(BLOCKER, "INVALID_FIELD", "expected a list", where))


def validate_observed_record(rec) -> list:
    issues = []
    top = {k: v for k, v in OBSERVED_SPEC.items() if k != "ending_state"}
    if not check_fields(rec, top, "observed", issues):
        return issues
    if "ending_state" not in rec or not isinstance(rec["ending_state"], dict):
        issues.append(Issue(BLOCKER, "MISSING_FIELD", "ending_state is required", "observed.ending_state"))
        return issues
    _walk_observations(OBSERVED_SPEC["ending_state"], rec["ending_state"], "observed.ending_state", issues)
    es = rec["ending_state"]
    for i, c in enumerate(es.get("characters", []), 1):
        ref = f"observed.ending_state.characters[{i}]"
        if not isinstance(c, dict) or not isinstance(c.get("character_id"), str):
            issues.append(Issue(BLOCKER, "MISSING_FIELD", "character_id is required", ref))
            continue
        for k in OBS_CHARACTER_KEYS[1:]:
            if k not in c:
                issues.append(Issue(BLOCKER, "MISSING_FIELD", f"'{k}' is missing (use 'unknown')", f"{ref}.{k}"))
            else:
                _check_observation(c[k], f"{ref}.{k}", issues)
    for coll in ("props", "products"):
        for i, p in enumerate(es.get(coll, []), 1):
            ref = f"observed.ending_state.{coll}[{i}]"
            if not isinstance(p, dict) or not isinstance(p.get("id"), str):
                issues.append(Issue(BLOCKER, "MISSING_FIELD", "id is required", ref))
                continue
            for k in ("location", "condition"):
                if k not in p:
                    issues.append(Issue(BLOCKER, "MISSING_FIELD", f"'{k}' is missing (use 'unknown')", f"{ref}.{k}"))
                else:
                    _check_observation(p[k], f"{ref}.{k}", issues)
    for i, d in enumerate(rec["accepted_deviations"], 1):
        check_fields(d, DEVIATION_SPEC, f"observed.accepted_deviations[{i}]", issues)
    return issues


def check_record_against_approval(rec, studio) -> list:
    """An ACCEPTED observed record must belong to the exact, currently valid approved version."""
    issues = []
    project, idx = rec.get("project_id"), rec.get("segment_index")
    try:
        seg = studio.segments.get(project, idx)
    except Exception as e:  # noqa: BLE001
        return [Issue(BLOCKER, "UNKNOWN_SEGMENT", str(e), f"{project}:{idx}")]
    ok, why = studio.segments.approval_status(project, idx)
    if rec.get("status") == "accepted":
        if not ok:
            issues.append(Issue(BLOCKER, "ACCEPTED_WITHOUT_APPROVAL",
                                f"observed record is 'accepted' but {why}", f"{project}:{idx}"))
        elif rec.get("version_no") != seg.approved_version or rec.get("source_sha256") != seg.approved_hash:
            issues.append(Issue(BLOCKER, "STALE_CONTINUITY_RECORD",
                                "observed record describes a different version than the approved one",
                                f"{project}:{idx}"))
    return issues


def _first_shot_of_segment(plan, index):
    segs = [s for s in plan.get("segments", []) if s.get("index") == index]
    if not segs or not segs[0].get("shot_ids"):
        return None
    sid = segs[0]["shot_ids"][0]
    return next((s for s in plan.get("shots", []) if s.get("shot_id") == sid), None)


def check_transition(prev_observed, plan, ledger, next_index) -> list:
    """Deterministic pre-generation comparison: accepted ending of segment N-1 vs planned start of N.

    Returns issues. A missing/unaccepted observed record is a BLOCKER: generation must not proceed on
    the assumption that the previous segment matched its plan.
    """
    ref = f"segment {next_index}"
    if next_index == 1:
        return []
    if prev_observed is None:
        return [Issue(BLOCKER, "MISSING_CONTINUITY_RECORD",
                      f"no observed ending record for approved segment {next_index - 1}", ref)]
    issues = validate_observed_record(prev_observed)
    if issues:
        return issues
    if prev_observed["status"] != "accepted" or prev_observed["segment_index"] != next_index - 1:
        return [Issue(BLOCKER, "CONTINUITY_RECORD_NOT_ACCEPTED",
                      f"the ending record for segment {next_index - 1} is not the accepted record", ref)]
    shot = _first_shot_of_segment(plan, next_index)
    if shot is None:
        return [Issue(BLOCKER, "MISSING_SHOT", f"segment {next_index} has no first shot", ref)]
    es = prev_observed["ending_state"]
    sid = shot.get("shot_id", ref)
    changes = {c.get("field") for c in shot.get("boundary", {}).get("intentional_changes", []) if isinstance(c, dict)}

    # dialogue progression: next spoken line must follow the last line actually heard
    lines = spoken_lines(ledger)
    last = value_of(es["last_spoken_line_id"])
    first_line = next((l["line_id"] for l in shot.get("audio", {}).get("lines", []) if isinstance(l, dict)), None)
    if last is None:
        issues.append(Issue(BLOCKER, "LAST_LINE_UNVERIFIED",
                            "the last spoken line of the previous segment is unknown; verify it before continuing", sid))
    else:
        ids = [l["line_id"] for l in lines]
        if last in ids and first_line is not None:
            expected = ids[ids.index(last) + 1] if ids.index(last) + 1 < len(ids) else None
            if first_line != expected:
                issues.append(Issue(BLOCKER, "DIALOGUE_GAP_OR_REPEAT",
                                    f"previous segment ended on {last}; next segment starts on {first_line}, "
                                    f"expected {expected}", sid))

    # time & place
    prev_day = value_of(es["story_day"])
    same_moment = prev_day is not None and shot.get("story_day") == prev_day
    if prev_day is None:
        issues.append(Issue(MAJOR, "STORY_DAY_UNVERIFIED", "previous ending's story day is unknown", sid))
    elif shot.get("story_day", 0) < prev_day and not shot.get("flashback"):
        issues.append(Issue(BLOCKER, "TIME_REVERSAL", "next segment starts earlier than the previous one ended", sid))
    elif shot.get("story_day", 0) > prev_day and not (shot.get("boundary", {}).get("day_change_cue") or "").strip():
        issues.append(Issue(MAJOR, "DAY_CHANGE_WITHOUT_CUE", "new day needs an establishing cue", sid))
    prev_loc = value_of(es["location_id"])
    if same_moment and prev_loc is not None and shot.get("location_id") != prev_loc and "location" not in changes:
        issues.append(Issue(MAJOR, "LOCATION_JUMP", f"location changes from {prev_loc} without a planned reason", sid))

    # characters: wardrobe and held objects carry forward within the same moment
    planned = {c.get("character_id"): c for c in shot.get("characters", []) if isinstance(c, dict)}
    for oc in es["characters"]:
        cid = oc.get("character_id")
        if cid not in planned or not same_moment:
            continue
        pc = planned[cid]
        ow = value_of(oc.get("wardrobe_state_id", UNKNOWN))
        if ow is None:
            issues.append(Issue(MAJOR, "WARDROBE_UNVERIFIED", f"{cid}'s observed wardrobe is unknown", sid))
        elif ow != pc.get("wardrobe_state_id") and f"wardrobe:{cid}" not in changes:
            issues.append(Issue(BLOCKER, "WARDROBE_MISMATCH",
                                f"{cid} ended in '{ow}' but the next segment plans '{pc.get('wardrobe_state_id')}'",
                                sid))
        held = value_of(oc.get("held_objects", UNKNOWN))
        if isinstance(held, list):
            for obj in held:
                if obj not in pc.get("props_held", []) and f"prop:{obj}" not in changes:
                    issues.append(Issue(MAJOR, "HELD_OBJECT_DROPPED",
                                        f"{cid} was observed holding '{obj}'; the next segment does not account for it. "
                                        "Adapt the plan to the accepted footage (do not assume the plan happened)",
                                        sid))
    for d in prev_observed["accepted_deviations"]:
        if isinstance(d, dict) and not d.get("accepted_by_owner"):
            issues.append(Issue(BLOCKER, "UNACCEPTED_DEVIATION",
                                f"deviation in {d.get('field')} was not accepted by the owner", sid))
    issues.append(Issue(INFO, "JUDGMENT_CHECKS_PENDING",
                        "screen direction, gaze, lighting, pose and audio-ambience continuity need AI/human review",
                        sid, method="ai_judgment"))
    return issues


__all__ = ["validate_observed_record", "check_record_against_approval", "check_transition", "MINOR"]
