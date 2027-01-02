---
name: observation-needs-ending-frame
description: Always draft segment observations with --extract-frame; an accepted observation without a .png ending frame blocks the next same-moment segment
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-18T07:18:03.046Z
---

Tree Lot (2026-12-18): SEG01's accepted observation cited its frames only in words. The next segment's brief then blocked: "continues the same moment but no accepted ending frame is available". An accepted observation is immutable, and re-accepting it is owner-only, so the only fix was to re-plan the boundary as a time-compression cut.

**Why:** the brief takes the ending frame from the accepted observation's evidence, and only an evidence item with a .png/.jpg `ref` and method frame_inspection or technical_media_inspection counts.
**How to apply:**
- Always run `studio continuity draft-observation <p> <n> --extract-frame`, and keep its F-LAST evidence (the last-frame.png).
- Bind the ending fields to it, and copy the plan's own wording for grooming and must_match props, or the observation is "not acceptable".
- When a plan builder regenerates shot-plan.json, preserve `generation.env_refs_only` and `environments[].reference_asset_ids`, which tools/env_ref.py writes. Set `voices[].sample_asset_ids` once a character has spoken.

Related: [[skim-earlier-segments-first]], [[voice-reference-every-character]].
