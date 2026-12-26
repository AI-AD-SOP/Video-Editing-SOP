---
name: voice-reference-every-character
description: every speaking character in every ad needs an owner-approved voice sample before their second speaking segment
metadata:
  node_type: memory
  type: feedback
  modified: 2026-11-28T03:38:52.887Z
---

Every character who speaks gets a voice reference (voice_sample asset cut from their first approved speaking footage),
attached to every later segment they speak in. Owner decision OD-023 (2026-11-27), for all future ads too.

**Why:** Jennifer (Robert) had no sample because she isn't in SEG01; her pitch drifted from ~200 Hz (SEG05-10) to ~145-162 Hz
(SEG11-12) and the owner heard it. Robert/Mike stayed stable with samples.

**How to apply:** as soon as a character's first speaking segment is approved, cut a single-speaker sample (check
word timestamps so no other voice leaks in), register it pending, and give the owner the `studio asset approve` command
plus ask for permission-to-use. Code blocks a returning speaker without one (continuity/references.py). Related:
[[seamless-segment-continuity]].
