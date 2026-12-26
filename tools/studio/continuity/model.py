"""Continuity state model: persistent entities and the PLANNED world state at every shot and segment boundary.

State layers (kept separate everywhere; never merged silently):
    intended          creative intent per scene (character development, chronology)        -> plan bibles
    planned_shot      world state at the start and end of each shot                         -> plan_timeline()
    planned_segment   world state at the start and end of each segment                      -> segment_states()
    observed          what approved footage actually shows (evidence-backed)                -> observations.py
    human_confirmed   observed values confirmed by the owner                                -> observations.py
    unknown           anything not inspected stays "unknown" (a status, never a pass)
    intentional       documented narrative changes (boundary.intentional_changes, development reasons)

The world state carries OFF-SCREEN entities forward: a character who leaves frame keeps her last wardrobe, position
and held objects until a shot changes them. Props track their holder (and hand when the plan states it) or location.
"""

import copy

from ..validation import spoken_lines

CHAR_FIELDS = ("wardrobe_state_id", "grooming", "accessories", "emotional_state", "screen_position", "gaze_target",
               "body_orientation")
IDENTITY_FIELDS = ("face_shape", "facial_structure", "hairline", "hair", "eyes", "eyebrows", "nose", "mouth",
                   "distinguishing_features", "skin", "proportions", "height_relation", "facial_hair")
VARIABLE_FIELDS = ("wardrobe_state_id", "grooming", "facial_hair_state", "posture", "expression", "emotional_state",
                   "confidence", "behavior", "position")


def entities(plan):
    """Persistent identifiers for every recurring character, environment, prop and product."""
    prod_props = {p["prop_id"] for p in plan.get("props", []) if "product" in str(p.get("description", "")).lower()
                  and "not the product" not in str(p.get("description", "")).lower()}
    return {
        "characters": {c["character_id"]: {"name": c.get("name"), "identity": c.get("identity", {}),
                                           "identity_refs": c.get("identity_asset_ids", []),
                                           "voice_id": c.get("voice_id")} for c in plan.get("characters", [])},
        "environments": {e["location_id"]: {"name": e.get("name"), "layout": e.get("layout"),
                                            "light": e.get("light_sources"), "ambience": e.get("ambience"),
                                            "refs": e.get("reference_asset_ids", [])}
                         for e in plan.get("environments", [])},
        "props": {p["prop_id"]: {"description": p.get("description"), "home": p.get("home_location"),
                                 "is_product": p["prop_id"] in prod_props} for p in plan.get("props", [])},
        "products": {a: {"packaging_version": (plan.get("product") or {}).get("packaging_version"),
                         "prop_ids": sorted(prod_props)} for a in (plan.get("product") or {}).get("asset_ids", [])},
        "voices": {v["voice_id"]: v for v in plan.get("voices", [])},
    }


def _changes(shot):
    return {c.get("field"): c for c in (shot.get("boundary") or {}).get("intentional_changes", []) if isinstance(c, dict)}


def _apply_shot_begin(world, shot, ents):
    w = copy.deepcopy(world)
    w["shot_id"], w["scene_id"], w["segment_id"] = shot["shot_id"], shot.get("scene_id"), shot.get("segment_id")
    w["time"] = {"story_day": shot.get("story_day"), "time_of_day": shot.get("story_time"),
                 "flashback": bool(shot.get("flashback"))}
    w["location_id"] = shot.get("location_id")
    for cid in w["characters"]:
        w["characters"][cid]["on_screen"] = False
    st_in = (shot.get("state_in") or {}).get("characters", {})
    for c in shot.get("characters", []):
        cid = c.get("character_id")
        cur = w["characters"].setdefault(cid, {"holding": [], "hand_of": {}})
        for f in CHAR_FIELDS:
            if f in c:
                cur[f] = c[f]
        cur["on_screen"] = True
        cur["hands_text"] = c.get("hands")
        cur["location_id"] = shot.get("location_id")
        s = st_in.get(cid, {})
        cur["position"] = s.get("position", cur.get("position"))
        cur["posture"] = s.get("posture", cur.get("posture"))
        if "holding" in s:
            cur["holding"] = list(s["holding"])
        if isinstance(s.get("hand_of"), dict):
            cur["hand_of"] = dict(s["hand_of"])
    _sync_props(w, ents)
    return w


