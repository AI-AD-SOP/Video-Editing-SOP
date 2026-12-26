---
name: motivation-and-emotional-logic
description: "Owner checks that every action is clearly motivated and every face/voice fits the character's real emotional state; never let \"put on a normal voice\" become a happy face"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-11-28T09:01:15.063Z
---

The owner asks "why would X do that?" and rejects performances that don't fit the moment. Robert SEG03 v1: it looked like Lisa randomly called Robert (he must visibly place the call himself, outgoing ringback, because he is checking on his wife), and Robert looked happy on the call though he is terrified his wife cheated.

**Why:** script directions like "puts on a normal voice" or "too calm" describe a mask over panic; the generator renders the mask literally (a smile) unless the plan states the underlying emotion and forbids the wrong one.

**How to apply:**
- For every shot, write who initiates each action and make it visible (who dials, who stands, who looks first).
- Write the inner state explicitly next to any mask: "voice put on and casual, face tense and worried; never happy, never a smile".
- Before generating, read each shot as the audience: does the action follow from what the character just learned? Would a person in this situation look like this?
- At QC, check faces against the emotional beat (no stray smiles), not just words and staging.
- "Too calm" / a controlled exterior still has to read as sad or hurt to the owner: SEG03 v5's near-neutral "Be right back" was rejected (FB-000017). Plan a visibly sad face held in, never a blank one.
- Feelings must be readable from face AND body language, so the audience can tell at a glance, while staying natural (FB on SEG05 v2: Robert too blank confronting Jennifer; owner wants slightly sad/mad/assertive). Plan concrete physical cues (brows, jaw, eyes, shoulders, how he walks and stops), small real movements, never theatrical or blank.
- Sound cues must follow the action that causes them: v5's outgoing ring played while he was still scrolling contacts (FB-000017, after FB-000016 said the same). At QC, find each cue's onset (e.g. a 440 Hz tone) and the action frame, and check the order; the fix is the local `sound_cue_before_action` move.

- Owner reminder (SEG15, 2026-11-28): physical and facial expressions must match the script. Every
  segment: derive each shot's face and body from the script line's emotion and the scene's direction (e.g. VISUAL lines),
  write them in the shot, and check them in QC against the script, not only the plan.

Related: [[seamless-segment-continuity]], [[qc-check-joins-and-staging]]

- Owner FB (SEG24 v10, 2026-11-30): Jennifer stood at the sink doing nothing. Every person on screen needs a concrete ongoing task that fits the place (at a sink: washing dishes, rinsing a plate, the rack beside her), written beat by beat with what the hands do before, during and after the key moment. Owner wants long, very specific prompts that leave the model nothing to invent.
