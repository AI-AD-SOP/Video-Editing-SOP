# Continuity framework: planned vs. actual

Source: SOP v2.0 Sections 05, 07, 09, 12 and Appendix A. Code: `tools/studio/continuity.py` and the shot-continuity
checks in `tools/studio/validation.py`. This is one of the highest production priorities.

## Core principle
Continuity is a **state-tracking** problem. There are two kinds of record:
- **Planned state:** what the plan intends. It lives in each shot's fields and boundary contract in `shot-plan.json`.
- **Observed state:** what the footage **actually** shows, with evidence. It lives in `continuity/observed/seg-NN-vK.json`.

The generator is never assumed to have followed the plan. The **accepted** observed ending of segment N-1 is the
source for segment N's beginning. It is subject to the locked script, the approved identity, and the brand rules.

## Observed record
Every observation is either `"unknown"` or `{"value": …, "evidence": [{"type", "ref", "timecode"?}]}`, where
evidence types are frame, excerpt, audio, transcript, owner_statement and metadata. **A known value without evidence
is rejected.** Unknown is allowed, and it is treated as unverified, never as matching.

| Area | Fields (all required; may be "unknown") |
|---|---|
| Binding | `project_id`, `segment_id`, `segment_index`, `version_no`, `source_sha256`, `status` (candidate/accepted), `recorded_at`, `recorded_by` |
| Story day and time | `story_day`, `story_time` |
| Location and spatial layout | `location_id`, `environment.layout` |
| Per character: identity, wardrobe, grooming, face | `character_id`, `face_hair_grooming`, `wardrobe_state_id`, `accessories` |
| Per character: emotional and physical condition | `emotional_state`, `posture` |
| Per character: body position, movement direction, gaze | `body_orientation`, `screen_position`, `gaze` |
| Per character: hands and objects | `hands`, `held_objects` |
| Props / products | `props[] {id, location, condition}`, `products[] {id, location, condition}` |
| Camera and screen direction | `camera.position`, `composition`, `screen_direction`, `movement` |
| Lighting and colour | `environment.lighting`, `environment.color` |
| Dialogue progression | `last_spoken_line_id`, `last_completed_action` |
| Voice and ambient audio | `audio.voice_reference`, `audio.ambience` |
| Ending frame | `end_frame_ref` (opening frame and reference assets are covered by the next shot's plan and the manifest) |
| Intentional / accepted changes | `accepted_deviations[] {field, planned, observed, impact, accepted_by_owner}` |

**Lifecycle**
1. After each generated version, a **candidate** record is created from extracted frames and audio (frame extraction
   arrives in Phase 7).
2. When the owner approves that exact version, the record is promoted to **accepted**.
3. `check_record_against_approval()` refuses an accepted record that does not match the currently valid approved
   version and hash.

## Before generating segment N (deterministic part, `check_transition`)
| Check | Result if violated |
|---|---|
| No accepted observed record for N-1 | BLOCKER `MISSING_CONTINUITY_RECORD` |
| Record is only a candidate, or for the wrong segment | BLOCKER |
| Last spoken line unknown | BLOCKER `LAST_LINE_UNVERIFIED` |
| First line of N is not the line after the last line actually spoken | BLOCKER `DIALOGUE_GAP_OR_REPEAT` |
| Story day goes backwards without a flashback flag | BLOCKER |
| New day without an establishing cue | MAJOR |
| Same moment, location changes without a planned reason | MAJOR |
| Same moment, observed wardrobe differs from planned, no intentional change | BLOCKER `WARDROBE_MISMATCH` |
| Observed wardrobe unknown in a continuous moment | MAJOR (verify first) |
| Character observed holding an object the next plan ignores | MAJOR `HELD_OBJECT_DROPPED` (adapt the plan to the footage) |
| Deviation not accepted by the owner | BLOCKER |

Judgment checks are always flagged `JUDGMENT_CHECKS_PENDING`, never passed silently:
- screen-direction and axis consistency,
- gaze and eye lines,
- pose and gesture continuity,
- lighting and colour match,
- ambience and voice continuity,
- whether an action would be repeated, skipped or reset.

These need multimodal or human review (Phase 7).

## Within the plan (shot to shot, `validate_plan`)
- Same scene, same day, wardrobe changes without an `intentional_changes` entry: BLOCKER.
- New day, same outfit without justification: MINOR (questioned, not blocked; the story may justify it).
- A held prop vanishing between consecutive same-scene shots without a planned action: MAJOR.
- A day change without a cue: MAJOR. Time reversal without a flashback flag: BLOCKER.

## After generating segment N (Phase 9)
- Build a local **combined transition preview**: the last seconds of accepted N-1 plus the first seconds of N.
- Review picture and sound across the join.
- A clean motivated cut is fine. Random cuts, resets, continuity jumps, speech gaps and ambience jumps are not.
- Fix N first, and never silently edit the accepted N-1.
- If accepted footage legitimately differs from the plan, update the downstream plan, never the script.

## Status
| Item | Status |
|---|---|
| Phase 3 schemas and deterministic checks above (`tools/studio/continuity/phase3.py`) | built and tested (kept for compatibility) |
| Observation schema 2, evidence methods, owner acceptance with adjustments | **built (Phase 7)**: `docs/production/CONTINUITY_ENGINE.md` |
| Use as a mandatory generation gate | **built (Phase 7)**: `studio.continuity.gate` inside `generate_segment()` |
| Ending-frame extraction (FFmpeg) | **built (Phase 7)**; frame *content* is still inspected by a person |
| Combined transition preview | **built (Phase 7)**: `studio continuity preview` (direct cut) |
| Multimodal comparison of real frames/audio | Phase 9 (interface `ObservationSource` ready) |
