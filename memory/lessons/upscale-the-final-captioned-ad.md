---
name: upscale-the-final-captioned-ad
description: "Upscale the owner's finished captioned ad (not separate clips) with the Revana upscaler in <=60 s keyframe pieces; remux original audio"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-21T14:09:32.399Z
---

Owner 2026-12-21: upscale the final video with captions, not the individual segments.
Upscaling = the Revana upscaler at 1080p (`pipeline.upscale_video`, 3 credits/s = $0.015/s) applied to the final captioned ad.

**Why:** the owner's deliverable is the assembled, captioned ad; upscaling clips would need re-editing and re-captioning.

**How to apply:** Revana takes <=60 s / <=50 MB, so split the video stream at keyframes with stream copy
(`-f segment -segment_time 45 -reset_timestamps 1`), upscale each piece, concat with `-c copy`, and mux the source's
original audio back (Revana re-encodes audio). Verify total frames, duration and audio MD5. Recipe:
`projects/everwell-black-treelot/derived/upscale-full/`. The upscaler sharpens shallow-focus backgrounds and invents
detail in soft shots; the owner accepted that look. A stopped run can leave a submitted task: settle it with
`pipeline.resume_music(..., uid, out)` (not billable), never resubmit. Related: [[captions-after-final-assembly]].

**Update 2026-12-22 (factory ad): what gave the cleanest result.** Upscaling the captioned file left coloured ghosting on
the caption letters and scrambled the small print on the EverWell bag. Better: (1) upscale the assembled ad WITHOUT
captions, (2) put the original bag pixels back with a tracked mask, (3) burn the captions last, (4) copy the original audio.
Test one short piece and zoom in on captions + label before paying for the rest. The upscaler may take only one job at a time
("service is busy" = failed, 0 credits: send the pieces one after another; 2-13 min each).
Recipe: `projects/everwell-black-factory/derived/upscale-full/compose.sh`.

**Update 2026-12-25 (Water's Perfect, Seedance): the full recipe, `projects/everwell-black-pool-seedance/derived/upscale-full/`.**
- Upscale the delivered clips one by one (each is under 60 s, frame counts stay identical), no captions.
- The upscaler shifts colour: black cloth turned navy, contrast went up. Free fix in `compose.sh`: sharp picture minus its own blur
  plus the blur of the original clip (ffmpeg `mix` weights 1 1 -1, sigma 8). Colours then match the approved clips.
- Product label: `labels.py` puts the original pixels back and adds only the fine detail of the real product photo, fitted to a
  fraction of a pixel. A fit that is 1 pixel off shows doubled small letters: refine on the print with light and shade removed.
- The clips carry BT.601 colour without a tag. A 1080p file is read as BT.709, so convert and tag it or skin tones shift.
- Zoom in on every small writing (notes, labels, letters, clocks) before and after; put original pixels back where it is scrambled.
- Scrambled by the upscaler in this ad, seen only when zoomed in: a handwritten list in a wide shot, small pills in a bottle, letters on
  a moving pouch. Original pixels went back inside a soft mask (`keepNN.pgm` + `compose.sh`); the big notes and labels were fine.
- Shifting time by seconds added 2 frames to one clip: count in whole frames (`settb=1/24,setpts=N`) and check every frame count.
- Price it per clip: Revana rounds every clip up to whole seconds. 392 s in 15 clips cost 1,224 credits, not the 1,215 quoted from the
  total length. Quote the sum of the rounded clips.
