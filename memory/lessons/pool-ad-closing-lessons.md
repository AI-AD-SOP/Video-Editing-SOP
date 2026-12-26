---
name: pool-ad-closing-lessons
description: rings and printed pill labels come back whatever the text says; place pictures must have no people and a shape between 0.4 and 2.5; similar product views, wrong consonants and dull starts are fixed free
metadata:
  type: feedback
---

Free fixes and traps from the last clips (12 to 15) of the pool ad.

**Why:** each of these came back in several clips although the prompt was right, and all but one shot could be repaired without paying.

**How to apply:**
- Rings: a woman of fifty gets a wedding ring even with "bare hands" as a crit. Look at every frame of a moving hand, also the few blurred ones while it leaves the picture, and wipe the ring by code.
- Pill bottles: "blank sticker" comes back printed. Lay a clean sticker from the still end of the shot over the bottle, tracked back frame by frame. Cut it along the fingers with a solid hand shape (bright and clearly red pixels, gaps closed); a soft color mask leaves a torn edge and ink stubs.
- Place pictures: use one without people, because anybody in it leaks into the next clip. Width divided by height must be 0.4 to 2.5 (`tools/env_ref.py --crop` now refuses others).
- Two product views from the same side next to each other read as one shot. Under a voice-over the pictures can change places for free; tell the reviewers that it is on purpose.
- Real label: four-corner fit of the product photo on every pouch that stands still, light read from the bare paper only. On small pouches keep the filmed top edge, otherwise it looks pasted.
- A blank or frozen start of an edited shot: open on a later calm stretch played backwards.
- One wrong consonant ("skipper" for "skimmer"): put in the speaker's own "m" from the same clip.
- A finished clip may differ at most 0.25 s from the planned length, so plan trims before cutting.
- Quiet sounds that carry the ending (a splash, a laugh): raise them only between the lines, then check with earshot.
- Recipes: `derived/fix12.py` to `fix15.py` in `projects/everwell-black-pool-seedance`.

Related: [[small-props-by-code]], [[writing-in-shots]], [[returning-prop-needs-a-picture]], [[delivery-change-split-composite]]
