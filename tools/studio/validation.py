"""Deterministic validation of structured production records (SOP Sections 03, 05-09, 15).

These checks are objective and repeatable. They do NOT judge creative quality, resemblance, acting or
pacing. Those are AI/human judgments, recorded separately with method='ai_judgment' or 'human'.

Every function returns a list of Issue objects. An empty list means "no deterministic problems found".
It does not mean the plan is creatively good.
"""

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path

SCHEMA_VERSION = 1

BLOCKER, MAJOR, MINOR, INFO = "BLOCKER", "MAJOR", "MINOR", "INFO"
SEVERITIES = (BLOCKER, MAJOR, MINOR, INFO)

LINE_KINDS = {"spoken", "narration", "stage_direction", "scene_cue"}
SPOKEN_KINDS = {"spoken", "narration"}
PRESENCE = {"on_screen", "off_screen", "narration"}
TRANSITIONS = {"reaction", "motivated_angle_change", "insert", "scene_change", "continuity_extension", "end"}
ASSET_TYPES = {"script", "style_reference_video", "packaging_image", "character_sheet", "character_derived",
               "environment_reference", "prop_reference", "voice_sample", "wardrobe_reference", "brand_guidance",
               "claims_evidence",
               "boundary_frame", "other"}
APPROVAL = {"approved", "pending", "rejected", "not_required", "superseded"}
PERMISSION = {"granted", "not_granted", "unknown"}
CLAIM_STATUS = {"approved_substantiated", "needs_compliance_review", "unresolved", "prohibited"}
CLEARANCE_ROLES = {"brand", "compliance", "legal"}
MOVEMENT = {"static", "motivated"}
UNKNOWN = "unknown"


@dataclass(frozen=True)
class Issue:
    severity: str
    code: str
    message: str
    ref: str = ""
    method: str = "deterministic"

    def as_dict(self):
        return asdict(self)


def blocking(issues):
    return [i for i in issues if i.severity in (BLOCKER, MAJOR)]


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- field checking
class Enum(frozenset):
    pass


def _type_ok(value, expected):
    if isinstance(expected, Enum):
        return value in expected
    if expected is str:
        return isinstance(value, str) and value.strip() != ""
    if expected == "str?":
        return value is None or (isinstance(value, str) and value.strip() != "")
    if expected == "text":  # string, may be empty only if explicitly 'none'
        return isinstance(value, str) and value.strip() != ""
    if expected is float:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected is int:
        return isinstance(value, int) and not isinstance(value, bool)
    if expected is bool:
        return isinstance(value, bool)
    if expected is list:
        return isinstance(value, list)
    if expected is dict:
        return isinstance(value, dict)
    raise ValueError(expected)


def check_fields(record, spec: dict, ref: str, issues: list, severity=BLOCKER):
    """Every key in spec must exist with the right type. Nested dicts in spec are checked recursively."""
    if not isinstance(record, dict):
        issues.append(Issue(severity, "NOT_AN_OBJECT", "expected an object", ref))
        return False
    ok = True
    for key, expected in spec.items():
        where = f"{ref}.{key}" if ref else key
        if key not in record:
            issues.append(Issue(severity, "MISSING_FIELD", f"required field '{key}' is missing", where))
            ok = False
            continue
        if isinstance(expected, dict):
            ok = check_fields(record[key], expected, where, issues, severity) and ok
        elif not _type_ok(record[key], expected):
            allowed = f" (allowed: {sorted(expected)})" if isinstance(expected, Enum) else ""
            issues.append(Issue(severity, "INVALID_FIELD", f"'{key}' has an invalid value{allowed}", where))
            ok = False
    return ok


# --------------------------------------------------------------------------- specs (SOP Section 07 etc.)
LEDGER_SPEC = {"schema_version": int, "project_id": str, "source_asset_id": str, "source_sha256": str,
               "locked": bool, "lines": list}
