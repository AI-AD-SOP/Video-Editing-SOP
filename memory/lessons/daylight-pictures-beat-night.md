---
name: daylight-pictures-beat-night
description: a daylight place picture turns a night scene into day, whatever the text says; edit mode turns day into night cleanly; attach night pictures from then on
metadata:
  type: feedback
---

A place picture carries its light. In the pool ad (clip 9) the kitchen pictures were daylight, the text said "night, one warm lamp", and the whole scene came out in daylight.

**Why:** the model trusts the attached picture more than the words.

**How to apply:**
- Before a clip, check that every attached place picture has the same time of day as the scene. If only the wrong one exists, attach none that shows a window, or plan the edit below.
- Fix: Seedance edit mode over the whole scene, "Change only the time of day: it is NIGHT", name the one lamp, the black window and everything that must stay. Faces, lips, hands, text and cuts stayed exact (234 credits for 12.5 s). Lift the result a little afterwards (gamma 1.18).
- The edit can come back a few frames short: use the `replacement-vN-timed.mp4` file for a local composite, not the raw one.
- Then cut night pictures from the approved clip (one wide, one of the seat, one without people) and use only those for later night scenes.
- A picture of an object (bottle, note) belongs in the shot's `extra_refs`, never in the place pictures: the prompt calls place pictures "the exact place to recreate".
- Garlic that must turn black: a local grade with soft masks is enough (`derived/fix09.py` in the pool-seedance project).

Related: [[returning-prop-needs-a-picture]], [[edit-mode-colour-changes]], [[edit-mode-changes-lips]]
