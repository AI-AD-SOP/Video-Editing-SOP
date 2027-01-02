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
