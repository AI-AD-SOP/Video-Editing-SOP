---
name: reopened-clip-fixes
description: Changing a prop in clips that were already approved - work order, pictures that lose validity, short edit takes, and shots that need more time
metadata:
  type: feedback
---

**A prop must look like what it is at first sight.** A big white tub with a word on it did not read as a pill bottle; the see-through orange bottle with a white cap and visible tablets did. It must also have its everyday size: the jar-sized orange bottle was rejected too, a pill bottle fits in one hand even when the script says "huge" or "biggest" (make it the tallest on its shelf). Pill-taking needs the drink: softgels at the lips and a closed mouth look like chewing.
**Why:** four finished clips had to be reopened for these two points.
**How to apply:**
- Fix prop looks on the first clip that shows them, and make one picture of the approved prop for all later clips.
- Work through reopened clips in order: fix and approve the earliest, re-confirm the unchanged ones, then the next. Every picture cut from a reopened clip loses its validity; cut it again from the new version (`derived/recut_refs.py` in the pool ad), then `plan ready` and a new brief.
- Edit takes come back about 1% short, single shots of 4 s about 7% short (89 of 96 frames). Never let the timed replacement slow an action down: play it at natural speed and take the missing frames from a nearly still neighbour shot under narration. Where lips are seen, stretch per shot and hold frames where nothing moves.
- Encode new parts without colour tags when the clip has none.
- A word on a prop smaller than about 30 pixels garbles; show one readable copy, not three cut-off ones.
- Shrinking a held prop: tell the edit what the hands do now (one hand around it, the other arm down) and what is seen where the big one was. For a small prop with a word on it, first zoom the old shot in for free and give that to the edit.
- A copied piece of a clip may only end right before a keyframe; cutting inside a group of pictures scrambles frames.
- A splash or other effect taken out of the picture must also leave the sound: fill the gap from a pause without any click in it, take the leftover hiss off the next sound, and look at the spectrum (`showspectrumpic`); the level alone hid both faults.

See also [[objects-read-instantly]], [[returning-prop-needs-a-picture]], [[untouched-footage-bit-exact]], [[ending-and-crash-recovery]].
