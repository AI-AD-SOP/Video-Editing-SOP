---
name: edit-mode-changes-lips
description: Seedance edit mode on a talking shot changes the lip movements and its last frames can already show the next shot; use only the edited area
metadata:
  type: feedback
---

An edit on a shot where someone speaks ("hold up two fingers") got the hand right, but the mouth no longer matched the words after half a second, and the last 5 frames of the edited clip already showed the next shot.

**Why:** edit mode remakes the whole picture, and it returns a longer clip than the piece that was sent.

**How to apply:** compare mouths side by side with the original at the same frames. Keep the original head and sound, take only the edited area (hand, arm) with a soft mask, and go back to the original picture as soon as the changed part is gone. Then count the cuts again: one extra cut near the end is this fault. Two people who sit must be written as "both SEATED side by side" plus a filmed picture of them seated; words like "two-shot" let one of them stand. Brown stains and sore-looking eyes on a tired character are free colour fixes: measure clean cloth first, and take back only what is browner than it. Recipes: `derived/hand_mix.py` and `derived/robe_fix.py` in the pool ad. Related: [[edit-spills-to-second-person]], [[returning-prop-needs-a-picture]], [[fix-by-editing-the-shot]].