LINE_SPEC = {"line_id": str, "order": int, "kind": Enum(LINE_KINDS), "text": str, "speaker": "str?",
             "presence": "str?", "contains_claim": bool, "claim_ids": list, "is_cta": bool, "ambiguity": "str?"}

MANIFEST_SPEC = {"schema_version": int, "project_id": str, "assets": list}
ASSET_SPEC = {"asset_id": str, "type": Enum(ASSET_TYPES), "path": str, "sha256": str, "version": int,
              "source": str, "permission_to_use": Enum(PERMISSION), "approval_status": Enum(APPROVAL),
              "purpose": str, "derived_from": "str?"}

CLAIMS_SPEC = {"schema_version": int, "project_id": str, "claims": list}
CLAIM_SPEC = {"claim_id": str, "line_ids": list, "text": str, "status": Enum(CLAIM_STATUS), "evidence_ref": "str?",
              "decided_by": "str?"}

SHOT_CHARACTER_SPEC = {"character_id": str, "reference_asset_ids": list, "wardrobe_state_id": str, "grooming": str,
                       "accessories": str, "emotional_state": str, "start_pose": str, "screen_position": str,
                       "gaze_target": str, "body_orientation": str, "hands": str, "props_held": list}
AUDIO_LINE_SPEC = {"line_id": str, "text": str, "speaker": str, "delivery": str, "presence": Enum(PRESENCE)}
SHOT_SPEC = {
    "shot_id": str, "scene_id": str, "segment_id": str, "prev_shot_id": "str?", "next_shot_id": "str?",
    "story_day": int, "story_time": str, "location_id": str, "characters": list,
    "environment": {"layout": str, "light_direction": str},
    "camera": {"shot_size": str, "height": str, "angle": str, "screen_direction": str, "focal_subject": str,
               "framing": str, "visible": str, "excluded": str,
               "movement": {"type": Enum(MOVEMENT), "start_composition": str, "end_composition": str,
                            "motivation": str}},
    "performance": {"actions": list, "timing": str, "expressions": str, "body_language": str,
                    "object_handling": str, "supporting_behavior": str},
    "audio": {"lines": list, "ambience": str, "sound_cues": str, "music": str, "lip_sync": str},
    "timing": {"estimated_seconds": float},
    "purpose": str, "new_information": str,
    "boundary": {"first_state": str, "last_state": str, "completed_action": str, "props_state": str, "gaze": str,
                 "camera_relationship": str, "transition_to_next": Enum(TRANSITIONS), "carry_forward": list,
                 "intentional_changes": list, "failure_modes": list, "pass_fail_evidence": list},
    "product": {"appears": bool, "asset_ids": list},
    "generation_restrictions": list,
}
SEGMENT_SPEC = {"segment_id": str, "index": int, "shot_ids": list, "is_final": bool, "planned_seconds": float,
                "rationale": str, "reference_strategy": str}
PLAN_SPEC = {"schema_version": int, "project_id": str, "plan_version": int, "characters": list, "voices": list,
             "shots": list, "segments": list}
PLAN_CHARACTER_SPEC = {"character_id": str, "identity_asset_ids": list, "voice_id": "str?", "speaking": bool}
CHANGE_SPEC = {"field": str, "to": str, "reason": str}


