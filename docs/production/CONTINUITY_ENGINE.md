# Continuity and logical reasoning engine (Phase 7)

**Code:** `tools/studio/continuity/` (services) and `tools/studio/cli_continuity.py` (commands).
**Workflow skill:** `.claude/skills/continuity/SKILL.md`. **Independent critic agent:** `.claude/agents/continuity-reviewer.md`.

**Purpose.** Prevent avoidable generation mistakes before credits are spent, and make every segment start from what
the previous approved footage **actually** shows, not from what was planned.

## 1. Where continuity information lives
| What | Where | Written by |
|---|---|---|
| Plan (intended + planned states, contracts' source) | `projects/<p>/plan/shot-plan.json` | Claude (creative-director) |
| Explicit instruction scopes | `plan["instructions"]` | Claude |
| Fallback splits | `plan.segments[].fallback_splits` | Claude |
| Observations of footage (opening + ending state, evidence) | DB `continuity_observations` (append-only) | Claude / inspectors |
| Owner acceptance of an observation + its plan adjustments | DB `observation_acceptances` | **owner** (`studio continuity accept`) |
| Asset approvals (hash-bound) | DB `asset_approvals` | **owner** (`studio asset approve`) |
| Creative plan approval (plan + assets + script ledger + settings) | DB `plan_approvals` | **owner** (`studio plan approve`) |
| Production readiness (OD-012 default; replaces the owner plan approval) | DB `plan_readiness_decisions` | Claude (`studio plan ready`), automated validation |
| Compiled continuity briefs + their sources | DB `generation_briefs`, `plan/briefs/SEGnn.continuity.json/.md` | `studio continuity brief` |
| Lesson decisions for a brief | `plan/briefs/SEGnn.lessons.json` | Claude |
| Subjective continuity reviews | DB `continuity_reviews`, `reviews/continuity-*.json` | continuity-reviewer agent |
| Gate runs (audit) | DB `gate_runs` (append-only) | the pipeline |
| Observation drafts, extracted frames, previews | `continuity/observed/`, `derived/continuity/`, `derived/previews/` | commands |

Rebuild everything after a restart with `studio continuity status <project>`. It ends with the next authorized action.

## 2. State layers (kept separate)
1. **Intended:** creative intent (character development, chronology, intentional changes).
2. **Planned shot:** world state at the start and end of each shot (`model.plan_timeline`). It carries off-screen
   characters and props forward and tracks who holds what (and the hand, when the plan states it).
3. **Planned segment:** world state at each segment's start and end (`model.segment_states`).
4. **Observed:** evidence-backed values from footage (`observations.py`).
5. **Human-confirmed:** observed values with method `human_confirmation`, plus the owner's acceptance.
6. **Unknown:** `"unknown"` is a status, never a pass. A draft observation starts with *every* field unknown.
7. **Intentional changes:** `boundary.intentional_changes` (with reasons) and the transition `may_change` list.

**Persistent IDs:**
- characters `CHAR_*`;
- environments `LOC_*`;
- props `*` (registry in `plan.props`);
- products (asset IDs plus the product prop);
- wardrobe states `WARD_*`;
- voices `V_*`;
- dialogue lines `L0nn`.

**Character identity** (face shape, structure, hairline, hair, eyes, eyebrows, nose, mouth, features, skin,
proportions, relative height, references, voice) is permanent. Variable traits (clothing, grooming, facial-hair
state, posture, expression, emotion, confidence, behaviour, position) may change only with a narrative reason. A
change attributed to the product is blocked.

## 3. Transition contracts and classification
`contracts.build_contracts()` creates one contract per consecutive shot pair. Boundary types: `shot`, `segment` and
`fallback_split`.

Each contract covers:
- classification;
- story-time and location relationship;
- characters continuing, entering and leaving;
- required ending and opening states;
- completed and pending actions;
- the dialogue boundary;
- camera, screen direction and eyelines;
- props;
- wardrobe;
- lighting;
- audio;
- required references;
- must-match and may-change lists;
- intentional changes with reasons;
- failure modes;
- the required checks and the judgment checks.

**Classes:** same_scene_continuation, motivated_angle_change, reaction_cut, cut_on_action, insert,
intentional_audio_bridge, new_scene, new_location, new_story_day, time_compression, montage, flashback.

**The class decides the checks** (`contracts.CHECKS`):
- **Same-moment classes** (continuation, angle change, reaction cut, cut-on-action, insert, audio bridge) require
  the same time, place, outfit, grooming, light and ambience, carried props and consistent screen sides.
- **A new scene the same day** may change place, but an outfit change needs a reason.
- **A new day** may change wardrobe, light and place.
- **A flashback** may go back in time.

A "same moment" cut whose shots sit in different locations, *without* a planned location change, is reported as a
location jump rather than silently reclassified.

**Completeness.** Segment boundaries and fallback splits need all of:
- required ending and opening states;
- must-match and may-change lists;
- no line split across the cut;
- no unfinished action crossing it;
- references;
- a completed action.

A fallback split that is only mentioned in prose is rejected (`FALLBACK_SPLIT_UNSTRUCTURED`).

## 4. Detecting logical inconsistencies
**Deterministic** (`reasoning.check_plan`, `studio continuity check`):
- **Time:** wardrobe or time-of-day changes inside one moment (night→day mid-conversation); time reversal without a
  flashback.
- **Place and position:** location jumps; position jumps; screen-direction reversal without a declared axis change.
- **Props:** a prop disappearing, duplicated, or transferred without a hand-over.
- **Lighting and audio:** lighting shifts; ambience jumps.
- **Dialogue:** missing, repeated or reordered lines; a line split across a cut; an unfinished action crossing a
  boundary.
- **Cause and effect:** violations of declared events (`requires_events` / `events_completed`).
- **Product:** the product appearing before its introduction.
- **Identity:** a permanent identity change (`identity:` field).
- **Claims and audio:** a change attributed to the product; unauthorized music; an undefined voice.

**Subjective** (continuity-reviewer agent, owner; Phase 9 multimodal later):
- eyeline match;
- movement direction;
- spatial coherence from a new angle;
- light direction and shadow side;
- naturalness of reactions;
- ambience smoothness.

These are listed in each contract's `judgment_checks`. **Deterministic checks compare recorded states. They never
prove that real footage obeys physics.**

## 5. Discrepancy classes (`discrepancy.py`)
| Class | Meaning |
|---|---|
| blocking | stop |
| requires_repair | fix the footage or the plan |
| requires_plan_adjustment | the next opening must adopt the actual footage |
| requires_human_inspection | must-match but unverified |
| unknown | not inspected and not decisive here |
| minor_acceptable | small variation that does no harm |
| intentional_change | documented narrative change |
| not_applicable | does not apply to this transition |

Every discrepancy carries the reason for its class. These floors can never be softened by judgment:
- Script, claims, approval and product-accuracy problems are always `blocking`.
- Identity drift is at least `requires_repair`.

## 6. Observations of approved footage
**Process:**
1. `studio continuity draft-observation <p> N --extract-frame` writes a draft with every field `unknown`, plus a
   separate `planned_reference` for the inspector. The frame is extracted with FFmpeg and its hash recorded.
2. The inspector fills **only** what was inspected. Each value records `{value, status: observed|inferred|assumed_from_plan,
   method, evidence[], confidence}`.
3. `studio continuity observe` stores the record (append-only), bound to the registered footage hash.

**Methods:**
- human_confirmation, technical_media_inspection, frame_inspection, sampled_frame_inspection;
- temporal_video_analysis, audio_analysis, speech_transcription;
- ai_interpretation, synthetic_test.

**Evidence rules:**
- Known values need evidence.
- `assumed_from_plan` never counts as verified.
- An AI interpretation alone never verifies a must-match property.
- `synthetic_test` evidence is refused in the real studio.

**`assess()` compares an observation twice:**
- **(A) With its own plan.** It looks for defects: dialogue boundary, interrupted line, identity, wardrobe, product
  accuracy, location.
- **(B) With the next segment's planned opening,** using the boundary's class. Where the actual ending differs from
  the planned ending and the next segment continues the moment, it proposes a **plan adjustment** (adopt the actual
  position, posture, held object or screen side). Planned differences across the cut are not re-flagged.

**Owner acceptance.** `studio continuity accept` (owner only) binds the observation sha **and** the exact adjustments.
Acceptance is refused when the footage has blocking or repair defects or uninspected must-match properties: approved
footage never silently propagates a serious mistake. If the plan changes so that the implied adjustments differ, the
acceptance stops counting.

**Phase 9 interface.** `observations.ObservationSource.inspect(footage, draft)` returns the draft with only the
inspected fields filled. `SyntheticObservationSource` is for tests and the demo only.

## 7. The mandatory pre-generation gate (`gate.py`)
`studio.pipeline.generate_segment()` runs, in order:
1. SOP verification.
2. The Phase 2 approval gate (previous segments validly approved; approved footage protected).
3. **The continuity gate** (`assert_ready`).
4. The budget guard.
5. The provider.

The gate's 18 checks:
1. SOP integrity.
2. Project records (a synthetic project is refused in the real studio).
3. Script integrity (original file, manifest and ledger fingerprints).
4. The current plan version.
5. The owner's plan approval (bound to plan, assets, ledger and settings).
6. Owner asset approvals for every character sheet and product image the segment uses.
7. Preflight (production blockers included).
8. Claims affecting the segment's lines.
9. Previous approvals.
10. The accepted, current observation of segment N-1 (not applicable to segment 1).
11. Opening compatibility (no stopping discrepancies; every adjustment accepted).
12. Complete incoming and fallback contracts.
13. Planned continuity for the segment.
14. Lessons (every currently applicable critical lesson decided in the brief).
15. The brief is current: the request carries `params.brief_sha256` of the latest brief, and its recorded sources
    are unchanged.
16. References (essential ones selected, approved and within limits).
17. Verified provider capabilities. Unknown until Phase 8, so production stays blocked.
18. Budget, deferred to the unchanged budget guard.

**Logging.** Every run is logged in `gate_runs`. A failure raises `GateBlocked("PRE_GENERATION_GATE")` before any
reservation or dispatch.

**Dry runs.** `studio continuity ready <p> N` runs the gate without generating.

**Reference assets.** Profile `reference_asset` checks only SOP, records, script and budget. This lets the first
character sheet be **generated** before anything is approved, which avoids a circular dependency. That entry point
arrives with the image provider in Phase 8.

## 8. Approvals (owner only, existing console confirmation)
**Order:**
1. Generate the reference assets (they still pass the budget guard).
2. `studio asset approve <p> <ASSET_ID>`, after looking at the file. This binds the file's SHA-256.
3. `studio plan approve <p>`, which binds the plan, asset fingerprint, script ledger and project settings with
   approved exceptions.

**Invalidation.** Any change to a bound item makes the approval stale, and the gate refuses. A manifest file that
says "approved" without a DB record does **not** count (`MANIFEST_APPROVAL_UNBACKED`). Claude never runs these
commands.

## 9. Reference selection (`references.py`)
Selection is driven by:
- the characters visible (character sheets, essential);
- current wardrobe and environment references (optional);
- product visibility and handling (product images, essential);
- the incoming transition class (an accepted ending frame only for same-moment continuations; never the whole
  previous segment);
- voice samples;
- lessons about references.

Reference types are **conceptual**; Phase 8 maps them to verified Revana parameters. Provider limits (simulated or
verified) can drop optional references, recorded with a reason. They can never drop essential ones: that blocks.

## 10. Continuity-aware briefs (`brief.py`)
`studio continuity brief <p> N` builds on the Phase 6 brief.

**What it adds:**
- the **actual** previous ending (observed values with method and confidence);
- the required opening, with accepted adjustments marked;
- the incoming, outgoing and internal contracts;
- scoped instructions;
- references;
- lessons with decisions;
- research principles (advisory, with their limits);
- risks;
- prohibited inconsistencies;
- the governing mega-context sections.

**Sources and staleness.** The sources recorded with each brief are: plan, ledger, assets, settings, approvals,
previous approved version, observation, adjustments, knowledge context, lesson decisions and provider profile.
`brief_freshness()` refuses a stale brief.

**Authority.** Previous footage never overrides the script, identity, product, claims or approved creative decisions.
Adjustments may only change state carried across the cut.

**Lessons.** Retrieval is mandatory: `continuity_analysis`, `prompt_preparation` and `pre_generation_validation`,
with shot tags derived from the segment. Every critical lesson needs a decision in `SEGnn.lessons.json`. Resilia and
other research principles are listed as advisory, with their limits kept.

## 11. Transition previews (`preview.py`)
`studio continuity preview <p> N` joins the last part of segment N-1 and the first part of N into
`derived/previews/…mp4`, with a manifest.

**How it builds the preview:**
- It uses a **direct cut**: no crossfade and no added transition.
- The windows default to the last and first planned shot durations, clamped to 1.5–5 s; set them with
  `--tail` / `--head`.
- Originals are read only, with their hashes verified before and after.
- It never overwrites an earlier preview.

**What it is for.** The preview is a review aid for the owner, and for the Phase 9 multimodal reviewer later. It does
not judge continuity.

## 12. Revisions and downstream continuity (`revisions.py`)
`studio continuity impact <p> N` lists, for each later segment, what it needs. The possible items are:
- an updated observation;
- a revised transition check;
- a revised brief;
- owner revalidation of existing footage;
- renewed approval of the transition;
- a targeted repair;
- "no additional visual changes".

Nothing is regenerated automatically (OD-007).

`studio continuity stale <p>` lists:
- observations of superseded footage;
- stale briefs;
- stale plan or asset approvals;
- segment approvals awaiting revalidation.

Approved footage files stay protected: read-only, hash-bound, never overwritten.

## 13. Commands
```
studio continuity register-segments | status | state [--layer planned|observed|intended|entities] | contracts [--brief]
                  check | draft-observation N [--extract-frame] | observe --file | discrepancies OBS-…
                  accept OBS-… (OWNER) | brief N | references N | preview N | stale | impact N | ready N | review-record
studio asset status | approve <ASSET_ID> (OWNER) | reject <ASSET_ID> (OWNER)
```

## 13b. Phase 8 additions
- **Review findings gate.** The gate requires an independent continuity review of the CURRENT plan fingerprint, with
  no unresolved MAJOR/BLOCKER findings (`continuity/reviews.py`).
  - The owner may resolve non-protected findings (accepted_risk / not_applicable, with a reason).
  - Script, claims, product and safety findings must be fixed and reviewed again.
- **Claim clearance.** Claims on a segment's lines need owner-confirmed clearance bound to the evidence, the
  authorization and the script version (`claims_clearance.py`).
- **Reference selection.** It now chooses between the ending frame, a short excerpt of the previous approved footage
  (for motion continuity) and the whole previous segment (only on explicit request with a reason). It respects
  per-media limits and records billing impact.

## 14. Enforcement boundaries (honest)
- **Single entry point.** The gate sits inside the only generation entry point (`generate_segment`). A static test
  checks that nothing else in `tools/` calls a provider.
- **Strong but not tamper-proof.** As in earlier phases, a local program with write access to the project folder can
  edit files or the database. Hash binding detects changed files; it does not make them impossible to change.
- **Manifest approval field.** The `approval_status` field in the manifest is a convenience copy. Owner records in
  the database are authoritative.
- **No real footage yet.** No real footage has been inspected. The demo uses synthetic observations and local
  test-pattern clips.
- **Wording-based checks.** Some checks rely on wording patterns, for example the product-attributed change and the
  left/right screen sides. They can over- or under-flag, so the reviewer and the owner remain essential.
- **Provider and audio verification.** Provider capabilities, voice similarity and audio verification stay unknown
  until Phases 8 and 9.
