"""Observed footage states (what approved footage ACTUALLY shows) and their comparison with the plan.

Record format (schema 2), one per inspected segment version:
    {"schema_version": 2, "kind": "observed_segment", "project_id", "segment_index", "version_no", "footage_sha256",
     "synthetic": bool, "observed_by": str,
     "evidence": [{"id": "E1", "method": <METHOD>, "ref": "derived/...png" | "owner said ...", "sha256"?, "timecode"?}],
     "opening_state": STATE, "ending_state": STATE}
    STATE = {"characters": [{"character_id", "identity_match", "wardrobe_state_id", "grooming", "position", "posture",
                             "orientation", "screen_position", "gaze", "emotional_state", "action_state", "holding"}],
             "props": [{"prop_id", "holder", "hand", "location", "visible", "condition"}],
             "products": [{"prop_id", "matches_reference", "position", "orientation", "label_visible"}],
             "environment": {"location_id", "layout"}, "camera": {"shot_size", "angle", "screen_direction",
             "movement"}, "lighting", "time": {"story_day", "time_of_day"},
             "dialogue": {"last_completed_line_id", "interrupted_line_id"}, "audio": {"ambience", "music", "voice"}}
    Every leaf is "unknown" or {"value", "status": observed|inferred|assumed_from_plan, "method", "evidence": [ids],
    "confidence": high|medium|low}.

Rules: a known value needs evidence that exists; "assumed_from_plan" is never verified; an AI interpretation alone
never verifies a must-match property; synthetic_test evidence is refused in the real studio. Records are append-only.
The owner accepts an observation (and the exact plan adjustments it implies) with `studio continuity accept`.
"""

import hashlib
import json
from pathlib import Path

from .. import db, human
from ..errors import StudioError
from .contracts import CHECKS, SAME_MOMENT, build_contracts
from .discrepancy import Discrepancy, stops_production
from .model import entities, segment_states

METHODS = ("human_confirmation", "technical_media_inspection", "frame_inspection", "sampled_frame_inspection",
           "temporal_video_analysis", "audio_analysis", "speech_transcription", "ai_interpretation", "synthetic_test")
DIRECT = {"human_confirmation", "technical_media_inspection", "frame_inspection", "sampled_frame_inspection",
          "temporal_video_analysis", "audio_analysis", "speech_transcription"}
STATUSES = ("observed", "inferred", "assumed_from_plan")
CHAR_KEYS = ("identity_match", "wardrobe_state_id", "grooming", "position", "posture", "orientation", "screen_position",
             "gaze", "emotional_state", "action_state", "holding")
PROP_KEYS = ("holder", "hand", "location", "visible", "condition")
PRODUCT_KEYS = ("matches_reference", "position", "orientation", "label_visible")


class ContinuityError(StudioError):
    pass


def canonical(o):
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha(o):
    return hashlib.sha256(canonical(o).encode()).hexdigest()


# ------------------------------------------------------------------------------------------------ structure
def _leaf(v, ref, ev_ids, ev_methods, problems, production, synthetic):
    if v == "unknown":
        return
    if not isinstance(v, dict) or "value" not in v:
        problems.append(f"{ref}: use 'unknown' or {{value, status, method, evidence}}")
        return
    if v.get("status") not in STATUSES:
        problems.append(f"{ref}: status must be one of {STATUSES}")
    if v.get("method") not in METHODS:
        problems.append(f"{ref}: method must be one of {METHODS}")
    if v.get("status") != "assumed_from_plan":
        ids = v.get("evidence")
        if not isinstance(ids, list) or not ids:
            problems.append(f"{ref}: a known value needs evidence; record 'unknown' instead of guessing")
        elif any(i not in ev_ids for i in ids):
            problems.append(f"{ref}: evidence id not in the record's evidence list")
    if v.get("method") == "synthetic_test" and (production or not synthetic):
        problems.append(f"{ref}: synthetic_test evidence is only allowed in a synthetic record outside the real studio")


