---
name: seamless-segment-continuity
description: "Owner wants consecutive segments indistinguishable - same voices, same set/light/props; lock them with references from approved footage before generating"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-11-27T11:22:41.100Z
---

The owner rejects any visible or audible difference between segments . On Robert SEG02 they caught, one after another: Mike's voice changing, drinks/phone disappearing, a darker window, then lamp/window/truck/table/coaster/colour drifting from SEG01, Robert sitting at the table end, and one camera angle held ~8 s.

**Why:** the video generator invents anything that is only described in text; each generation drifts.

**How to apply:**
- Before the FIRST generation of any segment in an already-seen location, attach environment reference frames cut from approved footage (one per camera angle used) and per-character voice samples cut from approved footage (single-speaker spans). Owner must run `studio asset approve` and grant permission; prepare those commands early.
- Write location text angle-aware (each angle matches its own reference frame); never add colour/material words that contradict a reference frame. Verify colours at full resolution (the "dark red" truck was navy).
- List every visible prop explicitly (whose drink, coaster, phone) and the exact seating geometry (who sits where relative to the camera); avoid "directly behind / straight across" phrasing that forces impossible geometry.
- Coverage: no single angle much over ~5-6 s in dialogue scenes; give one-word replies their own close-up.
- QC every new segment side by side against the previous approved segment (props, light, set, seats, voices by pitch), not only against the plan.
- Robert SEG08 (2026-11-27, FB-000029): the kitchen was described only in text and the previous-segment reference was a close-up last frame, so SEG08 invented its own light (dark, hard), countertop (dark granite vs light beige) and cabinets, and the plan's own text had a fridge behind Robert that approved footage never showed. Fix that needs no asset approval: segment `reference_overrides` {"previous_segment": "full", "previous_segment_purpose": "scene_match", "previous_segment_essential": true, "reason": …} attaches the whole approved previous segment as a look reference (cost 17 cr/s × (ref s + generated s), about +130 credits for 30 s). Also rewrite location text from what approved frames actually show (countertop colour, cabinets, walls, light quality) before generating.

Related: [[qc-check-joins-and-staging]], [[owner-wants-full-autonomy]]