# --------------------------------------------------------------------------- script ledger
def validate_ledger(ledger) -> list:
    issues = []
    if not check_fields(ledger, LEDGER_SPEC, "ledger", issues):
        return issues
    if ledger["locked"] is not True:
        issues.append(Issue(BLOCKER, "SCRIPT_NOT_LOCKED", "the script ledger must be locked before planning", "ledger"))
    seen = set()
    for i, line in enumerate(ledger["lines"], 1):
        ref = f"ledger.lines[{i}]"
        if not check_fields(line, LINE_SPEC, ref, issues):
            continue
        ref = line["line_id"]
        if line["line_id"] in seen:
            issues.append(Issue(BLOCKER, "DUPLICATE_LINE_ID", f"line ID {line['line_id']} appears twice", ref))
        seen.add(line["line_id"])
        if line["order"] != i:
            issues.append(Issue(BLOCKER, "LINE_ORDER", f"line order is {line['order']}, expected {i}", ref))
        if line["kind"] in SPOKEN_KINDS and not line["speaker"]:
            issues.append(Issue(BLOCKER, "SPEAKER_MISSING", "spoken line has no speaker; flag it, do not guess", ref))
        if line["ambiguity"]:
            issues.append(Issue(BLOCKER, "AMBIGUOUS_LINE", f"unresolved ambiguity: {line['ambiguity']}", ref))
        if line["contains_claim"] and not line["claim_ids"]:
            issues.append(Issue(BLOCKER, "CLAIM_NOT_REGISTERED", "line contains a claim with no claim record", ref))
    return issues


def spoken_lines(ledger):
    return [l for l in ledger.get("lines", []) if isinstance(l, dict) and l.get("kind") in SPOKEN_KINDS]


# --------------------------------------------------------------------------- assets
def validate_manifest(manifest, root=None) -> list:
    """Check required fields, unique IDs, derivation and (when root is given) file presence and hashes."""
    issues = []
    if not check_fields(manifest, MANIFEST_SPEC, "manifest", issues):
        return issues
    by_id = {}
    for i, a in enumerate(manifest["assets"], 1):
        if not check_fields(a, ASSET_SPEC, f"manifest.assets[{i}]", issues):
            continue
        if a["asset_id"] in by_id:
            issues.append(Issue(BLOCKER, "DUPLICATE_ASSET_ID", f"asset ID {a['asset_id']} appears twice", a["asset_id"]))
        by_id[a["asset_id"]] = a
    for a in by_id.values():
        ref = a["asset_id"]
        parent = a.get("derived_from")
        if parent:
            if parent not in by_id:
                issues.append(Issue(BLOCKER, "UNKNOWN_PARENT_ASSET", f"derived from unknown asset {parent}", ref))
            elif a["approval_status"] == "approved" and by_id[parent]["approval_status"] != "approved":
                issues.append(Issue(BLOCKER, "DERIVED_FROM_UNAPPROVED",
                                    f"approved derived asset comes from unapproved {parent}", ref))
        if a["approval_status"] == "approved" and a["permission_to_use"] != "granted":
            issues.append(Issue(BLOCKER, "NO_PERMISSION", "asset is approved but permission to use is not granted", ref))
        if root is not None:
            path = Path(root) / a["path"]
            if not path.is_file():
                issues.append(Issue(BLOCKER, "ASSET_MISSING", f"file not found: {a['path']}", ref))
            elif file_sha256(path) != a["sha256"]:
                issues.append(Issue(BLOCKER, "STALE_ASSET",
                                    "file contents differ from the registered hash (changed or replaced)", ref))
    return issues


def _assets(manifest):
    return {a.get("asset_id"): a for a in manifest.get("assets", []) if isinstance(a, dict)}


def check_asset_reference(asset_id, assets, ref, issues, purpose):
    a = assets.get(asset_id)
    if a is None:
        issues.append(Issue(BLOCKER, "UNKNOWN_ASSET", f"{purpose} references unknown asset {asset_id}", ref))
    elif a.get("approval_status") == "superseded":
        issues.append(Issue(BLOCKER, "STALE_ASSET_REFERENCE",
                            f"{purpose} references superseded asset {asset_id}; use the current approved version", ref))
    elif a.get("approval_status") != "approved":
        issues.append(Issue(BLOCKER, "UNAPPROVED_ASSET",
                            f"{purpose} references {asset_id}, which is '{a.get('approval_status')}'", ref))