def validate_record(rec, *, production=False, root=None):
    problems = []
    for k in ("schema_version", "kind", "project_id", "segment_index", "version_no", "footage_sha256", "evidence",
              "opening_state", "ending_state", "observed_by"):
        if k not in rec:
            problems.append(f"missing field '{k}'")
    if problems:
        return problems
    if rec["schema_version"] != 2 or rec["kind"] != "observed_segment":
        problems.append("schema_version must be 2 and kind 'observed_segment'")
    synthetic = bool(rec.get("synthetic"))
    if synthetic and production:
        problems.append("synthetic observations may not enter the real studio")
    ev_ids, ev_methods = set(), {}
    for e in rec["evidence"]:
        if not isinstance(e, dict) or not e.get("id") or e.get("method") not in METHODS or not str(e.get("ref", "")).strip():
            problems.append("each evidence item needs id, method in METHODS and ref")
            continue
        ev_ids.add(e["id"])
        ev_methods[e["id"]] = e["method"]
        if e.get("sha256") and root is not None:
            p = Path(root) / e["ref"]
            if not p.is_file():
                problems.append(f"evidence {e['id']}: file {e['ref']} not found")
            elif hashlib.sha256(p.read_bytes()).hexdigest() != e["sha256"]:
                problems.append(f"evidence {e['id']}: file hash does not match")
    for which in ("opening_state", "ending_state"):
        st = rec[which]
        if not isinstance(st, dict):
            problems.append(f"{which} must be an object")
            continue
        for i, c in enumerate(st.get("characters", [])):
            for k in CHAR_KEYS:
                if k not in c:
                    problems.append(f"{which}.characters[{i}].{k} missing (use 'unknown')")
                else:
                    _leaf(c[k], f"{which}.characters[{i}].{k}", ev_ids, ev_methods, problems, production, synthetic)
        for coll, keys in (("props", PROP_KEYS), ("products", PRODUCT_KEYS)):
            for i, p in enumerate(st.get(coll, [])):
                for k in keys:
                    if k not in p:
                        problems.append(f"{which}.{coll}[{i}].{k} missing (use 'unknown')")
                    else:
                        _leaf(p[k], f"{which}.{coll}[{i}].{k}", ev_ids, ev_methods, problems, production, synthetic)
        for grp, keys in (("environment", ("location_id", "layout")), ("camera", ("shot_size", "angle",
                          "screen_direction", "movement")), ("time", ("story_day", "time_of_day")),
                          ("dialogue", ("last_completed_line_id", "interrupted_line_id")),
                          ("audio", ("ambience", "music", "voice"))):
            g = st.get(grp, {})
            for k in keys:
                _leaf(g.get(k, "unknown"), f"{which}.{grp}.{k}", ev_ids, ev_methods, problems, production, synthetic)
        _leaf(st.get("lighting", "unknown"), f"{which}.lighting", ev_ids, ev_methods, problems, production, synthetic)
    return problems


def verified(v):
    """True only for a directly observed value (not inferred, not assumed, not AI-only)."""
    return isinstance(v, dict) and v.get("status") == "observed" and v.get("method") in DIRECT | {"synthetic_test"}


def val(v):
    return v.get("value") if isinstance(v, dict) else None


# ------------------------------------------------------------------------------------------------ drafting
def draft(plan, ledger, segment_index, version_no, footage_sha256, *, project_id, synthetic=False):
    """A blank observation: EVERY observed field is 'unknown'. The plan is attached separately as
    `planned_reference` (for the inspector) and is never treated as an observation."""
    segs = segment_states(plan, ledger)
    sg = segs[segment_index]
    def state(world):
        on = [cid for cid, c in world["characters"].items() if c.get("on_screen")]
        return {"characters": [{"character_id": cid, **{k: "unknown" for k in CHAR_KEYS}} for cid in on],
                "props": [{"prop_id": pid, **{k: "unknown" for k in PROP_KEYS}} for pid, p in world["props"].items()
                          if p.get("holder")],
                "products": [], "environment": {"location_id": "unknown", "layout": "unknown"},
                "camera": {k: "unknown" for k in ("shot_size", "angle", "screen_direction", "movement")},
                "lighting": "unknown", "time": {"story_day": "unknown", "time_of_day": "unknown"},
                "dialogue": {"last_completed_line_id": "unknown", "interrupted_line_id": "unknown"},
                "audio": {"ambience": "unknown", "music": "unknown", "voice": "unknown"}}
    prod = {p for p, v in entities(plan)["props"].items() if v["is_product"]}
    rec = {"schema_version": 2, "kind": "observed_segment", "project_id": project_id, "segment_index": segment_index,
           "version_no": version_no, "footage_sha256": footage_sha256, "synthetic": synthetic,
           "observed_by": "unassigned", "evidence": [], "opening_state": state(sg["begin"]),
           "ending_state": state(sg["end"])}
    for which, world in (("opening_state", sg["begin"]), ("ending_state", sg["end"])):
        rec[which]["products"] = [{"prop_id": p, **{k: "unknown" for k in PRODUCT_KEYS}} for p in prod
                                  if world["props"].get(p, {}).get("holder")]
    rec["planned_reference"] = {"NOTE": "PLANNED values for comparison only. Never copy them into observed fields.",
                                "opening": _brief_world(sg["begin"]), "ending": _brief_world(sg["end"])}
    return rec


