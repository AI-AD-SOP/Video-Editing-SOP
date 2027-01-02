---
name: edit-mode-colour-changes
description: Seedance edit mode for wardrobe colour changes - often only the main subject changes and protected clothes drift; darkening grades are clean
metadata:
  node_type: memory
  type: project
  modified: 2026-12-13T19:48:53.821Z
---

Reunion v6 (2026-12-13, owner: next year's family shirts black, everything else unchanged):
- Edit mode changed only the most salient person in a shot (SEG24: Earl black, crowd/Ruth/sideline still purple); a second edit naming every person and group fixed the rest.
- It also changed protected clothing despite explicit "stays exactly as it is" text: Jordan's black #3 mesh jersey became a plain black T-shirt (SEG24 v13) or maroon (SEG25 v9). Fix: per-shot composite (`inspect composite`) taking the shots with that person from the original take.
- Purple -> black as a LUT in the final edit (mklut.py `black`, RGB blend to a dark neutral) looked clean on close-ups; the owner's "grainy" complaint came from purple -> ORANGE (brightening amplifies 480p noise). Darkening recolours are safe; brightening ones are not.
- Check every edit with a pixel scan (scratch purscan.py idea: hue window share per 0.5 s, verified on the old version first) plus side-by-side strips; sound diff against the base should be below -45 dB.

**How to apply:** for colour-only wardrobe changes, name every person/group in the instruction, check the protected clothes first in the result, and prefer a darkening grade when the target colour is darker. Related: [[fix-by-editing-the-shot]], [[check-repair-plan-size-before-paying]].