# --------------------------------------------------------------------------- claims
def validate_claims(claims, ledger) -> list:
    issues = []
    if not check_fields(claims, CLAIMS_SPEC, "claims", issues):
        return issues
    by_id = {}
    for i, c in enumerate(claims["claims"], 1):
        if check_fields(c, CLAIM_SPEC, f"claims.claims[{i}]", issues):
            by_id[c["claim_id"]] = c
    for line in ledger.get("lines", []):
        for cid in line.get("claim_ids", []) or []:
            c = by_id.get(cid)
            if c is None:
                issues.append(Issue(BLOCKER, "UNKNOWN_CLAIM", f"claim {cid} is not in the claims register",
                                    line.get("line_id", "")))
            elif c["status"] != "approved_substantiated":
                issues.append(Issue(BLOCKER, "CLAIM_HOLD",
                                    f"claim {cid} is '{c['status']}': hold affected production for brand/compliance "
                                    "review; the script must not be rewritten silently", line.get("line_id", "")))
    # Owner decision OD-005: substantiation + brand/compliance clearance; creative approval is not clearance
    for cid, c in by_id.items():
        if c["status"] != "approved_substantiated":
            continue
        clr = c.get("clearance") if isinstance(c.get("clearance"), dict) else {}
        if not (c.get("evidence_ref") or "").strip():
            issues.append(Issue(BLOCKER, "CLAIM_NOT_SUBSTANTIATED", "approved claim has no documented substantiation",
                                cid))
        if clr.get("role") not in CLEARANCE_ROLES or not all(str(clr.get(k, "")).strip() for k in ("by", "date", "ref")):
            issues.append(Issue(BLOCKER, "CLAIM_NOT_CLEARED",
                                f"approved claim needs clearance {{by, role in {sorted(CLEARANCE_ROLES)}, date, ref}}; "
                                "owner creative approval alone is not clearance (OD-005)", cid))
    return issues


# --------------------------------------------------------------------------- shot plan
def estimate_speech_seconds(text: str, words_per_second: float) -> float:
    return len(text.split()) / words_per_second


