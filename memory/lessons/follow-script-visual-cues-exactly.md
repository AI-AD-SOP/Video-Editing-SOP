---
name: follow-script-visual-cues-exactly
description: "Owner FB on Reunion SEG01 v10 (2026-12-09): every VISUAL cue in the script must be shown exactly and read clearly to the audience; split segments freely"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-10T01:47:04.727Z
---

Every script VISUAL/stage-direction line must appear on screen, exactly as written, and the audience must be able to
read it at once.
- "Earl hits the game winner" means: drive, spin, layup, his team mobbing him, the other team walking off.
- "sweat pouring down his face" means visibly soaked.

The plan once skipped L014's game winner and showed a dry Jordan, and the owner rejected it.

**Why:** the owner judges the ad against the script's visuals line by line. Story beats that are implied or skipped read as mistakes.

**How to apply:**
- Before planning, build a cue-coverage map: each stage-direction line maps to the shots that show it, and nothing is left unmapped.
- Segment count and lengths are at Claude's discretion, for every scene. Split a scene across segments rather than cram
  it, as long as it looks like a professional ad.
- Sports and group scenes need believable extras: a family game has teams, not a one-on-one.
- Fix one court/room map and keep the action anchored to it across cuts. Example: a jumper "from the top of the key" must
  show the hoop at that distance; never cut from half court to under the basket.

- **On-screen text in the script must be on screen in the segment I present.** Never leave it "for the edit". A time
  jump also gets a visual cue. Without it the audience cannot know (Reunion SEG04). Use `studio inspect time-card <p> <n> "<exact script text>" --reason …`, which adds the text over a full-colour
  fade from white while a soft blur clears. The owner rejected a grey tape-rewind look, so never
  desaturate.
- **Plan fields:** the brief takes a shot's action from `performance_detail` (begin_action, action_progression,
  end_action). Editing only `performance.actions` never reaches the model; that's how SEG04 v1 came back with an empty
  court.

Related: [[geography-follows-movement]], [[camera-angle-changes-often]], [[objects-read-instantly]],
[[motivation-and-emotional-logic]], [[segment-length-flexible]]
