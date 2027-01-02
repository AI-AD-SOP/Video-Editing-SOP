---
name: owner-no-approval-for-derived-assets
description: Owner never wants to approve derived references (crops, frames, voice samples from approved footage); OD-028 makes frames/voice samples auto-valid in code
metadata:
  node_type: memory
  type: feedback
  modified: 2026-11-28T09:39:10.619Z
---

The owner decided this three times (twice on 2026-11-25, again on 2026-11-28): crops and other derived assets the video needs are made without asking.

Now enforced in code as OD-028 (`tools/studio/continuity/approvals.py` `derived_status`): an `environment_reference` or `voice_sample` with `derived_from_segment: {segment, version, footage_sha256, at_s}` in the manifest is valid with no `studio asset approve`, while that segment stays owner-approved at that exact version/hash. Set `permission_to_use: granted` with a note citing OD-028.

**Why:** the owner sees the segment approval as covering anything cut from it; asking again is busywork. See [[owner-wants-full-autonomy]], [[voice-reference-every-character]].
**How to apply:** register derived frames/voice samples yourself and just use them; never ask the owner. OD-028 does NOT cover character sheets, product images or claims; those still need the owner.
