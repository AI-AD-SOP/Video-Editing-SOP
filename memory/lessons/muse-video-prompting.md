---
name: muse-video-prompting
description: Muse Video 2 needs places, distances and prop patterns spelled out in every shot; single-shot remakes with frames of the kept shots cost 40 credits
metadata:
  type: project
---

Learned on clip 1 of the pool ad (2026-12-24), Muse Video 2 (`muse-video-2.0`):
- **Say where everyone stands and what lies between them** in every shot ("beside the ladder, several metres of patio between him and the house"). Without it Muse moves people between shots.
- **Describe a prop's pattern in every shot that shows it.** "Striped towel" gave a different towel in each take; bands, thin lines and fringe gave the same one.
- **A person in the background needs a depth**: name what is between them and the door, or they end up on the doorstep.
- **Remake one shot, not the clip**: `repair_segment.py <n> <RP> 0.3,3.3` attaches two frames of the kept wide shot as place pictures (40 credits). It returns 4 s with new sound: trim the picture and keep the approved take's sound.
- **Still-camera shots can be fixed for free** (crop, straight pool edge, rails): see `derived/fix01/edge8.py`.
- Look at a zoomed frame before accepting: a camera shadow, a wrong towel and a blurry pool edge were all invisible in the small contact sheets.
- **Leaving a place** (clip 2): say she has her back to the camera from the first frame, is gone after about a second, and who is left in the picture. "Walks out through the gate" gave a girl hiding behind the gate, then one walking in.
- **A remake changes the place unless it is described**: attach a kept frame of the same view and say what fills the foreground, middle and edges ("dry concrete up to his shoes, pool only at the far left").
- **Handing something over**: say there is one object in the whole picture and that the giver's hands are empty until the end of the shot.
- **A held prop that keeps vanishing**: do not pay again; cut from a tight face crop to a detail (feet, hands of the other person) so the empty hands are never seen. Free, recipe in `derived/fix02/build.sh`.
- **A room picture with a person in it copies that person's look** (clip 5): "take only the place" was not enough, the heroine came back with her earlier hair and clothes. Crop the people out, or say in the shot which hair, build and clothes she has now and that the other woman is not in it.
- **A view out of a window must not show the house itself**: the yard picture put the heroine's own house across the pool. Say what stands behind (fence, trees), or crop the shot in.
- **A light that goes out**: "steady at first, goes out once at the press, stays out, no flash, no other light turns on". Without it Muse adds a flash.
- **Sleeping hands and socks**: name bare hands and wrists; "wool socks" in the shot gave a knitted glove.
- **Parked car**: say the world outside stays still like a photograph.
- **Remake context frames must come from outside the replaced shot.** The picture-only remake keeps the first take's sound; assemble with a small `derived/fixNN/build.sh`.
- **A misread narration line**: `derived/voice_take.py` speaks the exact words again with the approved voice sample (50 credits for 5 s). Compare the pitch with the earlier clips and join in a pause.
- **Name what lies on a table from the first shot of a scene** (clip 6): the bowl appeared four seconds late. A paid remake (40 credits) left it out again and also lost the mug and a chair.
- **A missing still object can be set in for free**: cut it out of a later shot of the same clip, follow the table's size and shift frame by frame, add a contact shadow. Recipe `derived/fix06/bowl.py`. Compare every prop of a remake with the shot it replaces before using it.
- **A doubled phrase off screen**: drop one copy and start the other later, so the clip keeps the ordered length (a shorter clip fails the length check).
- **Compare the room record with the filmed sides before paying for the next clips**: 43 mismatches were found in one review after clip 5.
- **Muse can add a quiet music pad although the prompt forbids it** (clip 7): measure the gaps between words (-43 dB with steady tones instead of -63 dB). Voice/music split costs 14 credits; the voice track comes back about 47 ms late, so align it, then add room tone from the clip before. Recipe `derived/fix07/sound.py`.
- **Inside-the-body shots**: under a "photoreal" style line, "rose-red tube" came out as raw, ridged flesh. Ask for a clean 3D medical animation, a smooth round tunnel, and name the shot as the one exception to the photoreal rule.
- **A narrowing vessel**: the remake grew a thick ring round the opening. Free fix: keep the filmed inside, draw the smooth wall of the first frames round it and shrink the opening evenly. Recipe `derived/fix07/vessel.py`.
- **Someone in the foreground drifting in and out**: slow down the calm part of the shot and crop in slightly (free, `minterpolate`).
- **Repair prompts are built from the plan text only**, not from the finding: when the wording caused the flaw, correct the plan first.
- **A multi-shot remake can add an unplanned shot at its end**: check its cuts before using it, and slow the shot before it to fill the gap.
- **A skipped small word can hide behind the script-primed check** (clip 9: "garlic in the drugstore" was spoken without "in"; the primed pass still "heard" it). Run `derived/small_words.py <n> <clip>` on every new clip: it listens in many windows without the script. Free fix: take the same word from the character's own approved narration, lower it to the sentence's pitch (`rubberband`, formants kept), add it, and take the time out of the next silence. Recipe `derived/fix09/say_in.py`. Read the whole sentence again afterwards: the first try replaced the neighbour word "the".
- **"White plastic bottle" came out see-through with capsules**: say "solid snow-white plastic that cannot be seen through", "exactly one bottle", and attach a picture of the filmed bottle in every later shot.
- **"Camera in the middle of the back seat" showed the passenger's face**: put the camera directly behind the person whose face must stay hidden.
- **Several broken shots in a row at the end of a clip**: one joint remake (12 s, 120 credits) keeps the same prop and place, comes out longer than needed, and can then be trimmed to the narration. The remake's own sound had no music and gave clean room and road noise.
- **Real brand marks appear by themselves** (car badge on a steering wheel): look at cars, phones and appliances at full size; paint a small still badge over with the colour round it (`derived/fix09/badge.py`; `delogo` smears next to light edges).
- **Look at the picture edges of the last shots at full size**: a stray knuckle at the border went away with an 11% closer crop.
- **Compare every returning prop with its approved picture BEFORE approving, also when it is small and blurred** (clip 10: the paper on the fridge had become a written list with tapes and an extra ornament; only the magnet's colour was noticed, and an approved clip can only be reopened by the owner). Put the asset picture and the zoomed frame side by side.
- **Repainting a background object in a still shot**: median plate, estimate each frame's drift (0.25 px steps), paint on the plate, move the paint with the drift, leave out every pixel that differs from the plate (hands, glasses). Recipe `derived/fix10/sheet.py`.
- **A prop stays "held" in the plan until the plan says it is put down**: the safety check then counts two holders in a later clip. After every plan change list the props with more than one holder over the whole ad (`plan_timeline`).

**Why:** the first two takes failed on places and props, not on faces or words.
**How to apply:** check these points in the plan text before paying for a Muse clip. Related: [[geography-follows-movement]], [[fix-by-editing-the-shot]], [[check-repair-plan-size-before-paying]].

**Garbled handwriting becomes real words for free (Water's Perfect clip 11):** recipe `projects/everwell-black-pool-muse/derived/fix11/words.py`. Works when the camera is still: find the filmed ink over the whole shot, close it away only there, protect the pen with a cone at its measured tip, then darken the paper with a handwriting font laid along the filmed lines and reveal it with the pen. Soften the new ink like the filmed focus. Use only words the script says.
**A repeated action across two shots (pen laid down twice):** end the first shot while she is still writing and stretch that part gently (up to about 2x, motion-interpolated); let the second shot do the action.
**Returning view at night:** give the model a frame of that same view filmed at night, not a daytime half view; look through approved clips for one before paying.
**Lessons of clip 12:**
- **A picture-only remake of a voice-over part once lost the narration**: Muse always returns a sound track. Fixed in code (`splice(keep_sound=…)`); still compare loudness before and after every remake.
- **Pills in a hand next to a prescription bottle**: say the bottle stands closed with its cap on, nobody touches it, and the pills already lie in the open palm. Otherwise the product is poured out of the medicine bottle.
- **A list picture gives readable handwriting** in the shot: attach the real written sheet as a prop picture.
- **Phone light in a dark room ages a face by 20 years**: state the age, "no more and no deeper lines than in her start picture", eye-level camera, and a soft, nearly white light. Attach a frame of her look (glasses, hair, clothes) from an approved clip.
- **"Sits at the table" came out standing**: attach a filmed frame of the same person seated in that view and say where her hands and the papers are. Name the side the hands come from in close-ups, so she does not change seats.
- **A remake is longer than its slot**: look at the unused seconds before paying again; a reveal that was too short could be re-timed for free. Collect all raw takes and build the clip once at the end (`derived/fix12/build.sh`) instead of re-compressing after each remake.
- **`--single-shot` in the repair plan** replaces one shot only (40 credits) and leaves a good neighbour alone.

**Lessons of clips 13 to 16:**
- **Product close-ups**: say "the whole pouch inside the picture with clear space on both sides". Muse garbles the small print; lay the real print over it for free, light kept (`derived/fix16/label.py`: line up each caption by itself, then follow the pouch). When the pouch bends or turns, give the first position of each caption by eye.
- **Black softgels turn amber when light passes over them**: free colour-only fix, `derived/fix16/gels.py`.
- **A splash muffled below about 3 kHz is no longer heard as a splash**: keep the hiss (low-pass at 7 kHz). Measure the peak after adding any sound.
- **Fine lines in face close-ups**: `derived/fix15/clean.py` smooths the skin, night shots included.
- **After cutting out invented words, bring the clip back to its length with unused real footage** (match cut on the same movement, closer crop).
- **Never change a scripted picture direction to fit a take.** Say "swimsuit", never just "suit"; say "bare hands, no rings" in every hand shot; give the first frame of action shots and the exact number of people.
- **After a computer crash, check the newest files before using them**: a freshly written clip had blank patches although its size was right. Compare it with the registered fingerprint and restore it from the build copy.
