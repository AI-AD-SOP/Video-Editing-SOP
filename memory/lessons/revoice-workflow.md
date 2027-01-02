---
name: revoice-workflow
description: "How a finished ad was re-voiced and de-musicked (voice/music split + ElevenLabs targets + local Seed-VC), its costs and traps"
metadata:
  node_type: memory
  type: project
  modified: 2026-12-03T21:55:32.366Z
---

Robert ad (2026-12-02/03, OD-058/059): owner wanted more human, consistent voices with the same emotion, and the piano removed outside the bar, picture untouched.

- Voice/music split: `RevanaSeparationProvider`, 14 credits ($0.07) per track up to 8 min; gives voice and music only, so sound effects need their own check.
- Targets: ElevenLabs v4 presets via Revana (RevanaSpeechProvider, 42 credits per 1,000 characters). The owner lets Claude pick the voices.
- Seed-VC: `tools/voice_convert.py convert|batch` (`--keep-intonation --steps 15`; installed in ~/voice-tools with its `setup`). CPU RTF ~13 on mains power; on battery or with <1 GB free RAM it crawls (one 1 s line took 3 h) and the laptop sleeps overnight: request keep-awake and ask the owner to plug in before long runs.
- Traps found by QC: Whisper word STARTS can be seconds early, so speaker turns must be trimmed to real speech; a turn edge that cuts a word half-converts it ("Sure" became a swear word). Script-primed re-transcription of every flagged window before delivery.
- Scripts: projects/everwell-black-robert/derived/revoice/ (align_speakers.py, remix.py, fix_cuts.py). Related: [[revana-only-provider]], [[final-edit-audio-preferences]].
