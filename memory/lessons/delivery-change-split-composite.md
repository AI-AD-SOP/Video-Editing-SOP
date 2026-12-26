---
name: delivery-change-split-composite
description: "To change how one on-camera line is delivered, re-take it, then split-composite the new shot into the approved take; re-takes can drop a neighbouring shot's line"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-18T19:21:25.175Z
---

Tree Lot, 2026-12-18. The owner asked (FB-000142) for Dale's "We're getting it" to sound happy and joyful instead of flat.

- **Edit mode can't change a delivery.** It keeps the original sound, so a new delivery needs a fresh take.
- **What went wrong:** the fresh 6 s take of S008-S010 (Lisa's cut-off line, then Dale's) dropped Lisa's shot and her line completely (RP-000690, 168 credits).
- **The fix, free and local:** `projects/everwell-black-treelot/derived/split_composite.py`. It cuts picture and sound at different points:
  - the picture uses v8's frames, then the new Dale close-up, then v8's frames again;
  - the sound uses v8's track until Lisa's last word ends (in a measured gap), then the new take's own sound, in sync with its picture.
- **Trim the picture by frame count** (`trim=start_frame`), not by seconds. Time-based trims added frames, and the picture ended up 0.06 s behind the sound after the join.

**Why:** the owner only wanted the one line changed. Keeping the approved neighbouring shots avoids risking a second paid take.

**How to apply:**
- When a line's audio runs over the next shot (an interrupted line), plan for a split composite from the start.
- After any composite, check that the picture and sound streams have the same duration (ffprobe).

**Gate traps found on the way:**
- Record a review only after the reviewer's FINAL file is written. Every recorded review of the current plan version is counted, and only the owner can waive a finding, so a stale MAJOR finding needs a new plan version and a new review.
- Bind continuity reviews to the plan fingerprint from `plan status`, not to the file's sha256.
- Reopening an approved segment is owner-only.
- OD-069 now carries a `revalidation_chat_entry_id`, so `review revalidate --delegated` works for this project.

Related: [[fix-by-editing-the-shot]], [[scream-and-repair-tactics]].
