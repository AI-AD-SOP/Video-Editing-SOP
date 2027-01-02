---
name: pronunciation-get-it-right-first
description: "Owner expects Claude to get pronunciations right without asking them to listen; design prompt respellings by sound (soft G -> 'j') before generating"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-01T10:44:13.998Z
---

Owner (2026-12-01, Skeleton SEG03): 'softgels' must have a soft g; find and fix such errors without asking the owner to listen again, and without spending many takes on it. Seedance mangled 'garlic' (4 of 5 takes), 'softgels' ('sawfels', then hard G with 'soft-gels') and 'S-allylcysteine' (slow with the guide's commas).

**Why:** each listen-check round and re-take costs the owner time and credits; the local transcriber cannot judge consonants (it snaps to real words).
**How to apply:** before generating, scan every line for product/ingredient words and write respellings by SOUND: soft G as 'j' ('soft-jells'), hard endings explicit ('gar-lick'), one fluent word with hyphens not commas ('ess-Al-ill-Sistine', OD-050). Get owner OK for a new guide entry once, then never ask them to re-listen to the same word. Prefer audio-only swaps when the mouth is off screen. Keep dense hard-word passages in short clips (~12-18 s, OD-051): long 30 s takes slur. Related: [[owner-speed-fewer-review-rounds]].

Treelot clip 7 (2026-12-20): Reyes said "plaque" as "plag" although the guide says "PLAK"; QC flagged "plague" and I rejected it as transcriber noise, and the owner caught it later. A substitution flag on a pronunciation-guide word is a real defect until measured (final consonant, vowel formants) — check it against the guide's say_it_like before rejecting. Fix = guide respelling via Revana TTS + Seed-VC, word-only swap while the speaker is off camera.
