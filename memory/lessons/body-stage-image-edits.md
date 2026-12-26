---
name: body-stage-image-edits
description: "How to make weight/age stage variants of a character with nano-banana-pro edits (what worked, what failed)"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-18T05:20:01.897Z
---

Making Jordan's six weight stages (everwell-black-reunion, 2026-12-08) took many rounds. What worked:
- Start from a lean text-only base and walk stages in small steps; heavy→lean single edits barely change a face.
- To shrink a belly, pass a SECOND input image with the target body ("stomach like the man in the second image") — plain "smaller belly" edits barely move.
- A second reference image also pulls the FACE toward it; when only the body should change, edit from the single source image and say "do not slim the face".
- Weak edits (Earl heavier, Mrs. Park prettier) needed explicit numbers/obvious wording or a fresh text-only sheet.
- Owner judges stages on face (wrinkles, jawline, cheek fullness) AND belly, each progressing gradually.

Tree Lot (2026-12-18, owner FB-000140/141, ~500 credits of tries) added:
- A "halfway between image 1 and image 2" request with two inputs lands almost exactly on image 2. Don't use it for midpoints.
- Single-image forward "healthier" steps move only a little each time; chained 8-10 lb backward steps barely move at all.
- What worked for an attractive final stage: generate a text-only "handsome, fit" version from the hero's key features (eyes, hair and beard colour), then use it as the 2nd input with a moderate-step image as the 1st. The result is mostly the text-only look.
- What worked for a middle stage: one single-image step BACK from the better neighbour ("one week earlier, clearly less healthy"). It lands near the middle.
- Outfit-only edits ("change ONLY the clothes") keep a face well. Workwear jackets tend to grow a real brand's logo patch, so add "NO logo, NO patch, NO label" and check every stage.

**Why:** owner FB-000112/113/114 rounds; each weak edit cost a full review round.
**How to apply:** inspect every edit side by side with its neighbour stages before presenting; redo weak ones before the owner sees them. Related: [[props-and-build-consistency]].
