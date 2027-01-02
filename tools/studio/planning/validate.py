"""Deterministic validation of a full creative plan (plan/shot-plan.json, schema 2) — Phase 6.

Builds on the Phase 3 preflight (script coverage, shot fields, segments, assets, claims) and adds checks for the
director-level records: scenes, character bible, wardrobe registry, chronology, environments, props, per-shot state
continuity, transitions, knowledge attribution, product honesty, visual claims and rendered-document freshness.

Issue codes starting with PRODUCTION_ block production (and are reported separately) but do not block provisional
planning or owner review of the creative plan.
"""

import json
import re
from pathlib import Path

from ..project import load_settings, run_preflight
from ..research import guards
from ..validation import BLOCKER, INFO, MAJOR, MINOR, Enum, Issue, check_fields, spoken_lines
from .state import plan_fingerprint

KNOWLEDGE_STATUS = Enum({"observed", "supplied", "approved", "creative_decision", "unknown"})
TRANSITION_KINDS = Enum({"motivated_cut", "reaction_cut", "angle_change", "cut_on_action", "establishing", "time_jump",
                         "location_change", "audio_bridge", "match_cut", "insert", "continuity_extension",
                         "montage", "flashback", "time_compression"})
GEN_UNITS = Enum({"single_request", "per_shot_justified"})
# Which Phase 3 shot-level boundary values agree with each detailed transition kind (review v2, pass C).
SHOT_LEVEL_FOR_KIND = {
    "motivated_cut": {"motivated_angle_change", "reaction"}, "reaction_cut": {"reaction", "motivated_angle_change"},
    "angle_change": {"motivated_angle_change"}, "cut_on_action": {"motivated_angle_change", "continuity_extension"},
    "establishing": {"scene_change", "motivated_angle_change"}, "time_jump": {"scene_change"},
    "location_change": {"scene_change"}, "audio_bridge": {"continuity_extension", "motivated_angle_change"},
    "match_cut": {"motivated_angle_change", "scene_change"}, "insert": {"insert"},
    "continuity_extension": {"continuity_extension"}, "montage": {"scene_change"}, "flashback": {"scene_change"},
    "time_compression": {"scene_change"}}

TOP = {"creative_direction": {"logline": str, "intended_experience": str, "tone": str, "message": str,
                              "narrative_structure": str, "emotional_arc": list, "opening_concept": str,
                              "ending_concept": str, "key_decisions": list},
       "script_interpretation": {"lines": list, "turning_points": list, "claims_flags": list, "ambiguities": list},
       "style_bible": {"reference_role": str, "items": list, "consistency_rules": list,
                       "format": {"aspect_ratio": str, "resolution": str}},
       "character_development": list, "wardrobe": list, "chronology": list, "environments": list, "props": list,
       "product": {"appears": bool, "asset_ids": list, "details": dict, "handling_rules": list, "prohibited": list},
       "audio_bible": {"dialogue_rules": list, "ambience_by_location": dict, "music": dict, "silence_rules": list,
                       "speech_rate_wps": float, "speech_rate_is_provisional": bool},
       "scenes": list, "transitions": list, "knowledge_applications": list, "risks": list, "open_questions": list,
       "provenance": {"authored_by": str, "deterministic": list}}
IDENTITY = {k: str for k in ("age", "face_shape", "facial_structure", "hair", "hairline", "eyebrows", "eyes", "nose",
                              "mouth", "facial_hair", "skin", "proportions", "height_relation", "distinguishing_features",
                              "baseline_posture")}
CHARACTER = {"name": str, "role": str, "identity": IDENTITY, "personality": str, "mannerisms": str,
             "emotional_tendencies": str, "movement": str, "identity_preservation": list, "variable_states": list}
