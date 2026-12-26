---
name: check-repair-plan-size-before-paying
description: Read the repair plan's level and credit estimate before the paid step; a narration re-take can silently become a whole-scene re-take
metadata:
  type: feedback
---

Before paying for any repair, read the plan's `level` and `estimate_credits` and compare them with the cost notice given to the owner.

**Why:** On 2026-12-11 (Reunion Scene 27) I announced a one-shot re-take at ~112 credits; the planner made it level 6 (whole scene, 728 credits) because voice-over narration runs across cuts, and my helper script paid without checking. My own conclusion, not an owner instruction.

**How to apply:** If the plan is larger than announced, stop and choose a cheaper route first (for narration faults: a second take is only worth it when a free composite of two takes can fix it; picture-only edits stay at level 4). See [[fix-by-editing-the-shot]].

2026-12-13 (Reunion SEG24, black shirts): a whole-scene `--picture-only` plan came out level 6, and level 6 runs as a FULL regeneration that ignores `edit_instruction` (728 credits, unusable take). I saw "level 6" and did not stop. Fixed in code (repair.py: picture-only edits up to 30 s stay level 4/5), but still: **level 6 = a new take, never an edit**; for edit mode, the cost notice must say "partial_repair ... reference video".
