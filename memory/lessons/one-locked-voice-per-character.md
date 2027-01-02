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

**Patched words and the joined ad (owner, 2027-01-01):** in the Dewly Little Sheets ad, three words cut in from an earlier take sounded like another person, and the voice also drifted inside one clip. Checking words and median pitch had not caught it.
- Before the finished videos are shown, run `voice_audit.py` (recipe: `projects/dewly-little-sheets/derived/voice_audit.py`) on the joined ad without music. It gives every line a likeness to the character's on-camera voice, plus tone and loudness. Compare parts of the ad with each other too.
- Judge short lines against real lines of the same length: genuine 2 s lines scored 0.73-0.79, genuine 1 s pieces 0.49-0.67 at the lowest to the middle. A patched line scored 0.61.
- Never patch a few words from another take into a sentence. Record the whole sentence once (text-to-speech, about one cent), convert it with Seed-VC to the character's on-camera voice, and give the shot a few more frames if it needs room.
- Convert every line that drifts, not only the one that was noticed. `--keep-intonation` left the lip timing within 0.01 s. Then set all lines to one loudness (`voice_mix.py`).
- Seed-VC used about 2% battery a minute: ask for mains power before starting.
