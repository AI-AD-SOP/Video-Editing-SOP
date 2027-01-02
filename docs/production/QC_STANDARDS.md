# Quality-control standards

Source: SOP v2.0 Sections 08, 11, 12, 14. Code: `tools/studio/qc.py` (report validation and computed outcome).
**Phase 9:** reports are now built from inspection evidence by `tools/studio/inspection/qcbuild.py`
(`studio inspect qc`); see `docs/production/INSPECTION_ENGINE.md`. The statuses and computed outcome below are unchanged.

## Statuses (per check)
| Status | Meaning | Counts as pass? |
|---|---|---|
| PASS | Inspected; meets the requirement. **Evidence required.** | yes |
| FAIL | Inspected; does not meet it. **Severity and evidence required.** | no |
| NOT_APPLICABLE | Doesn't apply to this version. **Reason required** in notes. | neutral |
| UNVERIFIED | Not inspected or could not be inspected. | **never** |
| REQUIRES_HUMAN_INSPECTION | The reviewer can't decide; the owner must look or listen. | goes to the owner with a list, never silently passed |

## Severity (SOP 11)
- **BLOCKER:** script mismatch, wrong identity, major continuity break, misleading claim, incorrect material
  product detail, corrupted footage, missing mandatory inspection.
- **MAJOR:** visibly distracting artifacts, inconsistent voice/style, awkward transitions, materially poor pacing.
- **MINOR:** a limited polish issue that doesn't undermine meaning, quality or continuity.

## Computed outcome (enforced)
- **repair_required:** any BLOCKER/MAJOR FAIL, or **any** `claim_accuracy` FAIL (compliance can't be waived).
  Sets the segment to CHANGES_REQUESTED.
- **incomplete:** a required category is missing or UNVERIFIED. The segment stays in QC_IN_PROGRESS and the
  next segment stays locked.
- **ready_for_owner:** everything else. Sets AWAITING_APPROVAL; MINOR issues and human-inspection items are listed
  for the owner. **This is not approval.**

A report that declares `overall: PASS` while checks say otherwise is rejected (`UNVERIFIED_MARKED_PASSED`).
A report made for different footage (hash mismatch) is rejected.

## Report format
```json
{"schema_version": 1, "content_sha256": "<hash of the exact version>",
 "reviewer": {"type": "deterministic|ai|human", "id": "..."},
 "checks": [{"check_id": "QC-...", "category": "<one of the 18>", "status": "PASS|FAIL|...",
             "severity": "BLOCKER|MAJOR|MINOR (FAIL only)", "method": "deterministic|ai_judgment|human",
             "evidence": [{"type": "frame|audio|transcript|ffprobe|...", "ref": "...", "timecode": "..."}],
             "notes": "..."}]}
```
Template: `templates/project/qc/qc-report.json`.

## Post-generation checklist (18 required categories)
| Category | What to verify (evidence) | Method |
|---|---|---|
| `script_adherence` | Exact words, order, speaker; no added, omitted or repeated phrases; no cut-off speech (time-aligned transcript plus listening; ASR uncertainty goes to human) | deterministic + human |
| `character_consistency` | Identity vs. approved sheet at shot starts, middles, ends and around cuts | ai_judgment + human |
| `voice_consistency` | Each voice matches its bible entry and earlier accepted segments | ai_judgment + human |
| `facial_expressions` | Natural, appropriate expressions and micro-expressions; no frozen or uncanny faces | ai_judgment |
| `physical_realism` | Hands, bodies, objects, motion plausible; no deformation | ai_judgment |
| `wardrobe` | Matches plan and observed continuity; no unexplained changes | ai_judgment |
| `chronology` | Time of day, day changes and cause/effect are consistent with the timeline | ai_judgment |
| `product_appearance` | Label not distorted or mirrored; correct geometry, colours, typography; legible when intended | ai_judgment + human |
| `animation_style` | Matches the style bible; no style or colour drift | ai_judgment |
| `camera_continuity` | Screen direction, axis, motivated movement; no teleports or unexplained zooms | ai_judgment |
| `audience_engagement` | Hook, readability, purposeful motion, no boredom or repetitive framing | ai_judgment + human |
| `shot_pacing` | Beats have time to land; no needless silence; no crammed dialogue | ai_judgment |
| `audio_sync` | Lip sync for visible speakers; ambience continuity; no clipping or distortion | deterministic + ai_judgment |
| `visual_artifacts` | No captions, subtitles, unintended text, watermarks, fabricated logos, flicker, black or frozen frames | deterministic + ai_judgment |
| `technical_properties` | FFprobe: decodable, duration, 480p dimensions, aspect ratio, frame rate/timebase, audio stream, start/end integrity, abnormal silence | deterministic |
| `segment_transitions` | Combined preview of accepted N-1 ending plus N beginning: picture and sound across the join | ai_judgment + human |
| `repair_boundaries` | For repaired versions: both splice joins, unchanged ranges identical to the previous version (NOT_APPLICABLE with reason if no repair) | deterministic + ai_judgment |
| `claim_accuracy` | No misleading implied benefit, false product representation or unsupported health outcome (**unwaivable**) | ai_judgment + human |

Coverage honesty: state what was sampled (e.g. "frames every 0.5 s plus every cut ±3 frames"). Never imply every frame
was semantically reviewed if it was only sampled. Partial inspection is not proof of full quality.

## Pre-generation checklist (preflight)
Deterministic (`studio validate`; blocks on BLOCKER/MAJOR):
- SOP verified
- project settings known (aspect ratio, resolution)
- assets approved, permitted, hash-current; derived assets from approved parents
- ledger locked, ordered, unambiguous, speakers present, claims registered
- claims all `approved_substantiated`
- mega context has 12 sections, a version line and no placeholders
- shot fields complete; IDs unique and linked
- script coverage exact (once, in order, exact text, correct speaker)
- shot duration ≥ speech estimate
- segments ordered, final segment last and not padded, ≤ target and ≤ verified provider limit, ending on a
  completed action
- wardrobe, prop and day logic (see REASONING_STANDARDS)
- continuity transition vs. the accepted observed ending (from segment 2)

Judgment (independent review pass, recorded separately):
- contradictions in the mega context
- motivation of changes
- camera coherence
- emotional logic
- engagement and pacing
- product legibility
- claim implications

## Repair boundaries (SOP 12)
Repair hierarchy, least destructive first:
1. Non-generative local fix (clean tail trim, duplicate frame, permitted audio levelling).
2. Faithful asset composite for an isolated product error.
3. Targeted regeneration of the smallest complete shot or interval, with handles and boundary references.
4. A larger coherent sequence, only if continuity, audio coupling or model limits require it.
5. Full segment regeneration, only if localized repair is demonstrably unsuitable and the budget/approval policy
   allows it.

Never hide a line, distort timing, imply a false claim or leave a visible splice. A crossfade is not a universal fix.
Re-run applicable checks on the **new candidate**, not just the repair clip.

## Final QA (whole export, Phase 12)
- script coverage and order, final line/CTA, actual duration
- no repeated or missing shots; no black frames or unwanted silence
- voice and audio continuity; every join and every repair boundary
- character progression, wardrobe and time logic, style
- product fidelity, compliance
- decodability, dimensions, no unwanted on-screen text
- compared against the approved sources

Unclear items: REQUIRES_HUMAN_INSPECTION.
