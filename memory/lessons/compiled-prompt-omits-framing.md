---
name: compiled-prompt-omits-framing
description: "The compiled Seedance prompt never prints a shot's camera.framing, gaze or sound cues; put them in performance_detail, and read one compiled prompt before sending the plan to review"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-24T21:45:42.789Z
---

The code-compiled segment prompt prints only shot size, angle, movement type, begin → progression → end action, expression, lines and critical notes. `camera.framing` (who is where, what is behind them), gaze, `sound_cues` and supporting behaviour are left out, and the boundary emotion lands on whoever is in the picture.

**Why:** found on the pool ad (2026-12-24): the staging never reached the prompt, so it depended on GPT adding it back.

**How to apply:** build plans the way `projects/everwell-black-pool-seedance/derived/plan/build_plan.py` does: begin_action = "PICTURE: framing. EYES: ...", progression = actions + sounds, `expr` where the story emotion is not the visible person's, and a "this line is only heard, mouths stay closed" note on every shot whose line is not spoken on screen (with exceptions for laughing, sleeping, swallowing). Read one compiled prompt before plan review. Also from that review: a view from behind swaps left and right ([[geography-follows-movement]]); never put two looks of one person in a single request; a reference picture brings its props along (towel, price tag), so crop or drop it ([[shot-and-continuity-rules]]).