def _brief_world(w):
    return {"time": w["time"], "location_id": w["location_id"], "last_line": w["dialogue"]["last_completed"],
            "characters": {cid: {k: c.get(k) for k in ("wardrobe_state_id", "grooming", "position", "posture",
                                                     "holding", "screen_position", "on_screen")}
                           for cid, c in w["characters"].items()},
            "props": {pid: p.get("holder") or p.get("location") for pid, p in w["props"].items()}}


class ObservationSource:
    """Interface for the Phase 9 multimodal engine (and other inspectors). `inspect` receives the footage path and a
    draft (all 'unknown') and returns the draft with ONLY the fields it actually inspected filled, each with
    evidence ids it added to rec["evidence"]. Anything it did not inspect must stay 'unknown'."""
    name = "base"
    method = None

    def inspect(self, footage_path, draft_record):  # pragma: no cover - interface
        raise NotImplementedError


class SyntheticObservationSource(ObservationSource):
    """TESTS / DEMO ONLY. Fills observed fields from given values with method synthetic_test. Refused in the real
    studio by validate_record."""
    name = "synthetic"
    method = "synthetic_test"

    def __init__(self, ending_values=None, opening_values=None):
        self.ending_values, self.opening_values = ending_values or {}, opening_values or {}

    def inspect(self, footage_path, rec):
        rec = json.loads(json.dumps(rec))
        rec["synthetic"] = True
        rec["observed_by"] = "synthetic-fixture"
        rec["evidence"].append({"id": "SYN1", "method": "synthetic_test", "ref": "synthetic fixture (no real footage)"})
        rec["evidence"].append({"id": "SYN-FRAME", "method": "synthetic_test", "ref": "synthetic-ending-frame.png",
                                "note": "stand-in for an extracted ending frame (no real image)"})
        for which, values in (("ending_state", self.ending_values), ("opening_state", self.opening_values)):
            _fill(rec[which], values)
        return rec


def _obs(v):
    return {"value": v, "status": "observed", "method": "synthetic_test", "evidence": ["SYN1"], "confidence": "high"}


def _fill(state, values):
    for path, v in values.items():
        parts = path.split(".")
        if parts[0] in ("characters", "props", "products"):
            key = "character_id" if parts[0] == "characters" else "prop_id"
            row = next((r for r in state[parts[0]] if r.get(key) == parts[1]), None)
            if row is None:
                row = {key: parts[1], **{k: "unknown" for k in (CHAR_KEYS if parts[0] == "characters" else
                                                               PROP_KEYS if parts[0] == "props" else PRODUCT_KEYS)}}
                state[parts[0]].append(row)
            row[parts[2]] = v if v == "unknown" else _obs(v)
        elif len(parts) == 2:
            state.setdefault(parts[0], {})[parts[1]] = v if v == "unknown" else _obs(v)
        else:
            state[parts[0]] = v if v == "unknown" else _obs(v)


