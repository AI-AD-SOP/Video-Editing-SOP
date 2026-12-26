---
name: one-locked-voice-per-character
description: "Owner FB-000147: lock one voice onto each character for the entire ad, re-takes and repairs included; audit pitch across clips before delivery"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-18T20:37:09.735Z
---

The owner wants one voice locked to each character for the entire ad. This was 2026-12-18, Tree Lot, while clip 01's Dale line was being re-taken.

**Why:** a re-take or repair is a new generation and can drift a character's voice. The owner hears any change.

**How to apply:**
- Every speaking character gets a voice sample from their first approved line: [[voice-reference-every-character]].
- Every later generation or repair where they speak must carry that sample. That includes repairs inside the segment the sample came from.
- After any re-take that contains speech, compare the new line with the character's other lines.
- Before delivery, run a cross-clip audit, e.g. `projects/everwell-black-treelot/derived/voice_audit.py`: Whisper locates each line, then it measures median pitch per line against the character's median.
- Pitch is only a proxy. Flagged lines get a listen or a re-voice, e.g. Seed-VC to the character's sample: [[revoice-workflow]].
- Excited lines run higher (Dale: about 109 Hz calm, 130-139 Hz excited), so judge against the line's emotion too.

Related: [[seamless-segment-continuity]].
