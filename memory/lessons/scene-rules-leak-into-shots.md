---
name: scene-rules-leak-into-shots
description: a scene or character rule prints for every shot; one that is only true later in the scene puts the prop or place into the wrong shot
metadata:
  type: feedback
---

A rule with scope "scene" or "character" is printed for every shot it covers, also where it is not true yet.

**Why:** in Water's Perfect "the phone leans on the fruit bowl" applied to the whole call scene, so the phone stood there before anyone put it down. That shot had to be remade, also because "from the doorway to the glass door" was filmed from outside with the pool at the kitchen floor.
**How to apply:** give such rules shot scope, starting with the shot where the thing appears, and look for rules that contradict one shot (a person who is elsewhere in one scene). For a view out of a house write where the camera stands ("the camera stands inside the kitchen, looking out through the glass"). After a prop is filmed, name it as filmed (flowered mug, oranges and pears). Two people with the same kind of prop need two prop ids, or the gate stops the clip. Run `reasoning.check_plan` on the whole plan once, not clip by clip. See [[compiled-prompt-omits-framing]], [[plan-follows-filmed-sides]].