def as_planned_values(plan, ledger, segment_index):
    """Synthetic helper: values equal to the planned ending (for fixtures that simulate a perfect generation)."""
    sg = segment_states(plan, ledger)[segment_index]
    out = {}
    for cid, c in sg["end"]["characters"].items():
        if not c.get("on_screen"):
            continue
        out.update({f"characters.{cid}.identity_match": True, f"characters.{cid}.wardrobe_state_id": c.get("wardrobe_state_id"),
                    f"characters.{cid}.grooming": c.get("grooming"), f"characters.{cid}.position": c.get("position"),
                    f"characters.{cid}.posture": c.get("posture"), f"characters.{cid}.holding": c.get("holding") or [],
                    f"characters.{cid}.screen_position": c.get("screen_position")})
    for pid, p in sg["end"]["props"].items():
        if p.get("holder"):
            out[f"props.{pid}.holder"] = p["holder"]
            out[f"props.{pid}.visible"] = True
    out.update({"time.story_day": sg["end"]["time"].get("story_day"), "time.time_of_day": sg["end"]["time"].get("time_of_day"),
                "environment.location_id": sg["end"]["location_id"],
                "dialogue.last_completed_line_id": sg["end"]["dialogue"]["last_completed"],
                "dialogue.interrupted_line_id": None, "lighting": "as planned (synthetic)"})
    return out


# ------------------------------------------------------------------------------------------------ assessment
def _next_contract(plan, ledger, segment_index):
    segs = {g["index"]: g for g in plan.get("segments", [])}
    if segment_index + 1 not in segs:
        return None
    last = segs[segment_index]["shot_ids"][-1]
    return next((c for c in build_contracts(plan, ledger) if c["from"] == last), None)


