---
name: final-edit-audio-preferences
description: "Owner's final-edit audio taste - voice 2 semitones deeper, Revana music ~20 dB under speech, never mute words on visible mouths"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-13T17:08:02.671Z
---

Skeleton ad (2026-12-02): owner speeds the final CapCut edit to 1.3x, then wanted (a) the voice slightly deeper: picked sample A = rubberband pitch 0.8909 (-2 st), formant=preserved, timing unchanged; (b) background music: liked the pop-house Revana track, then found it too loud until it sat ~20 dB under the voice while talking and ~14 dB under in pauses (volume -17.5 dB on a -13 LUFS track, sidechaincompress threshold 0.05 ratio 3.5); (c) muted words left gaps with the mouth still moving.

Reunion ad (2026-12-12): after I replaced the per-scene in-clip music with one continuous Revana score, the owner wanted the original music back, with new music only over the montage. Done in v4: scenes keep their own in-clip music; one Suno montage cue. Also: Keisha's re-voiced narration did not match and broke up when Seed-VC used a 2.85 s reference; a 13 s reference of her own on-screen lines fixed the match (CAM++ similarity 0.80-0.89).

2026-12-13: the owner still heard the converted narration as wrong and grainy, and wanted more energy. Fix that worked: Seedance voice-only takes (RevanaVoiceTakeProvider) with the character's approved picture + 3 of her own approved voice samples and an energetic delivery cue; keep only the sound. Prefer this over Seed-VC whenever a character must narrate in the voice the video model gave them.

**Why:** voice clarity beats music energy for this owner; silent mouthing is noticed immediately; he likes the clips' own music and wants new music only where a montage asks for it.
**How to apply (music):** never replace the clips' own music with a new score unless asked; propose new music only for montages. **(voice conversion):** Seed-VC reference >= 10 s of the character's own clean lines, and score speaker similarity before delivering.
**How to apply:** offer 3 voice samples before applying; start music near 20 dB under speech and give 20 s previews at the FINAL mix level; only mute/swap audio on voice-over or tiny-mouth shots, otherwise repair the interval. Picture-only fixes in the owner's edit: splice frame-exact, keep their audio byte-identical. Related: [[revana-only-provider]], [[pronunciation-get-it-right-first]].
