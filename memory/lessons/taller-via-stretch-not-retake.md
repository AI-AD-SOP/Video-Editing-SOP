---
name: taller-via-stretch-not-retake
description: "A repair re-take can't change a shot's framing (it is anchored to the original's start frame). To make a character look a little taller, stretch that shot's picture ~8% vertically instead (free)"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-18T21:01:13.942Z
---

Tree Lot clip 01, S010, 2026-12-18. The owner wanted the character a little taller (FB-000146).

**What failed:** a single-shot repair re-take (RP-000693, 112 credits) with a low-camera, full-shot plan. It came back with the SAME framing, because the repair gives the model the original shot's start-state frame, and the model copies it.

**What worked:** a free local edit.
- Scale the shot's picture vertically by 1.08 and crop back to 480x854: `scale=480:922,crop=480:854:0:24,setsar=1`. A crop offset of about 35% of the overflow keeps the feet in frame.
- Without `setsar=1` the shot gets a non-square pixel tag, which undoes the stretch and changes the encoder header.
- At 6-8% the shot looks natural. 10% starts to look stretched.
- Re-save only that shot (keyframe split + concat with `-auto_convert 0`). The rest stays bit-exact: [[untouched-footage-bit-exact]].

**Why:** the owner wants small proportion fixes without paying for re-takes that can't deliver them.

**How to apply:** for "taller/slimmer in this shot", use the stretch first. A real camera-angle change needs a fresh generation without the start-state anchor, or edit mode.

Related: [[props-and-build-consistency]].

**Update (FB-000148):** the 8% stretch alone was not enough. The owner still saw Dale as short, because Lisa's foreground hair and shoulder reached his head height, and a stretch makes everyone taller. What worked was re-framing that shot closer on him: `crop=400:680:0:40,scale=480:854,setsar=1` (1.2x zoom, about 5% vertical stretch). It pushes the foreground person down to a coat sliver and lets him fill the frame. Look first for whatever stands next to the character and sets the height comparison.