def assess(plan, ledger, rec):
    """Compare an observation with (A) its own segment's plan and (B) the next segment's planned opening.

    Returns {"self": [...], "next": [...], "adjustments": [...], "next_classification": str|None}."""
    idx = rec["segment_index"]
    segs = segment_states(plan, ledger)
    planned_end = segs[idx]["end"]
    es = rec["ending_state"]
    self_d, next_d = [], []
    nc = _next_contract(plan, ledger, idx)
    cls = nc["classification"] if nc else None
    strict = cls in SAME_MOMENT if cls else False
    next_begin = segs[idx + 1]["begin"] if nc else None

    # (A) footage vs its own plan: defects inside the approved segment
    last_planned = planned_end["dialogue"]["last_completed"]
    d = es.get("dialogue", {})
    lv, iv = d.get("last_completed_line_id", "unknown"), d.get("interrupted_line_id", "unknown")
    if not verified(lv):
        self_d.append(Discrepancy("LAST_LINE_UNVERIFIED", "requires_human_inspection", "dialogue", f"segment {idx}",
                                  "last_completed_line_id", last_planned, val(lv),
                                  "the last completed line must be verified (transcript or a person listening)"))
    elif val(lv) != last_planned:
        self_d.append(Discrepancy("DIALOGUE_BOUNDARY_MISMATCH", "blocking", "dialogue", f"segment {idx}",
                                  "last_completed_line_id", last_planned, val(lv),
                                  "the footage does not end on the planned line: lines would be missing or repeated"))
    if verified(iv) and val(iv):
        self_d.append(Discrepancy("LINE_INTERRUPTED", "blocking", "dialogue", f"segment {idx}", "interrupted_line_id",
                                  None, val(iv), "the segment ends inside a spoken line"))
    for oc in es.get("characters", []):
        cid = oc["character_id"]
        pc = planned_end["characters"].get(cid, {})
        im = oc.get("identity_match", "unknown")
        if not verified(im):
            self_d.append(Discrepancy("IDENTITY_UNVERIFIED", "requires_human_inspection", "identity", cid,
                                      "identity_match", True, val(im),
                                      "identity against the approved character sheet was not verified by a person/tool"))
        elif val(im) is False:
            self_d.append(Discrepancy("IDENTITY_DRIFT", "requires_repair", "identity", cid, "identity_match", True, False,
                                      "the character no longer matches the approved reference"))
        w = oc.get("wardrobe_state_id", "unknown")
        if verified(w) and pc.get("wardrobe_state_id") and val(w) != pc["wardrobe_state_id"]:
            self_d.append(Discrepancy("OBSERVED_WARDROBE_MISMATCH", "requires_repair", "wardrobe", cid,
                                      "wardrobe_state_id", pc["wardrobe_state_id"], val(w),
                                      "the approved footage shows a different outfit than the plan for this scene"))
        g = oc.get("grooming", "unknown")
        if verified(g) and pc.get("grooming") and val(g) != pc["grooming"]:
            self_d.append(Discrepancy("OBSERVED_GROOMING_MISMATCH", "requires_human_inspection", "grooming", cid,
                                      "grooming", pc["grooming"], val(g),
                                      "grooming differs from the plan; a person decides whether it is acceptable"))
    for op in es.get("products", []):
        mr = op.get("matches_reference", "unknown")
        if not verified(mr):
            self_d.append(Discrepancy("PRODUCT_UNVERIFIED", "requires_human_inspection", "product", op["prop_id"],
                                      "matches_reference", True, val(mr), "product accuracy must be inspected"))
        elif val(mr) is False:
            self_d.append(Discrepancy("PRODUCT_INACCURATE", "blocking", "product", op["prop_id"], "matches_reference",
                                      True, False, "the product does not match the approved packaging"))
    loc = es.get("environment", {}).get("location_id", "unknown")
    if verified(loc) and val(loc) != planned_end["location_id"]:
        self_d.append(Discrepancy("OBSERVED_LOCATION_MISMATCH", "requires_repair", "location", f"segment {idx}",
                                  "location_id", planned_end["location_id"], val(loc), "footage is in the wrong location"))

    # (B) actual ending vs NEXT planned opening (what the next segment must start from)
    adjustments = []
    if nc:
        for oc in es.get("characters", []):
            cid = oc["character_id"]
            nb = next_begin["characters"].get(cid)
            if nb is None or not nb.get("on_screen"):
                continue
            for f, check in (("wardrobe_state_id", "wardrobe_continuous"), ("grooming", "grooming_continuous"),
                             ("position", "position_continuous"), ("posture", "position_continuous"),
                             ("holding", "props_carried"), ("screen_position", "screen_direction")):
                if cls not in CHECKS[check]:
                    next_d.append(Discrepancy("NOT_APPLICABLE_FOR_TRANSITION", "not_applicable", f.split("_")[0], cid,
                                              f, nb.get(f), val(oc.get(f, "unknown")),
                                              f"{cls}: {f} is allowed to differ at this kind of transition"))
                    continue
                ov = oc.get(f, "unknown")
                planned_next = nb.get(f) if f != "holding" else (nb.get("holding") or [])
                pe = planned_end["characters"].get(cid, {})
                planned_here = pe.get(f) if f != "holding" else sorted(pe.get("holding") or [])
                if not verified(ov):
                    next_d.append(Discrepancy("MUST_MATCH_UNVERIFIED", "requires_human_inspection",
                                              "wardrobe" if f == "wardrobe_state_id" else "position", cid, f,
                                              planned_next, val(ov),
                                              f"{cls}: {f} carries into the next segment but was not verified "
                                              "(planned values are never assumed)"))
                    continue
                o = val(ov) if f != "holding" else sorted(val(ov) or [])
                p = planned_next if f != "holding" else sorted(planned_next)
                if o == p or o == planned_here:
                    # footage matches the next opening, or matches its own planned ending (any difference to the next
                    # opening is then a PLANNED change across the cut, already validated by the planned contract)
                    continue
                if f == "wardrobe_state_id":
                    next_d.append(Discrepancy("NEXT_OPENING_WARDROBE_CONFLICT", "requires_repair", "wardrobe", cid, f,
                                              p, o, "the next segment continues the moment, so the outfit must match"))
                else:
                    next_d.append(Discrepancy("NEXT_OPENING_ADJUSTMENT", "requires_plan_adjustment",
                                              "props" if f == "holding" else "position", cid, f, p, o,
                                              f"{cls}: the accepted footage ends differently; the next opening must "
                                              "start from what was actually generated"))
                    adjustments.append({"entity": cid, "field": f, "planned_next_opening": p, "adopt": o,
                                        "reason": f"accepted footage of segment {idx} ends with {f} = {o!r}"})
        for op in es.get("props", []):
            pid = op["prop_id"]
            pn = next_begin["props"].get(pid, {}).get("holder")
            if cls not in CHECKS["props_carried"]:
                continue
            hv = op.get("holder", "unknown")
            ph = planned_end["props"].get(pid, {}).get("holder")
            if verified(op.get("visible", "unknown")) and val(op["visible"]) is False:
                continue  # off screen at this cut (verified): its holder cannot break this join
            if not verified(hv):
                next_d.append(Discrepancy("MUST_MATCH_UNVERIFIED", "requires_human_inspection", "props", pid, "holder",
                                          pn, None, f"{cls}: who holds {pid} at the cut was not verified"))
            elif val(hv) != pn and val(hv) != ph:
                next_d.append(Discrepancy("NEXT_OPENING_ADJUSTMENT", "requires_plan_adjustment", "props", pid, "holder",
                                          pn, val(hv), "the next opening must account for where the object actually is"))
                adjustments.append({"entity": pid, "field": "holder", "planned_next_opening": pn, "adopt": val(hv),
                                    "reason": f"accepted footage of segment {idx} ends with {pid} held by {val(hv)!r}"})
    # de-duplicate adjustments
    seen, adj = set(), []
    for a in adjustments:
        k = (a["entity"], a["field"])
        if k not in seen:
            seen.add(k)
            adj.append(a)
    return {"self": self_d, "next": next_d, "adjustments": adj, "next_classification": cls, "strict": strict}


