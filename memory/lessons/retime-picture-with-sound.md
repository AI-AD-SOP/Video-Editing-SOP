---
name: retime-picture-with-sound
description: "Moving a line's timing (adding/closing a pause) on an on-camera speaker must move the picture frames too, or lips drift and moved pieces drag word fragments"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-19T06:43:56.958Z
---

Owner (clip 8 treelot, 2026-12-19): the mouth did not match the words, and words overlapped. Cause: an earlier sound-only edit moved Dale's pause before "Why" while his lips (wide shot) still said "Why" 0.8 s earlier, and the moved silence piece carried the "D" of "Doesn't" onto "Why".

Second miss, same clip (overlapping voice and lip sync around 7 s): closing a 1.2 s gap in sound only over a listener's close-up broke sync because the speaker leans into the frame edge on his line. "Off camera" must hold for the WHOLE shifted span, edges included; if not, cut the gap out of the picture too (trim_gap.py, clip gets shorter, never padded).

**Why:** a sound-only retime is only safe while the speaker's mouth is off camera; piece edges must sit in measured silence (20 ms RMS), not at transcript word times.

**How to apply:** when a pause must move on camera, swap the same frame ranges in picture and sound (derived/bitexact-seg08/why_lipsync.py: pick swap frames by mean-abs frame difference within normal motion, encode only from the shot's keyframe). Cut points from the energy curve; check lips with a 24 fps mouth crop. Related: [[untouched-footage-bit-exact]], [[self-repair-before-presenting]].
