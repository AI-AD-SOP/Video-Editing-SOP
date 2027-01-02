---
name: common-words-can-misrender
description: "Seedance can garble ordinary words (not just guide words); judge dialogue by unprimed isolated transcription, cap repairs at 3, then hand the owner a timestamped listen item"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-18T09:49:51.905Z
---

Tree Lot SEG08 (2026-12-18): L040 "spice rack" came out "spice stand" (v1, consistent in 3 unprimed passes) and then "tank/dank" in two level-5 repairs (v2, v3), although the prompt sent "spice rack" verbatim. The script-primed pass always "heard" rack, so it proves nothing.

**Why:** the owner's script must be exact, but repeated paid re-takes of a common word don't converge, and a repair can break picture continuity (v2 filmed Dale from behind in a fully worn flannel because the foreground person wasn't in the shot's character list).

**How to apply:**
- Right after generation, run an isolated, unprimed transcription of each short phrase; a consistent wrong word confirms the defect. Inconsistent low-confidence hearings are a listen item, never a confirmed defect.
- Before a repair, make sure every person visible in the replaced shot is named (framing text or characters) so the model gets their reference and wardrobe.
- After 3 attempts, keep the version with the best picture and report the exact timestamp for the owner to listen.
- Related: [[pronunciation-get-it-right-first]], [[check-repair-plan-size-before-paying]], [[self-repair-before-presenting]]

**Fix that worked (owner FB-000162, 2026-12-18; owner wants the exact script word, a listen item is not enough):** word-only splice. ElevenLabs v4 take of the phrase via Revana (`derived/rack_tts.py`, ~1 credit) -> Seed-VC (`tools/voice_convert.py`) on the FULL phrase without `--keep-intonation` (f0-off follows the target's pitch: 109 vs 107 Hz; with `--keep-intonation` it kept the source pitch, ~150 Hz) using ~10 s of the character's own speech from the clip as target -> splice only the word with `derived/audio_splice.py`, room tone from a pause mixed under it, end the cut in the silence BEFORE the next word (cutting at its onset turned "has" into "guys"). Verify with 3 isolated transcript windows. Picture stays byte-exact.