def validate_plan(ledger, plan, manifest, claims, settings) -> list:
    """Deterministic preflight of the shot plan + segment map (SOP Sections 06-08)."""
    issues = []
    if not check_fields(plan, PLAN_SPEC, "plan", issues):
        return issues
    wps = float(settings.get("words_per_second", 2.5))
    tolerance = float(settings.get("final_segment_tolerance_seconds", 2.0))
    target = float(settings.get("target_segment_seconds", 30))
    provider_max = settings.get("provider_max_segment_seconds")
    assets = _assets(manifest)
    ledger_lines = {l["line_id"]: l for l in ledger.get("lines", []) if isinstance(l, dict) and "line_id" in l}

    # characters & voices
    chars = {}
    voice_ids = {v.get("voice_id") for v in plan["voices"] if isinstance(v, dict)}
    for i, c in enumerate(plan["characters"], 1):
        if not check_fields(c, PLAN_CHARACTER_SPEC, f"plan.characters[{i}]", issues):
            continue
        chars[c["character_id"]] = c
        if not c["identity_asset_ids"]:
            issues.append(Issue(BLOCKER, "NO_IDENTITY_ASSET", "character has no approved identity reference",
                                c["character_id"]))
        for aid in c["identity_asset_ids"]:
            check_asset_reference(aid, assets, c["character_id"], issues, "character identity")
        if c["speaking"] and (not c["voice_id"] or c["voice_id"] not in voice_ids):
            issues.append(Issue(BLOCKER, "NO_VOICE_ID", "speaking character has no voice-bible entry",
                                c["character_id"]))

    # shots: fields and unique IDs
    shots, order = {}, []
    for i, s in enumerate(plan["shots"], 1):
        if not check_fields(s, SHOT_SPEC, f"plan.shots[{i}]", issues):
            continue
        if s["shot_id"] in shots:
            issues.append(Issue(BLOCKER, "DUPLICATE_SHOT_ID", f"shot ID {s['shot_id']} appears twice", s["shot_id"]))
            continue
        shots[s["shot_id"]] = s
        order.append(s["shot_id"])
    # shots narrated by a pre-recorded track (segments[].audio_slice): timed against the measured recording in
    # planning/validate.py, not against a words-per-second estimate
    prerecorded = {x for sg in plan.get("segments", []) if isinstance(sg, dict) and sg.get("audio_slice")
                   for x in sg.get("shot_ids", [])}
    for idx, sid in enumerate(order):
        s = shots[sid]
        exp_prev = order[idx - 1] if idx > 0 else None
        exp_next = order[idx + 1] if idx + 1 < len(order) else None
        for key, expected in (("prev_shot_id", exp_prev), ("next_shot_id", exp_next)):
            val = s[key]
            if val is not None and val not in shots:
                issues.append(Issue(BLOCKER, "MISSING_SHOT", f"{key} points to unknown shot {val}", sid))
            elif val != expected:
                issues.append(Issue(BLOCKER, "SHOT_LINK_MISMATCH", f"{key} is {val}, expected {expected}", sid))
        _validate_shot(s, chars, assets, ledger_lines, None if sid in prerecorded else wps, issues)
    _validate_shot_continuity(order, shots, issues)

    # script coverage: every spoken line exactly once, in order, exact text and speaker
    used = []
    for sid in order:
        for al in shots[sid]["audio"]["lines"]:
            if isinstance(al, dict) and "line_id" in al:
                used.append((al["line_id"], sid))
    counts = {}
    for lid, _ in used:
        counts[lid] = counts.get(lid, 0) + 1
    # a line the OWNER chose not to produce (e.g. an unused alternative hook): the script stays locked; the plan names
    # the owner decision, never Claude's own choice (Skeleton, owner 2026-12-01)
    excluded = {x.get("line_id"): x for x in plan.get("excluded_lines", []) or []
                if isinstance(x, dict) and str(x.get("owner_decision", "")).startswith("OD-")
                and str(x.get("reason", "")).strip()}
    for l in spoken_lines(ledger):
        n = counts.get(l["line_id"], 0)
        if n == 0 and l["line_id"] in excluded:
            issues.append(Issue(INFO, "LINE_EXCLUDED_BY_OWNER", f"not produced: {excluded[l['line_id']]['reason']} "
                                f"({excluded[l['line_id']]['owner_decision']})", l["line_id"]))
        elif n == 0:
            issues.append(Issue(BLOCKER, "LINE_NOT_COVERED", "spoken line is not mapped to any shot", l["line_id"]))
        elif n > 1 and not _parts_rebuild_line(l, [al for sid in order for al in shots[sid]["audio"]["lines"]
                                                   if isinstance(al, dict) and al.get("line_id") == l["line_id"]]):
            issues.append(Issue(BLOCKER, "LINE_DUPLICATED", f"spoken line is mapped {n} times", l["line_id"]))
    for lid, sid in used:
        if lid not in ledger_lines:
            issues.append(Issue(BLOCKER, "UNKNOWN_LINE", f"shot uses line {lid}, which is not in the script", sid))
        elif ledger_lines[lid]["kind"] not in SPOKEN_KINDS:
            issues.append(Issue(BLOCKER, "STAGE_DIRECTION_SPOKEN", f"{lid} is a {ledger_lines[lid]['kind']}, not speech",
                                sid))
    seq = [ledger_lines[lid]["order"] for lid, _ in used if lid in ledger_lines]
    if seq != sorted(seq):
        issues.append(Issue(BLOCKER, "LINE_ORDER_CHANGED", "spoken lines are not in script order", "plan"))

    # segments
    _validate_segments(plan, shots, order, ledger_lines, wps, tolerance, target, provider_max, settings, issues)
    return issues


