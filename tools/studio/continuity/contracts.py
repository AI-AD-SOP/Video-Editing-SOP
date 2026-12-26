"""Formal transition contracts for every shot boundary, segment boundary and fallback generation split.

A contract states what must be true across one cut: required ending and opening states, completed and pending
actions, the dialogue boundary, camera / screen direction / eyelines, props and product, wardrobe, lighting, audio,
required references, what must stay the same, what may change (and why), failure modes and the checks that apply.

The CLASSIFICATION decides which checks apply. A same-scene continuation is judged strictly (wardrobe, props, time,
light and position carry over); a new story day may legitimately change wardrobe, light and location.
"""

from .model import plan_timeline

CLASSES = ("same_scene_continuation", "motivated_angle_change", "reaction_cut", "cut_on_action", "insert",
           "intentional_audio_bridge", "new_scene", "new_location", "new_story_day", "time_compression", "montage",
           "flashback")
SAME_MOMENT = {"same_scene_continuation", "motivated_angle_change", "reaction_cut", "cut_on_action", "insert",
               "intentional_audio_bridge"}
KIND_TO_CLASS = {"continuity_extension": "same_scene_continuation", "motivated_cut": "motivated_angle_change",
                 "angle_change": "motivated_angle_change", "match_cut": "motivated_angle_change",
                 "reaction_cut": "reaction_cut", "cut_on_action": "cut_on_action", "insert": "insert",
                 "audio_bridge": "intentional_audio_bridge", "establishing": "new_scene",
                 "location_change": "new_location", "time_jump": "time_compression", "montage": "montage",
                 "flashback": "flashback", "time_compression": "time_compression"}

# which deterministic checks apply to each class
CHECKS = {
    "identity": set(CLASSES),
    "dialogue_order": set(CLASSES) - {"flashback", "montage"},
    "time_continuous": SAME_MOMENT,
    "location_continuous": SAME_MOMENT,
    "wardrobe_continuous": SAME_MOMENT | {"new_scene", "new_location"},   # same day: a change needs a reason
    "grooming_continuous": SAME_MOMENT | {"new_scene", "new_location"},
    "props_carried": SAME_MOMENT,
    "position_continuous": SAME_MOMENT - {"insert"},
    "screen_direction": SAME_MOMENT - {"insert"},
    "lighting_continuous": SAME_MOMENT,
    "ambience_continuous": SAME_MOMENT,
    "pending_action": SAME_MOMENT | {"new_scene", "new_location", "new_story_day", "time_compression"},
    "no_time_reversal": set(CLASSES) - {"flashback"},
}
JUDGMENT_CHECKS = ("eyeline match", "movement direction", "spatial coherence of the room from the new angle",
                   "lighting direction and shadow side", "naturalness of the reaction", "audio ambience smoothness")


def classify(t, a, b):
    """Map a planned transition to a continuity class (story-time aware)."""
    kind = (t or {}).get("kind", "continuity_extension")
    cls = KIND_TO_CLASS.get(kind, "same_scene_continuation")
    day_a, day_b = a.get("story_day"), b.get("story_day")
    if b.get("flashback") or kind == "flashback":
        return "flashback"
    if day_a is not None and day_b is not None and day_b > day_a:
        return "new_story_day"
    if cls in SAME_MOMENT and a.get("location_id") != b.get("location_id"):
        # only a PLANNED location change reclassifies the cut; otherwise the contradiction must surface as a jump
        return "new_location" if (t or {}).get("location_changes") else cls
    if cls in SAME_MOMENT and a.get("scene_id") != b.get("scene_id"):
        return "new_scene"
    return cls


def _lines(shot):
    return [l["line_id"] for l in (shot.get("audio") or {}).get("lines", []) if isinstance(l, dict)]


def _chars(world):
    return {cid: {k: c.get(k) for k in ("wardrobe_state_id", "grooming", "position", "posture", "holding",
                                        "screen_position", "gaze_target", "on_screen")}
            for cid, c in world["characters"].items()}


