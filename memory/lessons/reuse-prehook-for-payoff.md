---
name: reuse-prehook-for-payoff
description: "Owner FB-000150: when a prehook flash-forward shows a moment that happens again later, the later moment must reuse the prehook footage exactly, never a fresh different version"
metadata:
  type: feedback
---

Tree Lot clip 2, 2026-12-18. The real-time collapse had been generated fresh: Dale's knees in the tree aisle, then a wide shot facing the gate with a different background, then a different scream. The owner rejected the changed background. They chose to reuse the prehook's collapse + scream (clip 1, 4.7-7.3 s) for that beat, with every script line heard once.

**Why:** the audience has already seen the moment in the flash-forward. Any difference in place, angle or performance reads as a continuity error.

**How to apply:**
- When planning, mark the shots that repeat a prehook moment and plan to reuse the prehook footage there, instead of generating a new version.
- Splice the reused footage in with the bit-exact method: [[untouched-footage-bit-exact]]. Re-encode only the reused piece, with the TARGET clip's own x264 settings and audio format.
- Clips can differ. Clip 2 here was veryfast crf 11 with AAC 44.1 kHz, clip 1 medium crf 16 with AAC 32 kHz. Read the x264 options string and the audio sample rate first.
- Re-encode with `setsar=0` when the target has no SAR tag, so the stream headers match. Mismatched headers caused h264 "illegal memory management control operation" errors.

Related: [[seamless-segment-continuity]].