def _parts_rebuild_line(line, uses):
    """A line mapped more than once is valid only as numbered parts ('part': 1, 2, ...) whose texts, joined with single
    spaces in order, are the ledger text exactly (owner OD-046: the closing narration split at a sentence)."""
    if not uses or any(not isinstance(u.get("part"), int) for u in uses):
        return False
    if [u["part"] for u in uses] != list(range(1, len(uses) + 1)):
        return False
    return " ".join(u.get("text", "").strip() for u in uses) == " ".join(str(line.get("text", "")).split())


def _validate_shot(s, chars, assets, ledger_lines, wps, issues):
    sid = s["shot_id"]
    for label in ("purpose", "new_information"):
        if s[label].strip().lower() in ("", "none", "filler", "tbd"):
            issues.append(Issue(BLOCKER, "SHOT_WITHOUT_PURPOSE", f"shot needs a real {label}", sid))
    for i, c in enumerate(s["characters"], 1):
        if not check_fields(c, SHOT_CHARACTER_SPEC, f"{sid}.characters[{i}]", issues):
            continue
        if c["character_id"] not in chars:
            issues.append(Issue(BLOCKER, "UNKNOWN_CHARACTER", f"{c['character_id']} is not in the character bible", sid))
            continue
        identity = set(chars[c["character_id"]]["identity_asset_ids"])
        if not identity & set(c["reference_asset_ids"]):
            issues.append(Issue(BLOCKER, "IDENTITY_REFERENCE_MISSING",
                                f"{c['character_id']} appears without its approved identity reference", sid))
        for aid in c["reference_asset_ids"]:
            check_asset_reference(aid, assets, sid, issues, f"{c['character_id']} reference")
    if s["product"]["appears"]:
        if not s["product"]["asset_ids"]:
            issues.append(Issue(BLOCKER, "PRODUCT_REFERENCE_MISSING", "product appears without an approved asset", sid))
        for aid in s["product"]["asset_ids"]:
            check_asset_reference(aid, assets, sid, issues, "product")
    speech = 0.0
    for i, al in enumerate(s["audio"]["lines"], 1):
        if not check_fields(al, AUDIO_LINE_SPEC, f"{sid}.audio.lines[{i}]", issues):
            continue
        src = ledger_lines.get(al["line_id"])
        if src is None:
            continue
        is_part = isinstance(al.get("part"), int)   # a numbered part of a split line (OD-046), checked as a whole above
        if (al["text"].strip() not in src["text"]) if is_part else (al["text"] != src["text"]):
            issues.append(Issue(BLOCKER, "SCRIPT_TEXT_CHANGED",
                                f"text for {al['line_id']} differs from the locked script", sid))
        if src.get("speaker") and al["speaker"] != src["speaker"]:
            issues.append(Issue(BLOCKER, "SPEAKER_CHANGED",
                                f"{al['line_id']} is assigned to {al['speaker']}, script says {src['speaker']}", sid))
        if wps is not None:
            speech += estimate_speech_seconds(al["text"] if is_part else src["text"], wps)
    est = s["timing"]["estimated_seconds"]
    if est <= 0:
        issues.append(Issue(BLOCKER, "INVALID_DURATION", "estimated_seconds must be positive", sid))
    elif est + 1e-9 < speech:
        issues.append(Issue(MAJOR, "DIALOGUE_CRAMMED",
                            f"{est:.1f}s is shorter than the ~{speech:.1f}s needed to deliver its lines", sid))
    for ch in s["boundary"]["intentional_changes"]:
        check_fields(ch, CHANGE_SPEC, f"{sid}.boundary.intentional_changes", issues)
    if s["camera"]["movement"]["type"] == "motivated" and s["camera"]["movement"]["motivation"].lower() in ("none", ""):
        issues.append(Issue(MAJOR, "UNMOTIVATED_MOVEMENT", "camera movement needs a stated motivation", sid))


def _changed(shot, field):
    return any(isinstance(c, dict) and c.get("field") == field for c in shot["boundary"]["intentional_changes"])


