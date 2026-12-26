---
name: narration-slice-must-be-muxed
description: "Voice-over segments must carry the planned narration track (audio_slice), never the video model's own sound; a missing_line QC flag is never rejected without checking the actual audio"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-21T04:05:08.892Z
---

Treelot SEG19 (owner 2026-12-20, a pause in the middle): the delivered clip carried Seedance's own made-up narration, which skipped L082 and L084, leaving silent holes; I had rejected both missing_line flags.

**Why:** the plan said the take's sound is discarded and the approved narration (plan bundle audio_slice) is muxed in the edit, but that mux never happened, and the QC flags were dismissed as transcription noise.

Follow-up same day: the owner rejected the Liam narration  and kept the video model's own narrator; the missing lines were filled in THAT voice (Seed-VC conversion of the approved take, target = the clip's own narration, level-matched over its ambience). So when a generated narrator voice is what the owner hears first, ask before swapping it, and fill gaps in that voice.

**How to apply:** for any segment whose bundle has an audio_slice, mux that track (offset so each line lands on its shot) before QC, with a quiet ambience bed so there is no digital silence at joins. Treat missing_line / whole-line script flags as real until the audio is transcribed and measured. Related: [[room-tone-must-be-silent]], [[self-repair-before-presenting]].
