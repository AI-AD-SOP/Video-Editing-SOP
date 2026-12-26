---
name: seedance-staging-lessons
description: "What Seedance 2.5 reliably does wrong in dialogue scenes, and the plan structures that worked (Robert SEG05, 16 versions)"
metadata:
  node_type: memory
  type: project
  modified: 2026-11-29T06:57:52.181Z
---

Learned on Robert SEG05 (kitchen argument). The owner approved v16 on 2026-11-26 after the fixes below.

**Generator tendencies:**
- A two-shot or wide with both people facing each other across a table or island is almost always filmed from
  behind the seated person (an over-the-shoulder shot), hiding their face. This happened in 5 takes, whatever the
  "never behind her" wording said.
- Delivery notes in brackets before a line can be spoken aloud ("(instantly, too fast)" became "Too fast."). Use
  single non-phrasal words like (hurried) or (disbelief).
- A wider shot ending in profile, cut to a close-up opening three-quarter, reads as a head turn. The owner noticed.
- Prompts near the 20,480-char essential-context limit block generation. Keep scene rules short.
- Props listed only as "visible props" get dropped; put them in the shot's critical instructions, and say "wine
  glass", never just "white wine" (SEG08 v2).
- A partial repair of a WIDE single copies the background of the attached end-state frame (the next shot's
  reverse angle). Twice the fridge and doorway from Robert's single appeared behind Jennifer, and Robert himself
  appeared, despite "never the fridge or a doorway; no part of Robert in frame" plus a correct layout frame
  (SEG08 RP-000137, RP-000140, 448 credits). Wide repairs next to a reverse angle are risky; prefer a tight framing.
  A third attempt as a close-up (RP-000141) fixed the background but put Robert's head and shoulder beside her
  (the start frame was an over-his-shoulder shot). Partial repairs inherit people and backgrounds from both boundary
  frames: plan single shots so their neighbours don't show the other character, or regenerate the whole take.
- "Both hands grip the counter edge" on a standing man in a close/medium close-up, with the island actually BESIDE
  him, made the generator invent a dark ledge in front of him and lean him over it (SEG09 v1, owner FB-000030). Frame
  a scripted grip wide enough to show the known surface with anchor props on it (the laptop and wine glass, "as
  SEG08's S041"), one hand beside his hip, upright, and say "no new ledge".

**Structures that worked:**
- Put each speaker's lines in their own close-up, with the other person off-screen. Use the wide only for
  movement and listening.
- At a cut-in, the wider shot ends in exactly the head angle the close-up opens with (here, profile toward
  frame-right).
- Plain laptop lid, white wine, and distance rules stated once at scene scope.

**Studio procedure:** decide every QC flag (including the transition flag from `inspect transition`) BEFORE
`review present-segment`. Deciding one afterwards makes the presentation stale, the owner's "approve" is refused, and
they have to approve twice (SEG06, 2026-11-27).

**Why:** the owner wants faces readable on every line ([[motivation-and-emotional-logic]]) and geography that adds
up ([[qc-check-joins-and-staging]]). Fighting the generator with wording cost about 3,000 credits on one segment.

**How to apply:** when planning a dialogue segment, prefer alternating singles over two-shots for spoken lines, and
check the cut-in head angles and bracketed delivery words before spending.

- Repairs carry no video reference, so a close-up repair can lose its framing and look (SEG10 S049 v3 came back a medium shot with a sharp background). When the look matters, re-shoot the whole segment with the previous segment as the scene_match reference; it reproduced SEG09's close-up exactly (SEG10 v4). Light wording must agree with the scene rule: 'low-key/shadow' fights 'warm, soft, even'; say 'the same warm soft light on her face, only the blurred background recedes' (FB-000033).
- A slow push-in on a long talking single makes Seedance open the shot WIDE to leave room for the move, and the
  wider frame fills with invented props (a finished roofed birdhouse on a pole, a different radio; Robert SEG18 v1+v2,
  1,652 credits). What worked (v3): a static camera "held exactly as the [character] reference image for the whole
  shot, never moves and never widens", with motion from the actor ("leans in a little, head and shoulders only").
  Describe recurring props as the approved footage shows them ("a plain open wooden box, no roof"), positively.
- Confirmed again (Robert SEG20 RP-000222, 140 credits): a single-shot partial repair of Robert's single between two
  Mike singles came back with MIKE's background (cabinet, radio, an invented roofed birdhouse) and a canvas tool bag
  instead of the product. For a single sandwiched between reverse angles, skip the partial repair: regenerate the
  whole segment with the fixed plan.
- Never put two locations with different wardrobe in one generation (Robert SEG22 v3: the garage shot + the next-morning
  kitchen in one take put Robert's garage jacket and the wrong side of the kitchen into the kitchen shots, plus raw eggs
  and a wide two-shot). Split at the location change, even if one segment becomes short (the owner allows short).
- A 'reach toward him, stop halfway' at arm's length ends in a touch (SEG10 v4, v5) however often 'never touches' is said. What worked: elbow stays bent at her waist, palm toward his chest, the hand stops in the open air halfway, fingers curl, drops (v6). Always check contact frame by frame at full resolution; small contact sheets hid a touch the owner caught (FB-000034). Props: say what the camera sees ('the silver back of the laptop lid, screen hidden'), and put them where she actually left them (her side of the island).

- Wardrobe bleeds from environment references: a kitchen reference showing Robert in plaid made him wear plaid at breakfast despite text saying chambray (SEG23 v1). When a scene's wardrobe differs, crop environment references to person-free areas (AST_ENV_KITCHEN_ROBERT_DOOR). Several moments/times in one take failed twice (SEG22 v3, SEG23 v1); owner OD-035 chose one moment per take.

- Identity sheets leak clothes too: Robert's character sheet (plaid) and Jennifer's SEG08 frame (cardigan) put those outfits into Week 4 (SEG24 v3, v5). Owner OD-036: use head-only crops when clothes differ, and person-free environment crops. 'Track pants' always came out with three brand-like stripes; use plain sweatpants or frame them out.
- Owner FB-000046: a time jump must read instantly as a new day with a pause: an empty establishing beat (different light/weather), then the character arriving. Robert improves gradually (rested, colour, posture), never in a product shot.