SCENE = {"scene_id": str, "title": str, "narrative_purpose": str, "emotional_purpose": str, "story_day": int,
         "time_of_day": str, "location_id": str, "characters": list, "line_ids": list, "beginning_state": str,
         "ending_state": str, "main_actions": list, "wardrobe": dict, "camera_strategy": str, "pacing_strategy": str,
         "product_visibility": str, "audio": str, "prev_scene_id": "str?", "next_scene_id": "str?",
         "generation_challenges": list, "research": list, "lessons": list}
SHOT_EXTRA = {"order": int, "est_start_seconds": float, "emotional_purpose": str, "advertising_purpose": str,
              "performance_detail": {"eye_contact": str, "head_movement": str, "hand_gestures": str, "begin_action": str,
                                     "action_progression": str, "end_action": str, "natural_details": str,
                                     "listener_reactions": str},
              "dialogue_detail": {"continues_across_cut": bool, "pace": str, "pauses": str},
              "cinematography_rationale": str, "state_in": dict, "state_out": dict,
              "engagement": {"why_necessary": str, "interest": str, "stagnation_risk": str, "reinforcement": str},
              "generation": {"essential_refs": list, "optional_refs": list, "critical_instructions": list,
                             "flexibility": str, "prohibited_changes": list, "failure_modes": list, "qc_criteria": list},
              "research": list, "lessons": list}
SEGMENT_EXTRA = {"generation_unit": GEN_UNITS, "start_state": str, "end_state": str}
TRANSITION = {"from_shot": str, "to_shot": str, "kind": TRANSITION_KINDS, "rationale": str, "boundary": bool,
              "story_time_advances": bool, "location_changes": bool, "must_match": list, "may_change": list,
              "audio": str}


def _changes(shot):
    return {c.get("field") for c in shot["boundary"]["intentional_changes"] if isinstance(c, dict)}


