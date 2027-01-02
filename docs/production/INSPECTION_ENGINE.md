# Inspection, QC and selective repair engine (Phase 9)

Code: `tools/studio/inspection/` · CLI: `studio inspect …` · Skill: `quality-control` · Agent: `qc-reviewer` ·
Tests: `tests/test_inspection.py` · Demo: `tests/demo_phase9.py` -> `examples/demo-studio/reports/phase9-qc-demo.md`.

## 1. What kind of evidence each check is
| Kind | Examples | Can it PASS a QC category? |
|---|---|---|
| **Deterministic measurement** (FFmpeg/ffprobe, code) | decode, duration, 480p, 9:16, fps, streams, timestamps, black/frozen/duplicate frames, silence, clipping, loudness, cut times, join similarity (SSIM) | yes |
| **Statistical transcript** (local Faster Whisper small.en, CPU INT8) | words, word timestamps, word probability, segment no-speech probability | yes, only with high confidence; differences need independent support to be *confirmed* |
| **AI judgment from sampled frames** (Claude viewing extracted PNGs / contact sheets) | identity, wardrobe, product, style, realism, artefacts, pacing | only for subjective, non-must-match categories; must-match categories become `REQUIRES_HUMAN_INSPECTION` |
| **Human judgment** (owner, via terminal confirmation) | watching/listening, voice identity, lip-sync, emotion, claims implications | yes |

**There is no continuous video or audio understanding.** Motion is judged from sampled frame sequences and
measurements; sound from measurements and transcripts. Coverage is recorded (`frames extracted / frames in file`,
frames actually viewed per review) and never claimed as complete.

## 2. Layers (`tools/studio/inspection/`)
| Module | Does |
|---|---|
| `media` | ffprobe/FFmpeg helpers, SHA-256 fingerprints, full decode check, per-frame MD5 table |
| `technical` | spec compliance and frame-level measurements. Findings: `pass`, `confirmed_defect` (wrong whatever the intent: decode error, wrong resolution, missing audio stream, whole clip black/frozen), `suspicious` (may be intentional: a black interval, a hold), `info` |
| `audio` | presence, silence intervals, loudness (EBU R128), clipping, sample discontinuities, abrupt level changes; voice/speaker/emotion/lip-sync/music fit = `requires_human` |
| `frames` | targeted sampling (uniform, first/last, ±frames around planned and detected boundaries, dense inside suspicious intervals, full on request) -> PNGs linked to frame index, timestamp, source SHA-256, version; timestamped contact sheets |
| `shots` | `scdet` cut detection vs the plan: planned cut matched / missing / unplanned / very short shot / cut inside a spoken word; order and motivation = AI/human review |
| `transcribe` | interchangeable backends: `faster-whisper` (installed, offline), `ffmpeg-whisper` (placeholder: no model authorized), `simulated` (tests only) |
| `dialogue` | exact comparison with the ledger (section 3) |
| `cache` | `inspection_runs`: (media SHA, analyzer, version, settings SHA) -> result; reused, resumable, append-only |
| `engine` | `inspect_segment()`: runs all layers for one registered version (refuses changed files), creates defects |
| `review` | AI/human review records bound to the frames actually seen; disagreements reported |
| `defects` | structured defect records (section 4) |
| `qcbuild` | consolidated QC report -> the existing `studio.qc` state machine (section 5) |
| `transition` | segment N-1 (approved) -> N join inspection (section 6) |
| `repair`, `replace`, `loop` | planning, local replacement, execution + re-inspection (sections 7-9) |
| `reference` | reference-ad analysis for research (section 11) |
| `report` | owner review report (same service for the future dashboard) |
| `simulated` | `SimulatedVideoProvider`: real local test-pattern video for tests/demos (not Revana quality) |

## 3. Dialogue verification (non-negotiable)
- Expected words come from `script/ledger.json` in the segment's planned order (plan text that differs from the ledger
  is reported as a conflict; the ledger wins; the script is never edited).
- Normalisation: case, punctuation, digits↔number words, "3.5"→"three point five", "%"→"percent", "ok"→"okay",
  "tea.example"→"tea dot example". Shown in every result.
