---
name: qc-check-joins-and-staging
description: "Before presenting a segment, check audio/words ACROSS repair joins and who-sits-where consistency across all shots; owner caught both on Robert SEG01"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-01T02:40:34.310Z
---

Owner rejected Robert segment 1 v3 (2026-11-25, FB-000005): the first 7 s were one static angle, Mike and Danny swapped seats between shots, Mike said "probably" twice at ~24 s (a targeted repair ended mid-word and the preserved footage repeated it), and performances should be stronger but natural.

**Why:** I verified each piece in isolation (window transcripts inside the repaired interval, frames per shot) but never across joins or across shots for staging logic, so obvious viewer-level errors reached the owner.
**How to apply:**
- After any targeted repair, transcribe a window spanning BOTH joins (±2 s) and check for duplicated/missing words.
- Compare every shot's seating/screen positions against the location layout (who is by the window, who on the aisle) before presenting.
- Watch for long static single angles (>4 s) in dialogue scenes; plan coverage cuts.
- Write performance direction per line (expression, body language, delivery) in the plan, natural not exaggerated.
- Plan each scene's geography ONCE (where the door is, where each person stands/sits, which side the camera is on) and check every shot against it, not just screen sides: Robert SEG05 (FB-000021) had an over-the-shoulder shot putting Robert in FRONT of Jennifer while the door he entered by was BEHIND her. An OTS from behind a character must agree with where that character actually is.
- At EVERY cut (especially a re-taken shot's join), pull dense 24 fps frames for the 1 s after the cut and ask: does anyone repeat an action the previous shot already finished? Robert SEG25 v13 (2026-11-30): the re-taken S106B showed Jen walking down the stairs again after S106 ended with her on the last step. I saw it in my sheets and wrote "minor overlap" instead of fixing it; the owner rejected it. A repeated action is never minor: fix it before presenting.
- Before a shot re-take, read that shot's plan state_in / boundary.first_state / timing: after a scene is split, these can still describe the earlier action (S106B said "Jennifer descending"), and the model obeys them.
- Watch the whole thing as a viewer before presenting: "does this make sense?" See [[owner-wants-full-autonomy]].