def validate_bundle(plan, ledger, manifest, claims, pdir: Path = None, knowledge=None) -> list:
    issues = []
    if not isinstance(plan, dict) or plan.get("schema_version") != 2:
        return [Issue(BLOCKER, "PLAN_SCHEMA", "plan/shot-plan.json must be schema_version 2 (Phase 6 plan)", "plan")]
    if not check_fields(plan, TOP, "plan", issues):
        return issues
    assets = {a["asset_id"]: a for a in manifest.get("assets", [])}
    shots = [s for s in plan.get("shots", []) if isinstance(s, dict) and "shot_id" in s]
    by_id = {s["shot_id"]: s for s in shots}
    chars = {c.get("character_id"): c for c in plan.get("characters", []) if isinstance(c, dict)}
    envs = {e.get("location_id"): e for e in plan["environments"] if isinstance(e, dict)}
    props = {p.get("prop_id") for p in plan["props"] if isinstance(p, dict)}
    wardrobe = {w.get("wardrobe_state_id"): w for w in plan["wardrobe"] if isinstance(w, dict)}
    scenes = {}

    # -- character bible
    for cid, c in chars.items():
        check_fields(c, CHARACTER, cid, issues)
    # -- style bible honesty
    ref = plan["style_bible"].get("reference_asset_id")
    for i, item in enumerate(plan["style_bible"]["items"], 1):
        if not check_fields(item, {"aspect": str, "value": str, "status": KNOWLEDGE_STATUS}, f"style_bible.items[{i}]",
                            issues):
            continue
        if item["status"] == "observed" and (not ref or not str(item.get("evidence", "")).strip()):
            issues.append(Issue(BLOCKER, "STYLE_OBSERVATION_UNSUPPORTED",
                                f"'{item['aspect']}' is marked observed without an inspected reference and evidence",
                                "style_bible"))
    if not ref or ref not in assets:
        issues.append(Issue(BLOCKER, "PRODUCTION_STYLE_REFERENCE_MISSING",
                            "no registered animation-style reference; style decisions are provisional", "style_bible"))
    elif assets[ref].get("role") != "style_only":
        issues.append(Issue(BLOCKER, "STYLE_REFERENCE_ROLE", "style reference must be registered with role style_only",
                            ref))
    fmt = plan["style_bible"]["format"]
    res = "480p"
    if pdir and (Path(pdir) / "project.json").is_file():   # an approved exception replaces the default (Muse is 720p only)
        proj = json.loads((Path(pdir) / "project.json").read_text(encoding="utf-8"))
        res = next((e["value"] for e in proj.get("settings_exceptions", []) if e.get("setting") == "resolution"
                    and str(e.get("owner_approval_ref", "")).strip()), res)
    if fmt["aspect_ratio"] != "9:16" or fmt["resolution"] != res:
        issues.append(Issue(MAJOR, "FORMAT_NOT_DEFAULT", f"style bible format differs from 9:16 / {res} (OD-001/002)",
                            "style_bible"))

    # -- environments, props, wardrobe registry
    for loc, e in envs.items():
        check_fields(e, {"name": str, "layout": str, "light_sources": str, "camera_orientation": str, "ambience": str,
                         "furniture": list, "continuity_rules": list}, loc, issues)
    for wid, w in wardrobe.items():
        check_fields(w, {"character_id": str, "description": str, "story_days": list}, wid, issues)

    # -- scenes
    order = [s["shot_id"] for s in shots]
    for i, sc in enumerate(plan["scenes"], 1):
        if not check_fields(sc, SCENE, f"scenes[{i}]", issues):
            continue
        if sc["scene_id"] in scenes:
            issues.append(Issue(BLOCKER, "DUPLICATE_SCENE_ID", f"{sc['scene_id']} appears twice", sc["scene_id"]))
        scenes[sc["scene_id"]] = sc
        if sc["location_id"] not in envs:
            issues.append(Issue(BLOCKER, "MISSING_ENVIRONMENT", f"scene location {sc['location_id']} has no environment "
                                "bible entry", sc["scene_id"]))
        for c, w in sc["wardrobe"].items():
            if w not in wardrobe or wardrobe[w].get("character_id") != c:
                issues.append(Issue(BLOCKER, "WARDROBE_UNKNOWN", f"{c} wears unregistered wardrobe {w}", sc["scene_id"]))
    scene_ids = [sc["scene_id"] for sc in plan["scenes"] if isinstance(sc, dict) and sc.get("scene_id") in scenes]
    for i, sid in enumerate(scene_ids):
        sc = scenes[sid]
        exp_prev = scene_ids[i - 1] if i else None
        exp_next = scene_ids[i + 1] if i + 1 < len(scene_ids) else None
        if sc["prev_scene_id"] != exp_prev or sc["next_scene_id"] != exp_next:
            issues.append(Issue(MAJOR, "SCENE_LINK_MISMATCH", "prev/next scene links do not match scene order", sid))
        if i and sc["story_day"] < scenes[scene_ids[i - 1]]["story_day"]:
            issues.append(Issue(BLOCKER, "TIME_REVERSAL", "scene goes back in story time without a flashback", sid))

    # -- chronology mirrors scenes
    chron = [c for c in plan["chronology"] if isinstance(c, dict)]
    if [c.get("scene_id") for c in chron] != scene_ids:
        issues.append(Issue(BLOCKER, "CHRONOLOGY_MISMATCH", "chronology must list every scene once, in scene order",
                            "chronology"))
    for i, c in enumerate(chron):
        sc = scenes.get(c.get("scene_id"))
        if not sc:
            continue
        if c.get("story_day") != sc["story_day"] or c.get("location_id") != sc["location_id"]:
            issues.append(Issue(BLOCKER, "CHRONOLOGY_MISMATCH", "chronology day/location disagrees with the scene",
                                sc["scene_id"]))
        prev = chron[i - 1] if i else None
        if prev and c.get("story_day", 0) > prev.get("story_day", 0) and not c.get("time_jump"):
            issues.append(Issue(MAJOR, "TIME_JUMP_UNMARKED", "story day advances without time_jump=true",
                                sc["scene_id"]))
        if c.get("wardrobe") != sc["wardrobe"]:
            issues.append(Issue(BLOCKER, "CHRONOLOGY_MISMATCH", "chronology wardrobe disagrees with the scene",
                                sc["scene_id"]))

    # -- character development references
    for d in plan["character_development"]:
        if not isinstance(d, dict):
            continue
        if d.get("character_id") not in chars or d.get("scene_id") not in scenes:
            issues.append(Issue(BLOCKER, "UNKNOWN_REFERENCE", "development entry refers to unknown character or scene",
                                "character_development"))
        elif scenes[d["scene_id"]]["wardrobe"].get(d["character_id"]) != d.get("wardrobe_state_id"):
            issues.append(Issue(BLOCKER, "WARDROBE_MISMATCH", f"development wardrobe for {d['character_id']} differs "
                                "from the scene", d["scene_id"]))
        if not str(d.get("reason_for_change", "")).strip():
            issues.append(Issue(MAJOR, "UNMOTIVATED_CHANGE", "development step needs a reason", d.get("scene_id", "")))

    # -- shots (rich fields, scene membership, identity, wardrobe, props, state continuity)
    for s in shots:
        sid = s["shot_id"]
        check_fields(s, SHOT_EXTRA, sid, issues)
        sc = scenes.get(s.get("scene_id"))
        if sc is None:
            issues.append(Issue(BLOCKER, "UNKNOWN_SCENE", f"scene {s.get('scene_id')} is not defined", sid))
            continue
        if s.get("story_day") != sc["story_day"] or s.get("location_id") != sc["location_id"]:
            issues.append(Issue(BLOCKER, "SCENE_SHOT_MISMATCH", "shot day/location differs from its scene", sid))
        if s.get("location_id") not in envs:
            issues.append(Issue(BLOCKER, "MISSING_ENVIRONMENT", f"{s.get('location_id')} has no environment entry", sid))
        for c in s.get("characters", []):
            cid = c.get("character_id")
            if cid not in sc["characters"]:
                issues.append(Issue(BLOCKER, "CHARACTER_NOT_IN_SCENE", f"{cid} is not listed in {sc['scene_id']}", sid))
            if cid in chars and not set(c.get("reference_asset_ids", [])) <= set(chars[cid].get("identity_asset_ids", [])):
                issues.append(Issue(BLOCKER, "INCONSISTENT_IDENTITY", f"{cid} uses references outside its approved "
                                    "identity set", sid))
            w = c.get("wardrobe_state_id")
            if w not in wardrobe or wardrobe[w].get("character_id") != cid:
                issues.append(Issue(BLOCKER, "WARDROBE_UNKNOWN", f"{cid} wardrobe {w} is not registered for them", sid))
            elif sc["wardrobe"].get(cid) != w:
                issues.append(Issue(BLOCKER, "WARDROBE_MISMATCH", f"{cid} wears {w} but the scene specifies "
                                    f"{sc['wardrobe'].get(cid)}", sid))
            for p in c.get("props_held", []):
                if p not in props:
                    issues.append(Issue(BLOCKER, "UNKNOWN_PROP", f"'{p}' is not in the prop registry", sid))
            st = s.get("state_in", {}).get("characters", {}).get(cid)
            if st is not None and sorted(st.get("holding", [])) != sorted(c.get("props_held", [])):
                issues.append(Issue(MAJOR, "STATE_INCONSISTENT", f"{cid}: state_in holding differs from props_held", sid))
    for a_id, b_id in zip(order, order[1:]):
        a, b = by_id[a_id], by_id[b_id]
        if a.get("scene_id") != b.get("scene_id"):
            continue
        out = a.get("state_out", {}).get("characters", {})
        inn = b.get("state_in", {}).get("characters", {})
        ch = _changes(b)
        for cid in set(out) & set(inn):
            for key in ("position", "posture"):
                if out[cid].get(key) != inn[cid].get(key) and f"state:{cid}" not in ch:
                    issues.append(Issue(MAJOR, "STATE_DISCONTINUITY",
                                    f"{cid} {key} ends '{out[cid].get(key)}' in {a_id} but starts "
                                    f"'{inn[cid].get(key)}' in {b_id}", b_id))
            gone = set(out[cid].get("holding", [])) ^ set(inn[cid].get("holding", []))
            for p in gone:
                if f"prop:{p}" not in ch and f"prop:{p}" not in _changes(a):
                    issues.append(Issue(BLOCKER, "PROP_CONTINUITY", f"{cid}'s '{p}' changes hands/vanishes between "
                                        f"{a_id} and {b_id} without a planned action", b_id))

    # -- scene line coverage mirrors shots
    for sid, sc in scenes.items():
        lines = [l["line_id"] for s in shots if s.get("scene_id") == sid for l in s["audio"]["lines"]]
        if lines != sc["line_ids"]:
            issues.append(Issue(MAJOR, "SCENE_LINES_MISMATCH", f"scene lists {sc['line_ids']}, shots deliver {lines}", sid))

    # -- transitions
    seg_of = {s["shot_id"]: s.get("segment_id") for s in shots}
    trans = {}
    for i, t in enumerate(plan["transitions"], 1):
        if check_fields(t, TRANSITION, f"transitions[{i}]", issues):
            trans[(t["from_shot"], t["to_shot"])] = t
    for a_id, b_id in zip(order, order[1:]):
        t = trans.get((a_id, b_id))
        if t is None:
            issues.append(Issue(BLOCKER, "MISSING_TRANSITION", f"no transition plan for {a_id} -> {b_id}", b_id))
            continue
        boundary = seg_of[a_id] != seg_of[b_id]
        if t["boundary"] != boundary:
            issues.append(Issue(BLOCKER, "TRANSITION_INCONSISTENT", "boundary flag disagrees with the segment map", b_id))
        if boundary and (not t["must_match"] or not t["may_change"]):
            issues.append(Issue(BLOCKER, "BOUNDARY_PLAN_INCOMPLETE", "segment boundary needs must_match and may_change",
                                b_id))
        a, b = by_id[a_id], by_id[b_id]
        if (b.get("story_day") != a.get("story_day")) != t["story_time_advances"] and b.get("story_day") != a.get("story_day"):
            issues.append(Issue(MAJOR, "TRANSITION_INCONSISTENT", "story day changes but story_time_advances is false",
                                b_id))
        if (a.get("location_id") != b.get("location_id")) and not t["location_changes"]:
            issues.append(Issue(MAJOR, "TRANSITION_INCONSISTENT", "location changes but location_changes is false",
                                b_id))
        # a cut inside the same moment and place must change the picture: same shot size AND same angle reads as a jump
        # cut, not a natural cut (owner 2026-12-01)
        ca, cb = a.get("camera") or {}, b.get("camera") or {}
        same = lambda k: isinstance(ca, dict) and isinstance(cb, dict) and str(ca.get(k, "")).strip().lower() == \
            str(cb.get(k, "")).strip().lower() != ""
        if (a.get("location_id") == b.get("location_id") and a.get("story_day") == b.get("story_day")
                and not t["story_time_advances"] and same("shot_size") and same("angle")):
            # MAJOR at a segment boundary (two generations meet there); MINOR inside one generation (flag for review)
            issues.append(Issue(MAJOR if boundary else MINOR, "JUMP_CUT", f"{a_id} -> {b_id} cuts within the same moment and place without "
                                "changing shot size or angle; change at least one (e.g. wide -> close, or a 30°+ "
                                "angle change) and cut on an action or a look", b_id))
        shot_level = (a.get("boundary") or {}).get("transition_to_next")
        allowed = SHOT_LEVEL_FOR_KIND.get(t["kind"])
        if allowed and shot_level and shot_level not in allowed:
            issues.append(Issue(MAJOR, "TRANSITION_INCONSISTENT",
                                f"{a_id} boundary says '{shot_level}' but the transitions table says '{t['kind']}' "
                                f"(compatible: {sorted(allowed)})", a_id))
    # -- segments: generation unit
    segs = [g for g in plan.get("segments", []) if isinstance(g, dict)]
    for g in segs:
        check_fields(g, SEGMENT_EXTRA, g.get("segment_id", "segment"), issues)
        if g.get("generation_unit") == "per_shot_justified" and not str(g.get("per_shot_justification", "")).strip():
            issues.append(Issue(BLOCKER, "PER_SHOT_UNJUSTIFIED", "per-shot generation needs a documented justification",
                                g.get("segment_id", "")))
    if len(segs) > 2 and len(segs) == len(shots) and not all(g.get("per_shot_justification") for g in segs):
        issues.append(Issue(MAJOR, "UNNECESSARY_PER_SHOT_GENERATION",
                            "one segment per shot: planned shots should be grouped into ~30 s single-request segments",
                            "plan.segments"))

    # -- Phase 7: explicit instruction scopes and complete fallback split contracts
    from ..continuity.contracts import build_contracts, contract_completeness
    from ..continuity.scopes import validate as validate_scopes
    try:
        issues += [i for i in validate_scopes(plan)]
    except (KeyError, TypeError, AttributeError):
        pass  # structurally broken plans are already reported above
    try:
        contracts = {c["contract_id"]: c for c in build_contracts(plan, ledger)}
    except (KeyError, TypeError, AttributeError, ValueError):
        contracts = {}
    for g in segs:
        fbs = g.get("fallback_splits") or []
        if not fbs and re.search(r"\b(fallback|split after|split at)\b", str(g.get("rationale", "")), re.I):
            issues.append(Issue(MAJOR, "FALLBACK_SPLIT_UNSTRUCTURED",
                                "a fallback split is mentioned in prose only; record it in fallback_splits with a "
                                "complete continuity contract", g.get("segment_id", "")))
        for f in fbs:
            pair = (f.get("between") or [None, None]) if isinstance(f, dict) else [None, None]
            ids = g.get("shot_ids", [])
            if len(pair) != 2 or pair[0] not in ids or pair[1] not in ids or ids.index(pair[1]) != ids.index(pair[0]) + 1:
                issues.append(Issue(BLOCKER, "FALLBACK_SPLIT_INVALID", "fallback split must name two consecutive shots "
                                                                       "of this segment", g.get("segment_id", "")))
                continue
            c = contracts.get(f"{pair[0]}->{pair[1]}")
            missing = contract_completeness(c) if c else ["no transition contract"]
            if missing or not str(f.get("reason", "")).strip():
                issues.append(Issue(MAJOR, "FALLBACK_SPLIT_INCOMPLETE",
                                    f"fallback split {pair[0]}->{pair[1]} is not production-ready: "
                                    f"{'; '.join(missing) or 'no reason recorded'}", g.get("segment_id", "")))

    # -- script interpretation covers every spoken line
    interp = {l.get("line_id") for l in plan["script_interpretation"]["lines"] if isinstance(l, dict)}
    for l in spoken_lines(ledger):
        if l["line_id"] not in interp:
            issues.append(Issue(MAJOR, "INTERPRETATION_MISSING", "spoken line has no interpretation", l["line_id"]))

    # -- product honesty
    prod = plan["product"]
    for k, v in prod["details"].items():
        value = v.get("value") if isinstance(v, dict) else v
        status = v.get("status") if isinstance(v, dict) else None
        if str(value).lower() != "unknown":
            approved = any(assets.get(a, {}).get("approval_status") == "approved" for a in prod["asset_ids"])
            if status not in ("observed", "supplied", "approved") or not approved:
                issues.append(Issue(BLOCKER, "INVENTED_PRODUCT_DETAIL",
                                    f"product detail '{k}' is stated without an approved reference; mark it unknown",
                                    "product"))
    if prod["appears"]:
        for a in prod["asset_ids"]:
            if assets.get(a, {}).get("approval_status") != "approved":
                issues.append(Issue(BLOCKER, "PRODUCTION_PRODUCT_REFERENCE_MISSING",
                                    f"product asset {a} is not approved; product shots cannot be generated", "product"))
        if all(str((v.get("value") if isinstance(v, dict) else v)).lower() == "unknown" for v in prod["details"].values()):
            issues.append(Issue(INFO, "PRODUCT_DETAILS_UNKNOWN", "product appearance details are unknown until an approved "
                                "reference is inspected", "product"))

    # -- visual claims (express or implied) anywhere in shot/scene text except explicit prohibitions
    approved_claims = {c["claim_id"] for c in claims.get("claims", []) if c.get("status") == "approved_substantiated"}
    for s in shots:
        blob = json.dumps({k: v for k, v in s.items() if k != "generation"}, ensure_ascii=False) + " " + \
            json.dumps({k: v for k, v in s.get("generation", {}).items() if k != "prohibited_changes"}, ensure_ascii=False)
        hit = guards.claim_authorization(blob)
        if hit and not approved_claims:
            issues.append(Issue(BLOCKER, "UNSUPPORTED_VISUAL_CLAIM", f"shot implies a product/health claim ('{hit}')",
                                s["shot_id"]))

    # -- knowledge: retrieved, attributed, critical items addressed
    applied = {a.get("item"): a for a in plan["knowledge_applications"] if isinstance(a, dict)}
    if knowledge is None:
        issues.append(Issue(BLOCKER, "KNOWLEDGE_NOT_RETRIEVED",
                            "run `studio plan knowledge <project>` before planning (mandatory retrieval)", "plan"))
    else:
        retrieved = {i["uid"]: i for i in knowledge.get("items", [])}
        for uid, item in retrieved.items():
            if item.get("must_address"):
                a = applied.get(uid)
                if not a or a.get("decision") not in ("applied", "excluded") or not str(
                        a.get("influenced") or a.get("reason") or "").strip():
                    issues.append(Issue(BLOCKER, "CRITICAL_KNOWLEDGE_IGNORED",
                                        f"{uid} must be applied or explicitly excluded with a reason", uid))
        refs = set()
        for s in shots:
            refs |= set(s.get("research", [])) | set(s.get("lessons", []))
        for sc in scenes.values():
            refs |= set(sc.get("research", [])) | set(sc.get("lessons", []))
        for kd in plan["creative_direction"]["key_decisions"]:
            refs |= set(kd.get("research", [])) | set(kd.get("lessons", []))
        for r in sorted(refs):
            if r not in retrieved:
                issues.append(Issue(BLOCKER, "UNATTRIBUTED_KNOWLEDGE", f"{r} is cited but was not retrieved for this "
                                    "project (cite only retrieved knowledge)", r))
            elif applied.get(r, {}).get("decision") != "applied":
                issues.append(Issue(MAJOR, "APPLICATION_NOT_RECORDED", f"{r} is used but not recorded as applied", r))
        for uid, a in applied.items():
            if a.get("decision") == "excluded" and not str(a.get("reason", "")).strip():
                issues.append(Issue(MAJOR, "EXCLUSION_WITHOUT_REASON", f"{uid} excluded without a reason", uid))

    if pdir is not None:
        issues += _prerecorded_timing(plan, pdir)

    # -- rendered artifacts must match the structured plan
    if pdir is not None:
        fp = plan_fingerprint(plan)
        for rel in ("plan/mega-context.md", "plan/creative-overview.md"):
            p = pdir / rel
            if p.is_file() and f"plan_sha256: {fp}" not in p.read_text(encoding="utf-8"):
                issues.append(Issue(MAJOR, "RENDERED_CONTEXT_STALE", f"{rel} was rendered from a different plan version",
                                    rel))
        for p in sorted((pdir / "plan" / "briefs").glob("SEG*.md")) if (pdir / "plan" / "briefs").is_dir() else []:
            if f"plan_sha256: {fp}" not in p.read_text(encoding="utf-8"):
                issues.append(Issue(MAJOR, "RENDERED_CONTEXT_STALE", f"{p.name} is stale", p.name))
    return issues