- Differences: `missing`, `missing_line`, `substituted`, `added`, `repeated`, `reordered`, `unscripted_speech`,
  `runs_beyond_segment`, `truncated_word`, `wrong_speaker` (from speaker-observation records only).
- **Confidence** (thresholds in `dialogue.THRESHOLDS`): word probability ≥ 0.85 and no-speech < 0.3 = high;
  < 0.5, no-speech ≥ 0.6 or avg log-prob ≤ −1.0 = low; otherwise medium. A missing word inherits the confidence of
  the words around it and needs the gap to be measured silent.
- **Confirmed** only when confidence is high AND independent support exists: the difference persists in a second,
  script-primed transcription pass, or (missing words) the audio is measured silent where the words belong.
  Everything else is **suspected**: a person listens before any repair. Low-confidence differences never trigger
  regeneration (owner instruction, 2026-11-24).
- No-dialogue segments: low/medium-confidence text is labelled `possible_hallucination` (minor, suspected).
  Real example: the smoke video's ambience was transcribed as "Thanks for watching!" (word probability 0.004).
- Transcripts are internal QC records, never captions, never uploaded.

## 4. Defect records (`qc_defects`, events in `qc_defect_events`)
Fields: id, project, segment, version, content SHA, shot/line ids, start/end, category (QC category), check id,
description, expected, observed, evidence, SOP/plan requirements, lessons, severity (`critical`/`major`/`minor`/
`acceptable_variation`), confidence, verification (`confirmed`/`suspected`/`hypothesis`/`rejected`), detection method,
`mandatory` (script, identity, product, claims), root cause + status (`unknown`/`hypothesis`/`established`),
recommended correction, status (`open`/`repaired`/`accepted_variation`/`rejected`/`superseded`/`unresolved`),
link to the Phase 4 learning defect. Rules (code-enforced):
- an AI judgment alone never confirms a defect; confirmation needs a measurement, a corroborated transcript, or the
  owner (`studio inspect defect-confirm --method human`, terminal confirmation);
- only the owner resolves a defect as not-a-defect or acceptable variation (`studio inspect defect-resolve`);
- a cause is "established" only by a verified repair; duplicates of the same finding are not re-created;
- confirmed defects are written to the learning engine (`defects`), repairs and their verified outcomes to `repairs`,
  successful strategies to `successes`.

## 5. QC report and gates
`studio inspect qc` builds one check per post-generation category with an existing status (PASS, FAIL,
NOT_APPLICABLE + reason, UNVERIFIED, REQUIRES_HUMAN_INSPECTION) and records it through `segments.record_qc`:
`repair_required` -> CHANGES_REQUESTED, `incomplete` -> stays in QC, `ready_for_owner` -> AWAITING_APPROVAL
(never APPROVED). Unresolved suspected critical/major problems on mandatory requirements are UNVERIFIED (blocking).
**Approval gate (code):** `studio approve` is refused while the version has open confirmed critical/major defects or
unresolved mandatory suspected ones (`QC_DEFECTS_OPEN`). **Pre-generation gate:** new check `previous_qc` blocks
segment N if confirmed critical/major defects are open on the approved N-1. Human approval stays mandatory.

## 6. Transition inspection
`studio inspect transition <project> <n>`: direct-cut preview (Phase 7 tool; originals untouched; no crossfade),
the last 3 frames of N-1 and first 3 of N, SSIM across vs within, 1-second level change, the dialogue boundary from
both transcripts vs ledger order, and the Phase 7 contract classification (same-moment cuts expect continuity; new
day/location may change clothes and light). `MeasuredObservationSource` fills only measured observation fields
(dialogue boundary); visual fields stay `unknown` until reviewed with evidence. Planned values are never copied.

## 7. Repair planning (least destructive first)
1 technical edit (conform/re-encode, trim non-content edges) · 2 local audio/timing (lower gain, A/V offset, trim audio
tail) · 3 local asset correction (always owner decision) · 4 targeted interval/shot regeneration · 5 larger sequence
· 6 full segment. Rules: confirmed defects only (otherwise `needs_verification`); approved footage refused; intervals
keep whole lines, snap to detected or planned shot boundaries and are widened to the provider minimum (Seedance 2.5:
4 s) instead of padding; ≥70 % of the segment -> level 6; trims that would cut dialogue are refused; an identical
failed strategy is refused. Each plan stores defect, footage replaced/preserved, rationale, references, continuity
states, exact ledger dialogue, audio requirements, provider duration, cost estimate, risks and retrieved lessons.