def build_contracts(plan, ledger, *, include_fallbacks=True):
    """One contract per consecutive shot pair (boundary flag marks segment boundaries) + fallback splits."""
    shots = sorted(plan.get("shots", []), key=lambda s: s.get("order", 0))
    tl = {x["shot_id"]: x for x in plan_timeline(plan, ledger)}
    trans = {(t["from_shot"], t["to_shot"]): t for t in plan.get("transitions", [])}
    fallbacks = {(f["between"][0], f["between"][1]): {**f, "segment_id": g["segment_id"]}
                 for g in plan.get("segments", []) for f in (g.get("fallback_splits") or [])
                 if isinstance(f, dict) and len(f.get("between", [])) == 2}
    out = []
    for a, b in zip(shots, shots[1:]):
        t = trans.get((a["shot_id"], b["shot_id"]))
        cls = classify(t, a, b)
        ea, bb = tl[a["shot_id"]]["end"], tl[b["shot_id"]]["begin"]
        ba = a.get("boundary") or {}
        fb = fallbacks.get((a["shot_id"], b["shot_id"])) if include_fallbacks else None
        seg_boundary = a.get("segment_id") != b.get("segment_id")
        refs = sorted(set((b.get("generation") or {}).get("essential_refs", [])) |
                      set((b.get("product") or {}).get("asset_ids", [])))
        la, lb = _lines(a), _lines(b)
        # a line declared as numbered parts on both sides (owner OD-046) is a planned split at a sentence; the plan
        # validator already checks that the parts rebuild the ledger text exactly
        parted = {l["line_id"] for s in (a, b) for l in (s.get("audio") or {}).get("lines", []) if isinstance(l.get("part"), int)}
        split = sorted((set(la) & set(lb)) - parted)
        out.append({
            "contract_id": f"{a['shot_id']}->{b['shot_id']}",
            "from": a["shot_id"], "to": b["shot_id"],
            "from_segment": a.get("segment_id"), "to_segment": b.get("segment_id"),
            "boundary_type": "segment" if seg_boundary else ("fallback_split" if fb else "shot"),
            "fallback_split": bool(fb), "fallback": fb,
            "transition_kind": (t or {}).get("kind"), "classification": cls, "planned": t is not None,
            "story_time": ("flashback" if cls == "flashback" else "new day" if cls == "new_story_day" else
                           "later (time compressed)" if cls in ("time_compression", "montage") else
                           "same moment" if cls in SAME_MOMENT else "later the same day"),
            "location": "same" if a.get("location_id") == b.get("location_id") else
                        f"{a.get('location_id')} -> {b.get('location_id')}",
            "characters": {"continuing": sorted(set(_chars(ea)) & {c["character_id"] for c in b.get("characters", [])}),
                           "entering": sorted({c["character_id"] for c in b.get("characters", [])} -
                                              {c["character_id"] for c in a.get("characters", [])}),
                           "leaving": sorted({c["character_id"] for c in a.get("characters", [])} -
                                             {c["character_id"] for c in b.get("characters", [])})},
            "required_ending": {"text": ba.get("last_state"), "characters": _chars(ea)},
            "required_opening": {"text": (b.get("boundary") or {}).get("first_state"), "characters": _chars(bb)},
            "completed_actions": [x for x in [ba.get("completed_action")] if x],
            "pending_actions": [x for x in [ba.get("pending_action")] if x],
            "dialogue_boundary": {"last_line_before": la[-1] if la else ea["dialogue"]["last_completed"],
                                  "first_line_after": lb[0] if lb else None, "line_split_across_cut": split,
                                  "continues_across_cut": bool((b.get("dialogue_detail") or {}).get("continues_across_cut"))},
            "camera": {"from": ba.get("camera_relationship"), "to_angle": (b.get("camera") or {}).get("angle"),
                       "to_size": (b.get("camera") or {}).get("shot_size")},
            "screen_direction": {cid: {"before": ea["characters"].get(cid, {}).get("screen_position"),
                                       "after": bb["characters"].get(cid, {}).get("screen_position")}
                                 for cid in bb["characters"] if bb["characters"][cid].get("on_screen")},
            "eyelines": {"before": ba.get("gaze"), "after": {c["character_id"]: c.get("gaze_target")
                                                             for c in b.get("characters", [])}},
            "props": {pid: {"holder_before": ea["props"].get(pid, {}).get("holder"),
                            "holder_after": bb["props"].get(pid, {}).get("holder")}
                      for pid in set(ea["props"]) | set(bb["props"])
                      if ea["props"].get(pid, {}).get("holder") or bb["props"].get(pid, {}).get("holder")},
            "product_visible_after": bool((b.get("product") or {}).get("appears")),
            "wardrobe": {cid: {"before": ea["characters"].get(cid, {}).get("wardrobe_state_id"),
                               "after": bb["characters"].get(cid, {}).get("wardrobe_state_id")}
                         for cid in bb["characters"] if cid in ea["characters"]},
            "lighting": {"before": (a.get("environment") or {}).get("lighting"),
                         "after": (b.get("environment") or {}).get("lighting")},
            "audio": {"plan": (t or {}).get("audio"), "ambience_before": (a.get("audio") or {}).get("ambience"),
                      "ambience_after": (b.get("audio") or {}).get("ambience")},
            "required_references": refs,
            "must_match": list((t or {}).get("must_match", [])),
            "may_change": list((t or {}).get("may_change", [])),
            "intentional_changes": [c for c in ba.get("intentional_changes", []) if isinstance(c, dict)],
            "failure_modes": list(ba.get("failure_modes", [])),
            "required_checks": sorted(k for k, classes in CHECKS.items() if cls in classes),
            "judgment_checks": list(JUDGMENT_CHECKS) if cls in SAME_MOMENT else
                               ["establishing cue reads as a change of time/place", "identity recognisable"],
        })
    return out


def contract_completeness(c):
    """Missing elements that make a contract not production-ready. Segment boundaries and fallback splits must be
    complete; ordinary shot cuts inside one generation need a planned transition and a dialogue-safe boundary."""
    missing = []
    if not c["planned"]:
        missing.append("no planned transition")
    strict = c["boundary_type"] in ("segment", "fallback_split")
    if strict:
        if not c["required_ending"]["characters"] and not c["required_ending"]["text"]:
            missing.append("required ending state")
        if not c["required_opening"]["characters"] and not c["required_opening"]["text"]:
            missing.append("required opening state")
        if not c["must_match"]:
            missing.append("must-match (must-preserve) details")
        if not c["may_change"]:
            missing.append("details allowed to change")
        if c["dialogue_boundary"]["line_split_across_cut"]:
            missing.append("dialogue boundary splits line(s) " + ", ".join(c["dialogue_boundary"]["line_split_across_cut"])
                           + " (no verified editing method preserves the exact line)")
        if c["pending_actions"]:
            missing.append("an unfinished physical action crosses a generation boundary: " + c["pending_actions"][0])
        if (c["characters"]["continuing"] or c["product_visible_after"]) and not c["required_references"]:
            missing.append("reference requirements")
        if not c["completed_actions"]:
            missing.append("completed action at the cut")
    return missing


__all__ = ["CLASSES", "SAME_MOMENT", "CHECKS", "classify", "build_contracts", "contract_completeness"]