NARRATION_SLACK = 0.3   # seconds a measured line may run past the shots that carry it


def _prerecorded_timing(plan, pdir) -> list:
    """Segments narrated by a pre-recorded track (segments[].audio_slice): each line's MEASURED spoken interval
    (audio_slice.line_timing, from the recording's word timestamps) must sit inside the shots that carry it, where a
    shot's absolute time is audio_slice.start + its segment_time "a-b". Replaces the words-per-second estimate."""
    issues, shots = [], {s.get("shot_id"): s for s in plan.get("shots", []) if isinstance(s, dict)}
    for sg in plan.get("segments", []):
        sl = sg.get("audio_slice") if isinstance(sg, dict) else None
        if not sl:
            continue
        sgid = sg.get("segment_id")
        f = pdir / str(sl.get("line_timing") or "")
        if not sl.get("line_timing") or not f.is_file():
            issues.append(Issue(MAJOR, "NARRATION_TIMING_MISSING",
                                "audio_slice needs line_timing: measured per-line times of the recording", sgid))
            continue
        measured = {t["line_id"]: t for t in json.loads(f.read_text(encoding="utf-8"))}
        spans = {}
        for sid in sg.get("shot_ids", []):
            s = shots.get(sid) or {}
            lids = {l.get("line_id") for l in s.get("audio", {}).get("lines", [])}
            if not lids:
                continue
            m = re.match(r"\s*([\d.]+)\s*-\s*([\d.]+)", str(s.get("segment_time", "")))
            if not m:
                issues.append(Issue(MAJOR, "NARRATION_TIMING_MISSING", "narrated shot needs segment_time \"a-b\"", sid))
                continue
            a, b = sl["start"] + float(m.group(1)), sl["start"] + float(m.group(2))
            for lid in lids:
                lo, hi = spans.get(lid, (a, b))
                spans[lid] = (min(lo, a), max(hi, b))
        for lid, (a, b) in spans.items():
            t = measured.get(lid)
            if t is None:
                issues.append(Issue(MAJOR, "NARRATION_TIMING_MISSING", f"{lid} has no measured timing", sgid))
            elif t["start"] < a - NARRATION_SLACK or t["end"] > b + NARRATION_SLACK:
                issues.append(Issue(MAJOR, "NARRATION_OUTSIDE_SHOT",
                                    f"{lid} is spoken {t['start']:.2f}-{t['end']:.2f}s but its shots cover "
                                    f"{a:.2f}-{b:.2f}s", sgid))
    return issues


def validate_project_plan(root, project) -> list:
    """Phase 3 preflight + Phase 6 bundle checks for projects/<project>."""
    pdir = Path(root) / "projects" / project
    issues = run_preflight(root, project, load_settings(root))

    def load(rel):
        p = pdir / rel
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None

    plan, ledger = load("plan/shot-plan.json"), load("script/ledger.json")
    manifest, claims = load("assets/manifest.json") or {"assets": []}, load("claims/register.json") or {"claims": []}
    if plan is not None and ledger is not None:
        issues += validate_bundle(plan, ledger, manifest, claims, pdir=pdir, knowledge=load("plan/knowledge-context.json"))
    return issues


__all__ = ["validate_bundle", "validate_project_plan", "MINOR"]