# ------------------------------------------------------------------------------------------------ persistence
def record_observation(studio, project, rec, *, recorded_by):
    from ..learning.store import is_production_root
    production = is_production_root(studio.root)
    pdir = Path(studio.root) / "projects" / project
    problems = validate_record(rec, production=production, root=pdir)
    if rec.get("project_id") != project:
        problems.append("project_id does not match")
    seg = studio.segments.get(project, rec.get("segment_index"))
    ver = studio.segments.version(seg, rec.get("version_no"))
    if ver is None or ver["content_hash"] != rec.get("footage_sha256"):
        problems.append("footage_sha256 does not match the registered segment version")
    if problems:
        raise ContinuityError("OBSERVATION_INVALID", "; ".join(problems[:12]))
    clean = {k: v for k, v in rec.items() if k != "planned_reference"}
    methods = sorted({e["method"] for e in clean["evidence"]})
    with db.transaction(studio.conn):
        uid = f"OBS-{studio.conn.execute('SELECT COALESCE(MAX(id),0)+1 FROM continuity_observations').fetchone()[0]:05d}"
        studio.conn.execute(
            "INSERT INTO continuity_observations(uid, project, segment_index, version_no, footage_sha256, record_json, "
            "record_sha256, methods, recorded_by, synthetic, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (uid, project, clean["segment_index"], clean["version_no"], clean["footage_sha256"], canonical(clean),
             sha(clean), ",".join(methods), recorded_by, int(bool(clean.get("synthetic"))), studio.now_iso()))
    return uid


def get_observation(studio, uid):
    row = studio.conn.execute("SELECT * FROM continuity_observations WHERE uid=?", (uid,)).fetchone()
    if row is None:
        raise ContinuityError("NO_SUCH_OBSERVATION", uid)
    return dict(row), json.loads(row["record_json"])


def acceptance_subject(project, idx, version_no, record_sha, adjustments_sha):
    return f"continuity-accept:{project}:{idx}:v{version_no}:{record_sha}:{adjustments_sha}"


def accept_observation(studio, project, uid, confirmation, *, plan, ledger, notes=None):
    """OWNER ONLY. Accept an observation of the APPROVED version, with the exact plan adjustments it implies.
    Refused when the footage shows blocking defects, needs repair, or must-match properties are unverified."""
    row, rec = get_observation(studio, uid)
    if row["project"] != project:
        raise ContinuityError("WRONG_PROJECT", "observation belongs to another project")
    ok, why = studio.segments.approval_status(project, row["segment_index"])
    seg = studio.segments.get(project, row["segment_index"])
    if not ok or seg.approved_version != row["version_no"] or seg.approved_hash != row["footage_sha256"]:
        raise ContinuityError("NOT_THE_APPROVED_FOOTAGE", f"observation must describe the validly approved version ({why})")
    a = assess(plan, ledger, rec)
    hard = [d for d in a["self"] + a["next"] if d.category in ("blocking", "requires_repair", "requires_human_inspection")]
    if hard:
        raise ContinuityError("OBSERVATION_NOT_ACCEPTABLE", "; ".join(f"{d.category}: {d.code} {d.entity}.{d.field}"
                                                                       for d in hard[:8]))
    adj_sha = sha(a["adjustments"])
    human.require(confirmation, acceptance_subject(project, row["segment_index"], row["version_no"],
                                                   row["record_sha256"], adj_sha))
    with db.transaction(studio.conn):
        studio.conn.execute(
            "INSERT INTO observation_acceptances(observation_uid, record_sha256, adjustments_sha256, adjustments_json, "
            "decision, notes, channel, operator, confirmation_nonce, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (uid, row["record_sha256"], adj_sha, canonical(a["adjustments"]), "accepted", notes, confirmation.channel,
             confirmation.operator, confirmation.nonce, studio.now_iso()))
    return a