## 8. Targeted regeneration and local replacement
`pipeline.generate_repair()` = SOP check -> approval gate -> continuity gate (current brief) -> OD-011 cost notice
(stored) -> budget guard (reason `repair`, attempt/duplicate limits) -> provider -> **local splice** into a NEW
version. The Revana request (`revana/request.py`, categories `shot_repair`/`partial_repair`) contains only the interval's
shots and exact lines, the boundary states, boundary frames (first/last-frame mode, or reference images when
identity/product references are mandatory: never dropped), and a documented duration. Uncertain submissions are
held, never resubmitted. `replace.splice()` snaps cuts to the frame grid, conforms the replacement (never upscales,
refuses aspect changes), re-encodes once (x264 CRF 16, AAC 192k), never overwrites, records provenance in
`media_edits`, and measures preserved footage (SSIM vs original).

## 9. Re-inspection and bounded attempts
After every repair the new version is fully inspected. **succeeded** = original measured defects gone, nothing new
confirmed, both joins measure natural (visual SSIM jump, audio jump, word cut; a near-silent join cannot cut a word),
preserved SSIM ≥ 0.97, dialogue not a confirmed mismatch, nothing left for review. **unverified** = measurable checks
pass but visual/voice items or uncertain joins need a person. **failed** = otherwise, with a suggested change of
strategy. Max 20 failed attempts per defect set (`loop.MAX_ATTEMPTS`, OD-070), then `unresolved` and a report to the owner.

## 10. Context and resource management
Fingerprinted caching (no repeated analysis of unchanged media), frame batching, timestamp-indexed evidence folders
`projects/<id>/derived/inspection/seg-NN-vV-<sha12>/`, contact sheets for compact review, persistent records for
restart (`studio inspect runs`, `studio inspect report`), denser extraction only where needed.

## 11. Reference advertisement analysis (research only)
`studio inspect reference <file> --advertiser … --collection …` registers the owner-supplied file (existing ingest),
measures cuts/shot lengths/silence/loudness, transcribes locally (text kept in the internal run; research records get
timing and counts only), extracts frames around every cut + contact sheets, and adds measured, time-coded
observations. Inspection level rises only to what was done (`transcript_only`; `sampled_frames` only after
`studio inspect reference-confirm-frames`). No downloading; Meta access restrictions are never bypassed. Resilia:
see `knowledge/advertising/collections/resilia.md` for how the owner supplies authorized copies.

## 12. Who does what
| Automatic (code) | Claude / qc-reviewer (AI) | Owner only |
|---|---|---|
| all measurements, transcripts, comparisons, defects from measurements, QC outcome, plans, local edits, re-inspection | frame reviews (recorded as AI, frames listed), suspected visual defects, repair proposals | human reviews (`--kind human`), confirming by eye/ear, resolving defects, `studio approve` / `request-changes`, standing spending limits |

## 13. Status of each capability (2026-11-24)
| Capability | Status |
|---|---|
| Technical, audio, shot, frame layers | implemented; tested on local fixtures **and the real Phase 8 smoke video** |
| Local transcription + dialogue comparison | implemented; tested with simulated transcripts and **real Faster Whisper on offline-synthesized speech**; accuracy on real Everwell dialogue (music, character voices) not yet measured |
| AI visual review | implemented as evidence-bound records; real use: 7 categories on the smoke video (17 frames) |
| Speaker identity, voice consistency, emotion, lip-sync | **human only** (no verified local capability) |
| Product label/packaging comparison, face similarity | AI frames + owner; no automatic model installed |
| Local repairs, splice, join checks, re-inspection loop | implemented; tested with local media |
| Targeted Revana regeneration | request building + pipeline path implemented and tested with **simulated providers only**; awaiting live paid verification (needs owner standing limits) |
| FFmpeg whisper backend | placeholder (no model authorized) |
| Dashboard view | Phase 11 (the report service is ready for it) |
