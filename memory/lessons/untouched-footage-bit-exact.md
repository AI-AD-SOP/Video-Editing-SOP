---
name: untouched-footage-bit-exact
description: "Owner FB-000143: when fixing part of a clip, the unaffected original footage must stay untouched (stream-copied, never re-encoded); only the fixed part is new"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-18T19:24:00.358Z
---

The owner wants the unaffected footage left untouched, with only the faulty part replaced. This came after the Tree Lot clip 01 v11 composite, which re-encoded all 30 s once (PSNR about 51 dB, visually the same, but not the original bytes). It looked to the owner as if the whole clip had been remade.

**Why:** the owner wants the approved footage preserved exactly, and to be able to trust that only the error was replaced.

**How to apply:**
- For any partial fix, copy the untouched stretches byte for byte (`-c copy` pieces joined with the concat demuxer) and encode only the replaced part.
- Cut at keyframes. Seedance clips have a keyframe at every hard cut, so a shot-sized fix usually lands on keyframes; check with `ffprobe -skip_frame nokey`.
- Burned-in text likewise: re-encode only the span the text covers, not the whole clip.
- When reporting a fix, say exactly which seconds changed and that the rest is the original file's bytes.

Related: [[delivery-change-split-composite]], [[fix-by-editing-the-shot]].

**Recipe that worked (Tree Lot clip 01 v12, 2026-12-18), copy in `projects/everwell-black-treelot/derived/bitexact-seg01/`:**
- **Video:**
  - Split at keyframes: `-c copy -f segment -segment_times a,b -reset_timestamps 1`, picture-only (`-map 0:v`).
  - Encode the new piece with the original's x264 settings (`-preset medium -crf 16`, same timescale 12288); check that its `extradata_hash` matches.
  - Join with `-auto_convert 0 -f concat`. Without that flag, the concat step inserts SPS/PPS into keyframes and the bytes differ.
- **Audio:**
  - Work at the ADTS packet level: copy the original packets, then splice in only the new packets (AAC 32 kHz = 32 ms each).
  - Feed the encoder one original packet before the new span and the original sound after it. Without the sound after it, there was a 10 ms dip at the join.
  - Mux with `-itsoffset -0.032 -avoid_negative_ts disabled` to keep the original priming.
- **Verify:** per-packet `framemd5` of video and audio (and raw ADTS data) against the original.