def _validate_shot_continuity(order, shots, issues):
    """Chronology, wardrobe and prop permanence between consecutive planned shots (SOP 05, 08, App. A)."""
    for a_id, b_id in zip(order, order[1:]):
        a, b = shots[a_id], shots[b_id]
        if b["story_day"] < a["story_day"] and not b.get("flashback", False):
            issues.append(Issue(BLOCKER, "TIME_REVERSAL", "story day goes backwards without a flashback flag", b_id))
        new_day = b["story_day"] > a["story_day"]
        if new_day and not (b["boundary"].get("day_change_cue") or "").strip():
            issues.append(Issue(MAJOR, "DAY_CHANGE_WITHOUT_CUE", "new story day needs an establishing cue", b_id))
        a_chars = {c.get("character_id"): c for c in a["characters"] if isinstance(c, dict)}
        for c in b["characters"]:
            if not isinstance(c, dict) or c.get("character_id") not in a_chars:
                continue
            prev = a_chars[c["character_id"]]
            cid = c["character_id"]
            same_moment = not new_day and a["scene_id"] == b["scene_id"]
            if same_moment and prev.get("wardrobe_state_id") != c.get("wardrobe_state_id") \
                    and not _changed(b, f"wardrobe:{cid}"):
                issues.append(Issue(BLOCKER, "WARDROBE_CHANGED_SAME_SCENE",
                                    f"{cid} changes wardrobe within a continuous scene without a planned reason", b_id))
            if new_day and prev.get("wardrobe_state_id") == c.get("wardrobe_state_id") \
                    and not _changed(b, f"wardrobe:{cid}") \
                    and "wardrobe" not in " ".join(map(str, b["boundary"]["carry_forward"])).lower():
                issues.append(Issue(MINOR, "SAME_WARDROBE_NEW_DAY",
                                    f"{cid} wears the same outfit on a new day; confirm the story justifies it", b_id))
            if same_moment:
                for prop in prev.get("props_held", []):
                    if prop not in c.get("props_held", []) and not _changed(b, f"prop:{prop}") \
                            and not _changed(a, f"prop:{prop}"):
                        issues.append(Issue(MAJOR, "PROP_DISAPPEARS",
                                            f"{cid} held '{prop}' at the end of {a_id}; it vanishes without a planned "
                                            "action", b_id))


