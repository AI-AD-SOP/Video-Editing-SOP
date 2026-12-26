---
name: returning-prop-needs-a-picture
description: a prop seen in close-up in more than one clip needs a frame of it attached; words alone changed the phone between clips; free fixes for "more/less" science shots
metadata:
  type: feedback
---

A prop shown in close-up in more than one clip (phone on the bowl) needs its own place picture, cut from the first approved clip that shows it, mapped to every later close-up of it.

**Why:** in the pool ad the phone had a round home button in clip 5 and a notch in clip 6. The text only said "plain black smartphone", and the place picture showed the door, not the phone.

**How to apply:**
- After the clip that first shows the prop close, run `tools/env_ref.py` for it and swap it into the later shots. Also name its look in the prop text (notch, case).
- For "full picture of the video call" shots write: the call picture fills the whole frame, no phone border. If the phone still shows, straighten the screen area to full frame locally (free).
- Models get "fewer" wrong: blue dots grew while the line said less. Local fix: paint the dots out along the vessel's rings, draw many, then few, then one. "Walls close in": squeeze the pale opening and stretch the wall behind it, never sampling outside the picture. Recipe: `derived/vessel_fix.py` in the pool-seedance project.
- A repair whose join check fails is still registered as the next version: run `qc_fail` on that version before registering a local composite.

Related: [[props-and-build-consistency]], [[scene-rules-leak-into-shots]], [[plan-follows-filmed-sides]]
