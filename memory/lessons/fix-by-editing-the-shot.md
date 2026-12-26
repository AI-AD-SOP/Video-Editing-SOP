---
name: fix-by-editing-the-shot
description: "Owner FB-000098 - fix a defect by sending the defective shot to Seedance edit mode, with GPT helping, never by regenerating big chunks"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-12T17:50:53.726Z
---

When the owner asks for a fix, cut out only the defective shot and send it to Seedance 2.5 **edit mode** as the reference video, with a short instruction saying what changes and what stays. Ask ChatGPT for advice on the instruction. Then splice back only the shot. Never regenerate big segments.

- **How:** pass `params={"edit_instruction": "..."}` to `pipeline.generate_repair` (scratch script `gen_edit.py`).
  - The pipeline cuts the shot, padded to 4 s inside the take.
  - It sends `omni_reference_task_type=edit` with `adaptive` aspect and `duration -1`.
  - It splices back with `replacement_in = a - clip_start`.
- **Cost:** about 136 credits for a 4 s clip (17 cr/s × (4 ref + 4 out)), against 112 for a fresh take. Built 2026-12-06 (`revana/request._edit_request`). Its first live use was SEG01 S013 (black garlic).
- **GPT step:** use `studio reasoning consult repair_reviewer <p> --plan RP-…`. Its validator still flags "splits spoken line" on pre-recorded narration; that flag doesn't apply here.

**Why:** the owner wants no large re-takes that waste time and credits: cut out the faulty part, give it to the video model as the reference video, and get ChatGPT's advice.

**How to apply:**
- Make every owner-requested visual fix an edit-mode single-shot repair.
- Keep review rounds to one.
- Don't add extra plan versions for minor findings.

**Limit (2026-12-07, SEG02 S018):** edit mode treats similar objects as one: "remove the bulb" erased every garlic piece twice. When the fix is removing ONE object among similar ones, run the edit once, then composite only that object's area from the edit output onto the original (track it; static shots need a fixed mask), keep audio full length (never -shortest).

Related: [[owner-speed-fewer-review-rounds]], [[owner-wants-full-autonomy]].

**Learned 2026-12-09 (Reunion SEG01 RP-000415..421), now in code (commit 3f54a3d):**
- The reference clip holds ONLY the defective shot (ping-pong to 4 s). When it was padded with neighbouring shots, Revana edited the wrong shot (the kids appeared under the hoop).
- Revana returns 89 frames for a 96-frame reference, so the motion plays about 8% fast and cuts land 3 frames early. The pipeline now stretches the output back to the reference's length before splicing.
- Edit output has no audio. The splice keeps the original sound; before this fix it left a silent gap.
- "Add X" and "replace X with Y" work. "Remove the extra ball" failed (the ball was still in the net). For a removal, regenerate the shot fresh at level 4.
- If a fresh take's action ends after the slot, use `inspect resplice … --from-seconds 0 --run-on-to T` (wordless shots only; the segment grows).

- **Style drift (owner, 2026-12-09, Reunion SEG01 v33):** the whole look of the video changed. Two edit-mode background additions (adding crowd and players behind the action) came back painterly or illustrated, with outlined socks and a flat look. I missed it in the small contact sheets.
  - **How to apply:** after every edit-mode output, compare full-size frames side by side with the source before going further.
  - Prefer not to use edit mode for big background additions. If an edit drifts in style, restore the photoreal version (free) rather than present it.

- **Edit mode can't change an action (2026-12-12, Reunion SEG03 RP-000585):** a GPT-written instruction to turn Earl's head-into-the-net layup into a clean layup returned the same motion (136 credits wasted). Edit mode copies the reference's movement and changes only looks (clothes, colours, faces, sweat, a person's identity).
  - **How to apply:** when a fix changes what people do (a different shot, a hand-off, a pick-up, someone leaving), update the plan shot and re-take it fresh at level 4/5. It worked first time for SEG03 (RP-000587, level 5, 140 credits).
  - Write every plan field the new action touches (camera height/angle, layout, timing, boundary, failure modes). The plan-reviewer found 7 stale fields still describing the old low camera.