def current_accepted(studio, project, segment_index):
    """(observation_row, record, acceptance_row) for the CURRENTLY approved footage, or (None, None, reason)."""
    seg = studio.segments.get(project, segment_index)
    ok, why = studio.segments.approval_status(project, segment_index)
    if not ok:
        return None, None, why
    rows = studio.conn.execute(
        "SELECT o.*, a.id AS acc_id, a.adjustments_json, a.adjustments_sha256, a.created_at AS accepted_at "
        "FROM continuity_observations o JOIN observation_acceptances a ON a.observation_uid = o.uid "
        "WHERE o.project=? AND o.segment_index=? AND a.decision='accepted' ORDER BY a.id DESC",
        (project, segment_index)).fetchall()
    for r in rows:
        if r["version_no"] == seg.approved_version and r["footage_sha256"] == seg.approved_hash:
            return dict(r), json.loads(r["record_json"]), None
    if rows:
        return None, None, (f"the accepted observation of segment {segment_index} describes an older footage version "
                            f"(v{rows[0]['version_no']}); inspect and accept the current approved version")
    return None, None, f"no accepted observation of approved segment {segment_index}"


def gate_view(studio, project, segment_index, plan, ledger):
    """For the gate: discrepancies that still stop production of `segment_index` (from the accepted ending of the
    previous segment), plus the accepted adjustments that the next brief must apply."""
    if segment_index == 1:
        return {"applicable": False, "stops": [], "adjustments": [], "observation": None}
    row, rec, why = current_accepted(studio, project, segment_index - 1)
    if row is None:
        ver = studio.segments.basis_version(project, segment_index - 1)
        first = None if ver is None or studio.segments.approval_status(project, segment_index - 1)[0] else \
            studio.conn.execute("SELECT * FROM continuity_observations WHERE project=? AND segment_index=? AND "
                                "version_no=? AND footage_sha256=? ORDER BY id DESC LIMIT 1",
                                (project, segment_index - 1, ver["version_no"], ver["content_hash"])).fetchone()
        if first is not None:   # OD-088: the recorded ending of a first take; its own flaws are repaired later
            a = assess(plan, ledger, json.loads(first["record_json"]))
            return {"applicable": True, "stops": stops_production(a["next"], a["adjustments"]),
                    "adjustments": a["adjustments"], "observation": first["uid"],
                    "record_sha256": first["record_sha256"], "assessment": a}
        return {"applicable": True, "missing": why, "stops": [], "adjustments": [], "observation": None}
    a = assess(plan, ledger, rec)
    accepted = json.loads(row["adjustments_json"])
    if sha(a["adjustments"]) != row["adjustments_sha256"]:
        return {"applicable": True, "missing": "the plan changed since the observation was accepted; the implied "
                                               "adjustments differ and must be accepted again", "stops": [],
                "adjustments": [], "observation": row["uid"]}
    return {"applicable": True, "stops": stops_production(a["self"] + a["next"], accepted), "adjustments": accepted,
            "observation": row["uid"], "record_sha256": row["record_sha256"], "assessment": a}


__all__ = ["METHODS", "validate_record", "draft", "assess", "record_observation", "accept_observation",
           "current_accepted", "gate_view", "ObservationSource", "SyntheticObservationSource", "as_planned_values",
           "acceptance_subject", "ContinuityError", "verified"]
