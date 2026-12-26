"""Builds a small, COMPLETELY FICTIONAL project for tests (not Everwell, no product claims).

The script, characters and brand below are invented test data. They exist only to exercise the
validators. Everything is written into a temporary folder with real file hashes.
"""

import copy
import hashlib
import json
from pathlib import Path

PROJECT_ID = "fixture-demo"

SCRIPT_TEXT = """[Morning. A kitchen.]
A: I found the old recipe card in the drawer.
B: Your grandmother's handwriting is still so neat.
A: She always wrote everything down twice.
[Next morning.]
B: Let's cook it together this weekend.
"""

LINES = [
    ("L001", "scene_cue", None, None, "Morning. A kitchen."),
    ("L002", "spoken", "CHAR_A", "on_screen", "I found the old recipe card in the drawer."),
    ("L003", "spoken", "CHAR_B", "on_screen", "Your grandmother's handwriting is still so neat."),
    ("L004", "spoken", "CHAR_A", "on_screen", "She always wrote everything down twice."),
    ("L005", "scene_cue", None, None, "Next morning."),
    ("L006", "spoken", "CHAR_B", "on_screen", "Let's cook it together this weekend."),
]

MEGA_CONTEXT = """# Mega context: fixture-demo (FICTIONAL TEST DATA)
Context version: 1
## 1. Project overview
Fictional two-character kitchen scene used only for automated tests.
## 2. Script interpretation
Each line is interpreted in shot-plan.json; the verbatim script lives in script/ledger.json.
## 3. Style bible
Simple flat 2D animation (test placeholder).
## 4. Character and voice bible
CHAR_A (voice V_A), CHAR_B (voice V_B).
## 5. Chronological and emotional timeline
Day 1 morning, kitchen; Day 2 morning, kitchen.
## 6. Environment and prop bible
Kitchen table centre; window screen left; recipe card prop.
## 7. Product and claim rules
No product appears. No claims.
## 8. Shot-by-shot breakdown
See plan/shot-plan.json shots S01-S04.
## 9. Audio direction
Exact lines only, room-tone ambience.
## 10. Retention and pacing
Each shot advances the reveal of the recipe card.
## 11. Segment map and boundary plan
SEG01 = S01-S03 (day 1), SEG02 = S04 (day 2, final, short).
## 12. Validation and repair instructions
Card must stay in A's hand until set down in S03.
"""


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def character(cid, wardrobe, props=(), refs=None):
    return {"character_id": cid, "reference_asset_ids": refs or ["AST_CHARSHEET_V1"], "wardrobe_state_id": wardrobe,
            "grooming": "neat", "accessories": "none", "emotional_state": "warm", "start_pose": "seated",
            "screen_position": "left" if cid == "CHAR_A" else "right", "gaze_target": "other character",
            "body_orientation": "three-quarter", "hands": "resting on table", "props_held": list(props)}


def shot(sid, seg, prev, nxt, day, scene, chars, lines, seconds, transition="reaction", cue=None, changes=None):
    return {
        "shot_id": sid, "scene_id": scene, "segment_id": seg, "prev_shot_id": prev, "next_shot_id": nxt,
        "story_day": day, "story_time": "morning", "location_id": "LOC_KITCHEN", "flashback": False,
        "characters": chars,
        "environment": {"layout": "table centre, window screen left", "light_direction": "from screen left"},
        "camera": {"shot_size": "medium", "height": "eye level", "angle": "straight", "screen_direction": "A left, B right",
                   "focal_subject": chars[0]["character_id"], "framing": "rule of thirds", "visible": "table, card",
                   "excluded": "ceiling", "movement": {"type": "static", "start_composition": "medium two-shot",
                                                       "end_composition": "medium two-shot", "motivation": "n/a static"}},
        "performance": {"actions": ["speaks line naturally"], "timing": "line starts after 0.5s", "expressions": "warm smile",
                        "body_language": "relaxed", "object_handling": "card held in right hand",
                        "supporting_behavior": "listener nods"},
        "audio": {"lines": [{"line_id": lid, "text": text, "speaker": spk, "delivery": "warm", "presence": "on_screen"}
                            for lid, spk, text in lines],
                  "ambience": "quiet kitchen room tone", "sound_cues": "none", "music": "none (not approved)",
                  "lip_sync": "visible mouth, match line"},
        "timing": {"estimated_seconds": float(seconds)},
        "purpose": f"delivers {', '.join(l[0] for l in lines) or 'a reaction'}",
        "new_information": "advances the recipe-card story",
        "boundary": {"first_state": "characters seated", "last_state": "line complete, gaze held",
                     "completed_action": "line delivered", "props_state": "card on table or in hand as listed",
                     "gaze": "toward other character", "camera_relationship": "same side of the axis",
                     "transition_to_next": transition, "carry_forward": ["wardrobe", "props"],
                     "intentional_changes": changes or [], "failure_modes": ["card disappears"],
                     "pass_fail_evidence": ["card visible in last frame"], "day_change_cue": cue},
        "product": {"appears": False, "asset_ids": []},
        "generation_restrictions": ["no captions", "no on-screen text"],
    }