def _validate_segments(plan, shots, order, ledger_lines, wps, tolerance, target, provider_max, settings, issues):
    segs = []
    for i, sg in enumerate(plan["segments"], 1):
        if check_fields(sg, SEGMENT_SPEC, f"plan.segments[{i}]", issues):
            segs.append(sg)
    if not segs:
        issues.append(Issue(BLOCKER, "NO_SEGMENTS", "the plan has no segments", "plan"))
        return
    indexes = [sg["index"] for sg in segs]
    if indexes != list(range(1, len(segs) + 1)):
        issues.append(Issue(BLOCKER, "SEGMENT_ORDER", f"segment indexes must be 1..{len(segs)} in order, got {indexes}",
                            "plan.segments"))
    ids = [sg["segment_id"] for sg in segs]
    if len(set(ids)) != len(ids):
        issues.append(Issue(BLOCKER, "DUPLICATE_SEGMENT_ID", "segment IDs must be unique", "plan.segments"))
    finals = [sg for sg in segs if sg["is_final"]]
    if len(finals) != 1 or not segs[-1]["is_final"]:
        issues.append(Issue(BLOCKER, "FINAL_SEGMENT", "exactly one segment, the last, must be is_final", "plan.segments"))
    flat = [sid for sg in segs for sid in sg["shot_ids"]]
    if flat != order:
        missing = [s for s in order if s not in flat]
        extra = [s for s in flat if s not in shots]
        dupes = sorted({s for s in flat if flat.count(s) > 1})
        detail = "; ".join(x for x in (f"unassigned {missing}" if missing else "", f"unknown {extra}" if extra else "",
                                       f"repeated {dupes}" if dupes else "") if x) or "shots out of order"
        issues.append(Issue(BLOCKER, "SEGMENT_SHOT_MAPPING", f"segments must cover every shot once, in order: {detail}",
                            "plan.segments"))
    for sg in segs:
        ref = sg["segment_id"]
        seg_shots = [shots[s] for s in sg["shot_ids"] if s in shots]
        for s in seg_shots:
            if s["segment_id"] != sg["segment_id"]:
                issues.append(Issue(BLOCKER, "SHOT_SEGMENT_MISMATCH",
                                    f"{s['shot_id']} says segment {s['segment_id']}", ref))
        needed = sum(s["timing"]["estimated_seconds"] for s in seg_shots)
        planned = sg["planned_seconds"]
        if planned + 1e-9 < needed:
            issues.append(Issue(MAJOR, "SEGMENT_TOO_SHORT",
                                f"planned {planned:.1f}s but its shots need {needed:.1f}s", ref))
        if sg["is_final"] and planned > needed + tolerance:
            issues.append(Issue(BLOCKER, "FINAL_SEGMENT_PADDED",
                                f"final segment planned at {planned:.1f}s but its content needs ~{needed:.1f}s; "
                                "never pad the final segment to 30 seconds", ref))
        if not sg["is_final"] and planned < float(settings.get("min_segment_seconds") or 0):
            issues.append(Issue(MAJOR, "SEGMENT_UNDER_TARGET",
                                f"{planned:.1f}s is too short: only the last clip may be under {settings['min_segment_seconds']}s "
                                "(OD-082). Regroup the shots into clips of about 30 s; never pad", ref))
        if not sg["is_final"] and planned > target + tolerance:
            issues.append(Issue(MAJOR, "SEGMENT_OVER_TARGET", f"{planned:.1f}s exceeds the ~{target:.0f}s target", ref))
        if provider_max is None:
            issues.append(Issue(INFO, "PROVIDER_LIMIT_UNVERIFIED",
                                "maximum supported generation duration is not yet verified (Phase 8)", ref))
        elif planned > float(provider_max):
            issues.append(Issue(BLOCKER, "UNSUPPORTED_DURATION",
                                f"{planned:.1f}s exceeds the verified provider maximum {provider_max}s", ref))
        if seg_shots and seg_shots[-1]["boundary"]["completed_action"].strip().lower() in ("", "none", "incomplete"):
            issues.append(Issue(BLOCKER, "BOUNDARY_INCOMPLETE",
                                "segment must end on a completed action and spoken line", ref))


# --------------------------------------------------------------------------- mega context document
MEGA_CONTEXT_SECTIONS = (
    ("1", "project overview"), ("2", "script interpretation"), ("3", "style bible"),
    ("4", "character and voice bible"), ("5", "chronological and emotional timeline"),
    ("6", "environment and prop bible"), ("7", "product and claim rules"), ("8", "shot-by-shot breakdown"),
    ("9", "audio direction"), ("10", "retention and pacing"), ("11", "segment map and boundary plan"),
    ("12", "validation and repair instructions"),
)


def validate_mega_context(text: str) -> list:
    issues = []
    headings = [l.strip().lower() for l in text.splitlines() if l.startswith("## ")]
    for num, name in MEGA_CONTEXT_SECTIONS:
        if not any(h.startswith(f"## {num}.") and name in h for h in headings):
            issues.append(Issue(BLOCKER, "MEGA_CONTEXT_SECTION_MISSING", f"missing section '## {num}. {name}'",
                                "mega-context.md"))
    if "context version:" not in text.lower():
        issues.append(Issue(BLOCKER, "MEGA_CONTEXT_UNVERSIONED", "mega context must state 'Context version:'",
                            "mega-context.md"))
    if "{{" in text:
        issues.append(Issue(BLOCKER, "TEMPLATE_PLACEHOLDER", "unfilled template placeholders remain",
                            "mega-context.md"))
    return issues
