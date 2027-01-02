---
name: scream-and-repair-tactics
description: "Seedance turns \"hands to her face\" into hands over the mouth (no scripted scream); repair-planner tactics that keep repairs shot-sized"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-18T06:58:11.673Z
---

Tree Lot SEG01 (2026-12-18): Lisa's scream L003 "DALE!!!!" came out as a gasp with both hands over her mouth, twice. The plan said "hands flying to her face". Rewording it to "mouth WIDE open for the whole word, hands BESIDE her cheeks, never covering her mouth" in EVERY field (action, pose, hands, state) gave a real scream. That take, though, dropped the previous shot's line and staged a cartoonish fall. The fix was a free `studio inspect composite`: the old take's good shots plus the new take's scream shot.

**Why:** a scripted shout or scream with hands near the face is read as covering the mouth, and the line vanishes. Wider repairs re-roll the neighbouring shots too, and can lose lines that were already good.
**How to apply:**
- Stage shouted or screamed lines with the mouth open and the hands away from it, in every plan field.
- Check each repair take shot by shot against the previous take, and composite the best shots rather than accepting a whole new take.
- Repair-planner tactics:
  - record a shot-exact AI-review finding (start/end = the shot's cut times) before `repair-plan --single-shot`, because transcript-based defect intervals are often much wider;
  - if a take's transcript stretches one word across many seconds, restore the clean earlier version (`inspect restore-version`) and plan there;
  - the planner refuses a repeat of a failed strategy, so widen to the whole beat;
  - write findings JSON with the Write tool, never PowerShell Set-Content (its UTF-8 BOM breaks `--findings`).

Related: [[fix-by-editing-the-shot]], [[check-repair-plan-size-before-paying]].