def build_records(script_hash, sheet_hash):
    ledger = {"schema_version": 1, "project_id": PROJECT_ID, "source_asset_id": "AST_SCRIPT_V1",
              "source_sha256": script_hash, "locked": True,
              "lines": [{"line_id": lid, "order": i, "kind": kind, "text": text, "speaker": spk, "presence": pres,
                         "contains_claim": False, "claim_ids": [], "is_cta": lid == "L006", "ambiguity": None}
                        for i, (lid, kind, spk, pres, text) in enumerate(LINES, 1)]}
    manifest = {"schema_version": 1, "project_id": PROJECT_ID, "assets": [
        {"asset_id": "AST_SCRIPT_V1", "type": "script", "path": "inputs/script.txt", "sha256": script_hash,
         "version": 1, "source": "fixture", "permission_to_use": "granted", "approval_status": "approved",
         "purpose": "locked script", "derived_from": None},
        {"asset_id": "AST_CHARSHEET_V1", "type": "character_sheet", "path": "inputs/character_sheet.png",
         "sha256": sheet_hash, "version": 1, "source": "fixture", "permission_to_use": "granted",
         "approval_status": "approved", "purpose": "master character identity", "derived_from": None},
    ]}
    claims = {"schema_version": 1, "project_id": PROJECT_ID, "claims": []}
    a1, b1 = "WARD_A_D1_GREEN_SWEATER", "WARD_B_D1_BLUE_SHIRT"
    a2, b2 = "WARD_A_D2_GREY_TEE", "WARD_B_D2_YELLOW_CARDIGAN"
    shots = [
        shot("S01", "SEG01", None, "S02", 1, "SC1", [character("CHAR_A", a1, ["recipe card"]), character("CHAR_B", b1)],
             [("L002", "CHAR_A", LINES[1][4])], 6),
        shot("S02", "SEG01", "S01", "S03", 1, "SC1", [character("CHAR_A", a1, ["recipe card"]), character("CHAR_B", b1)],
             [("L003", "CHAR_B", LINES[2][4])], 5),
        shot("S03", "SEG01", "S02", "S04", 1, "SC1", [character("CHAR_A", a1), character("CHAR_B", b1)],
             [("L004", "CHAR_A", LINES[3][4])], 6, transition="scene_change",
             changes=[{"field": "prop:recipe card", "to": "on table", "reason": "A sets the card down while speaking"}]),
        shot("S04", "SEG02", "S03", None, 2, "SC2", [character("CHAR_A", a2), character("CHAR_B", b2)],
             [("L006", "CHAR_B", LINES[5][4])], 5, transition="end", cue="brighter light, both in new outfits",
             changes=[{"field": "wardrobe:CHAR_A", "to": a2, "reason": "new day"},
                      {"field": "wardrobe:CHAR_B", "to": b2, "reason": "new day"}]),
    ]
    plan = {"schema_version": 1, "project_id": PROJECT_ID, "plan_version": 1,
            "characters": [{"character_id": "CHAR_A", "identity_asset_ids": ["AST_CHARSHEET_V1"], "voice_id": "V_A",
                            "speaking": True},
                           {"character_id": "CHAR_B", "identity_asset_ids": ["AST_CHARSHEET_V1"], "voice_id": "V_B",
                            "speaking": True}],
            "voices": [{"voice_id": "V_A", "character_id": "CHAR_A", "description": "fictional test voice"},
                       {"voice_id": "V_B", "character_id": "CHAR_B", "description": "fictional test voice"}],
            "shots": shots,
            "segments": [
                {"segment_id": "SEG01", "index": 1, "shot_ids": ["S01", "S02", "S03"], "is_final": False,
                 "planned_seconds": 17.0, "rationale": "day-1 scene ends on a completed line", "reference_strategy":
                     "character sheet + kitchen layout"},
                {"segment_id": "SEG02", "index": 2, "shot_ids": ["S04"], "is_final": True, "planned_seconds": 5.0,
                 "rationale": "only one closing line remains", "reference_strategy": "character sheet; new day"},
            ]}
    project = {"schema_version": 1, "project_id": PROJECT_ID, "brand": "fictional-test-brand",
               "title": "Fixture demo (fictional)", "sop_id": "test-sop", "sop_version": "0.0-test",
               "sop_sha256": "", "settings": {"platform": "test", "aspect_ratio": "9:16", "resolution": "480p",
                                              "language": "en", "target_audience": "unknown", "cta": "unknown"},
               "unknowns": ["target_audience", "cta"]}
    return {"project": project, "manifest": manifest, "ledger": ledger, "claims": claims, "plan": plan,
            "mega_context": MEGA_CONTEXT}


