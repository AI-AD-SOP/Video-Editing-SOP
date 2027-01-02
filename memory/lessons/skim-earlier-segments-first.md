---
name: skim-earlier-segments-first
description: "before planning every segment (all ads), skim one frame per shot of all approved earlier segments and keep environment notes"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-11-29T07:11:35.680Z
---

Owner OD-025 (2026-11-28, all future ads too): before planning each segment after the first, run
`.venv\Scripts\python.exe tools\env_skim.py <project> <next_segment>` (one frame per shot, cached), glance at the sheets
for the locations/people that reappear, and keep `projects/<p>/continuity/environment-notes.md` current. Every background
behind every character must match how it looked before; a camera angle change never changes the room. Keep it cheap
(skim, don't analyse each frame).

**Why:** Robert SEG13 v10 put a beige curtain wall behind Robert although every earlier kitchen shot had the dark
doorway side behind him; the owner had to point it out again. Text prompts alone drift; per-character background
reference frames from approved footage (owner-approved assets) fix it, e.g. AST_ENV_KITCHEN_NIGHT_ROBERT.

Repeated 2026-11-29 (Robert SEG22 v2): "the environment changed ... the table looked like it moved foward ... his laugh
... doesnt really match the previous segments rob ... anaylze previous segemtnsa and stuff befroe making the new one".
Cause: backgrounds were matched but not the FRAMING and the furniture in front: Robert's garage single was widened with
the workbench across the front (every approved one is tight in front of the door), and the kitchen reference was cropped
above the island, so the generator invented a big grey granite slab (the real top is light beige speckled, only its edge
at the bottom of his seated singles).

Also (SEG22 v4): before recording owner feedback with `review changes`, check WHICH version their screenshot shows —
they sent a v2 frame after v4 was presented; recording it locked the good v4 and cost a re-take. And check EVERY second
of a take (fps 4 grid), not one frame.

**How to apply:** for each new shot of a recurring person in a known place, find the matching approved shot (same
person, same place) and copy its framing (shot size, what is in front of them, the surface/material) — reference the
newest approved frame of that exact set-up, never a crop that cuts out the furniture they touch. Also give each recurring location AND each character's recurring background an approved reference frame
as soon as it is first approved, attached per shot (env_refs_only). Related: [[geography-follows-movement]],
[[seamless-segment-continuity]].
