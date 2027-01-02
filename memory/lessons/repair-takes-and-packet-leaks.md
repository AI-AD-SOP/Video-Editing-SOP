---
name: repair-takes-and-packet-leaks
description: Seedance 2.6 repair takes - neighbouring scenes and the product leak in; people need their picture on every shot; wipe static logos locally; test-edit early
metadata:
  type: feedback
---

Lessons from a full ad repair on Seedance 2.6 at 720p:
- A re-take of one shot copies people and props from the frames across its two cuts. When the neighbours are other places, pass `no_edge_frames`.
- A re-take can draw the packet wrong even with the product picture attached. Compare it with the first take; keep the first take when its product is right.
- State "no packet in this shot" on every shot without one, and the exact count on every shot with one.
- Attach a person's picture to every shot that shows them, also voice-over shots.
- A reference frame that holds extra props or people needs "only for the place".
- Invented washer and shirt-tag names appear even when forbidden. On a still shot wipe them locally (`delogo` over the name only, never across an edge), checking the first and last frame of the shot.
- Packet wording that works: its front to the lens, never mirrored, never a box.
- Make a captioned test edit as soon as a few clips exist: it shows captions over signs, packets and faces early.
- When the place picture itself shows the wrong thing (a machine, too few packets), a normal re-take redraws it. Use edit mode (`edit_instruction`): it leaves the place picture out. It fixed the packet count, swapped a person and restaged hands in voice-over shots.
- For counts in edit mode, say "keep these packets exactly where they are, change only the hands" once the count is right.
- Edit-mode takes can hold one or two stray frames of the next shot near the cut: look frame by frame there.
- Wrong small print in a close-up: lay the real product picture over it, tracked (free). A small brand-like tag on clothes: paint it over in the cloth's colour (free).
- Final edit: match the loudness of the earlier delivery, start a bleep slightly before the word, end captions before the cut.

**Why:** these caused nearly every re-take in that ad.
**How to apply:** when writing prompts, planning repairs and laying out captions. Related: [[look-at-every-shot-full-size]], [[untouched-footage-bit-exact]].

**One badly said word in a voice-over:** first look for the same word said well by the same character elsewhere in the ad. Cut it in at the quiet closures, match loudness and pitch, and take the length difference out of the next pause. Free, and the voice stays the same (`projects/dewly-jug-rant/derived/word_fix.py`). A word the transcriber misspells ("detagent") is a real flaw: fix it before showing the ad.

**Clean half of a split-screen comparison:** it must be clearly visible and spotless, at the same brightness as the other half. A dark shirt with a darker patch reads as a stain. Free fix: rebuild it from the other half's own frame, with one even cloth texture over the whole area (`derived/shirt_fix.py`).