def observed_ending(source_hash, version_no=1, status="accepted", **changes):
    """Observed ENDING of segment 1 as it might really have come out (evidence-linked)."""
    ev = [{"type": "frame", "ref": "seg01-v1-last-frame.png", "timecode": "00:00:16.9"}]

    def o(v):
        return {"value": v, "evidence": ev}

    rec = {"schema_version": 1, "kind": "observed", "project_id": PROJECT_ID, "segment_id": "SEG01",
           "segment_index": 1, "version_no": version_no, "source_sha256": source_hash, "status": status,
           "recorded_at": "2026-11-23T12:00:00+00:00", "recorded_by": "test",
           "ending_state": {
               "story_day": o(1), "story_time": o("morning"), "location_id": o("LOC_KITCHEN"),
               "characters": [
                   {"character_id": "CHAR_A", "face_hair_grooming": o("neat"), "wardrobe_state_id":
                       o("WARD_A_D1_GREEN_SWEATER"), "accessories": "unknown", "emotional_state": o("warm"),
                    "posture": o("seated"), "body_orientation": "unknown", "screen_position": o("left"),
                    "gaze": o("toward B"), "hands": o("resting"), "held_objects": o([])},
                   {"character_id": "CHAR_B", "face_hair_grooming": o("neat"), "wardrobe_state_id":
                       o("WARD_B_D1_BLUE_SHIRT"), "accessories": "unknown", "emotional_state": o("warm"),
                    "posture": o("seated"), "body_orientation": "unknown", "screen_position": o("right"),
                    "gaze": o("toward A"), "hands": "unknown", "held_objects": o([])}],
               "props": [{"id": "recipe card", "location": o("on table"), "condition": o("intact")}],
               "products": [],
               "environment": {"layout": o("table centre"), "lighting": o("window left"), "color": "unknown"},
               "camera": {"position": o("front"), "composition": o("medium two-shot"),
                          "screen_direction": o("A left, B right"), "movement": o("static")},
               "last_completed_action": o("A finishes line and rests hands"),
               "last_spoken_line_id": o("L004"),
               "audio": {"ambience": o("room tone"), "voice_reference": "unknown"},
               "end_frame_ref": o("seg01-v1-last-frame.png")},
           "accepted_deviations": []}
    rec.update(changes)
    return rec


def write_project(studio_root: Path, records=None, script=SCRIPT_TEXT.encode(), sheet=b"FAKE PNG character sheet"):
    """Write a full synthetic project under studio_root/projects/fixture-demo and return its records."""
    pdir = Path(studio_root) / "projects" / PROJECT_ID
    (pdir / "inputs").mkdir(parents=True, exist_ok=True)
    (pdir / "inputs" / "script.txt").write_bytes(script)
    (pdir / "inputs" / "character_sheet.png").write_bytes(sheet)
    recs = records or build_records(sha(script), sha(sheet))
    sop_reg = json.loads((Path(studio_root) / "config" / "sop.json").read_text(encoding="utf-8"))["active"]
    recs["project"]["sop_sha256"] = sop_reg["sha256"]
    recs["project"]["sop_id"] = sop_reg["sop_id"]
    recs["project"]["sop_version"] = sop_reg["version"]
    save(pdir, recs)
    return recs


def save(pdir: Path, recs):
    layout = {"project": "project.json", "manifest": "assets/manifest.json", "ledger": "script/ledger.json",
              "claims": "claims/register.json", "plan": "plan/shot-plan.json"}
    for key, rel in layout.items():
        p = pdir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(recs[key], indent=2), encoding="utf-8")
    (pdir / "plan").mkdir(parents=True, exist_ok=True)
    (pdir / "plan" / "mega-context.md").write_text(recs["mega_context"], encoding="utf-8")


def clone(recs):
    return copy.deepcopy(recs)