def _apply_shot_end(world, shot, ents, line_ids):
    w = copy.deepcopy(world)
    st_out = (shot.get("state_out") or {}).get("characters", {})
    for cid, s in st_out.items():
        cur = w["characters"].setdefault(cid, {"holding": [], "hand_of": {}})
        cur["position"] = s.get("position", cur.get("position"))
        cur["posture"] = s.get("posture", cur.get("posture"))
        if "holding" in s:
            cur["holding"] = list(s["holding"])
        if isinstance(s.get("hand_of"), dict):
            cur["hand_of"] = dict(s["hand_of"])
    for f, ch in _changes(shot).items():
        if f.startswith("prop:"):
            pid = f.split(":", 1)[1]
            if pid in w["props"]:
                w["props"][pid]["declared"] = ch.get("to")
    spoken = [l["line_id"] for l in (shot.get("audio") or {}).get("lines", []) if isinstance(l, dict)]
    for lid in spoken:
        if lid not in w["dialogue"]["completed"]:
            w["dialogue"]["completed"].append(lid)
    w["dialogue"]["remaining"] = [l for l in line_ids if l not in w["dialogue"]["completed"]]
    w["dialogue"]["last_completed"] = w["dialogue"]["completed"][-1] if w["dialogue"]["completed"] else None
    for e in (shot.get("events_completed") or []):
        if e not in w["events"]:
            w["events"].append(e)
    w["pending_action"] = (shot.get("boundary") or {}).get("pending_action") or None
    w["ambience"] = (shot.get("audio") or {}).get("ambience")
    _sync_props(w, ents)
    return w


def _sync_props(w, ents):
    holders = {}
    for cid, c in w["characters"].items():
        for pid in c.get("holding", []) or []:
            holders.setdefault(pid, []).append(cid)
    for pid in set(ents["props"]) | set(holders):
        p = w["props"].setdefault(pid, {"holder": None, "location": ents["props"].get(pid, {}).get("home")})
        hs = holders.get(pid, [])
        p["holders"] = hs
        p["holder"] = hs[0] if len(hs) == 1 else (None if not hs else "MULTIPLE")
        if p["holder"] and p["holder"] != "MULTIPLE":
            hand = w["characters"][p["holder"]].get("hand_of", {}).get(pid)
            p["hand"] = hand
            p["location"] = f"held by {p['holder']}"


def plan_timeline(plan, ledger):
    """[{shot_id, begin: world, end: world}] in shot order. Pure; never touches observations."""
    ents = entities(plan)
    line_ids = [l["line_id"] for l in spoken_lines(ledger or {})]
    world = {"characters": {}, "props": {}, "dialogue": {"completed": [], "remaining": list(line_ids),
                                                         "last_completed": None},
             "events": [], "pending_action": None, "time": {}, "location_id": None, "ambience": None}
    out = []
    for shot in sorted(plan.get("shots", []), key=lambda s: s.get("order", 0)):
        begin = _apply_shot_begin(world, shot, ents)
        end = _apply_shot_end(begin, shot, ents, line_ids)
        out.append({"shot_id": shot["shot_id"], "segment_id": shot.get("segment_id"), "begin": begin, "end": end})
        world = end
    return out


def segment_states(plan, ledger):
    """{segment_index: {"segment_id", "begin": world, "end": world, "shots": [...]}} (planned segment layer)."""
    tl = {x["shot_id"]: x for x in plan_timeline(plan, ledger)}
    out = {}
    for g in plan.get("segments", []):
        ids = g.get("shot_ids", [])
        if not ids or ids[0] not in tl:
            continue
        out[g["index"]] = {"segment_id": g["segment_id"], "begin": tl[ids[0]]["begin"], "end": tl[ids[-1]]["end"],
                           "shots": ids, "planned_start_text": g.get("start_state"),
                           "planned_end_text": g.get("end_state")}
    return out


def intended_layer(plan):
    """Creative intent per scene: development states and chronology (what the story means to show)."""
    return {"development": plan.get("character_development", []), "chronology": plan.get("chronology", []),
            "intentional_changes": [{"shot": s["shot_id"], **c} for s in plan.get("shots", [])
                                    for c in (s.get("boundary") or {}).get("intentional_changes", [])
                                    if isinstance(c, dict)]}


__all__ = ["entities", "plan_timeline", "segment_states", "intended_layer", "IDENTITY_FIELDS", "VARIABLE_FIELDS"]
