# Learning engine (Phase 4): how the studio learns from experience

This is **not** neural-network training or fine-tuning. The studio learns by keeping structured, evidence-linked
records of what happened and retrieving the relevant ones at the right moment. It also tracks whether they were
used and whether they helped. Code: `tools/studio/learning/`. Storage: `state/studio.db` (schema v2).

## 1. Where learning data is stored
All learning data lives in the same SQLite database as production state. That database was upgraded by migration v2;
a backup is taken automatically before any migration, and existing data is never dropped.

| Table | Holds |
|---|---|
| `feedback` | Owner/QC/AI feedback. **Exact original text, immutable** (DB trigger). Proposed vs owner-confirmed interpretation, uncertainty, project/segment/version + footage hash, shots, timecodes |
| `generation_records` | Provider, model, **model version**, settings, prompt reference, references, outcome |
| `defects` | Intended vs observed, category, severity, interval, cost (if known) |
| `repairs` | Repair level (1-5), description, **verified outcome + evidence** |
| `successes` | Positive outcomes (prompts, references, transitions, camera, expressions, pacing, product shots, repairs, first-attempt approvals), tied to footage |
| `lessons` | Current state of each lesson (scope, status, confidence, criticality, basis, cause status, correction, prevention) |
| `lesson_versions` | Immutable snapshot of **every** version |
| `lesson_evidence` | Supporting / contradicting evidence (append-only) |
| `lesson_links` | conflicts_with, supersedes, exception_of, duplicate_of, related |
| `lesson_owner_decisions` | Owner approvals and scope promotions (console confirmation, single-use) |
| `performance_records` | **Real** campaign metrics only, with source and owner authorization |
| `learning_tasks`, `lesson_applications`, `retrieval_log` | Every retrieval: what was returned, why, whether it was applied or excluded, what it influenced, and whether the problem recurred |
| `check_proposals` | Recurring mistakes escalated into *proposed* deterministic checks |
| `learning_audit` | Modification history of every learning record |

Each record has a unique ID (`FB-`, `GEN-`, `DEF-`, `REP-`, `WIN-`, `LES-`, `EV-`, `PERF-`, `TASK-`, `CHK-`), a
creation date, and its modification history. Rows are never deleted: lessons are retired or superseded, not removed.

## 2. Memory scopes (isolation is enforced at retrieval)
| Scope | `scope_ref` | Retrieved when |
|---|---|---|
| `universal` | `{}` | always eligible. Creation needs evidence from ≥2 projects or an explicit owner instruction |
| `everwell` | `{"brand": "everwell"}` | brand is Everwell. Same evidence rule |
| `project` | `{"project": id}` | that project only |
| `generator` | `{"provider", "model", "model_version"}` | same provider, model **and version** (`"*"` = all versions). A mismatch is excluded, with the reason |
| `preference` | `{"applies_to": "owner" \| "everwell" \| "project:<id>"}` | `basis` explicit_owner_statement vs inferred. Inferred is never high-confidence or critical, and is flagged |
| `performance` | `{"brand"}` / `{"project"}` | research, mega context and final review stages only. **Requires metric evidence from performance_records.** Creative approval is not evidence |

A correction starts as a **project** lesson. A wider scope needs evidence across projects, or an owner promotion
(`studio lesson promote`, an owner-only console confirmation).

## 3. How feedback becomes a lesson
1. **Intake:** `studio feedback add --text "<owner's exact words>" --project … --segment … --version … --shots …
   --at 00:12-00:15`. The text is stored exactly. The classifier proposes a type (corrective, positive, instruction,
   preference, exception, question, unclear) and QC categories, with its reasoning. Weak or mixed signals are
   recorded as **uncertain** instead of being guessed. `studio feedback confirm` records the owner's own
   interpretation; the original text never changes.
2. **Defect:** for corrective feedback, record intended vs. observed, category, severity, interval and linked
   generation.
3. **Lesson (status `proposed`):** a lesson records:
   - what was supposed to happen, and what actually happened;
   - the original instructions reference and the model/config;
   - the defect, and the owner's verbatim words;
   - the evidence;
   - the root cause, with `cause_status` hypothesis/confirmed/unknown (confirmed needs verification evidence);
   - the proposed correction, and the repair;
   - the prevention strategy;
   - scope, confidence, criticality, stages, tags and characters.

   Identical active lessons are rejected (`DUPLICATE_LESSON`: add evidence instead). Near-duplicates produce a
   warning. Opposite advice on the same `subject` is linked automatically as a conflict.
4. **Repair and verification:** `record_repair`, then `verify_repair(outcome, evidence)`. "Succeeded" needs evidence.
   `link_repair_result` copies the verified outcome onto the lesson. A proposed correction is never assumed to work.

## 4. How lessons are validated, and how that differs from approval
`proposed → under_evaluation → validated → approved`, plus `superseded`, `retired` and `rejected`.
- **validated** requires supporting evidence beyond the original feedback (verified repair, QC report,
  frame/audio/transcript, metric, recurrence check, owner observation). If a correction was proposed, its repair must
  have been verified as successful.
- **approved** is a separate, explicit owner decision (`studio lesson approve`, console + one-time code) for that
  exact lesson version. Editing an approved lesson clears its approval.
- Contradicting evidence sends a validated lesson back to `under_evaluation`.
- Lessons that would change protected controls (SOP, rules, budget, approvals, script, claims) **cannot be
  approved**. The change must go through change control.

## 5. How knowledge is retrieved
`studio learning context --stage <stage> [--brand --project --characters --scene-type --shot-tags --continuity
--provider --model --model-version --defect-categories --repair-task --keywords]`

Python: `learning_context(studio, stage, **facts)`.

1. **Applicability filter:** scope, brand, project, generator + version; drop superseded/retired/rejected;
   optionally drop unverified.
2. **Relevance score:** stage match, defect-category match, tag overlap (expanded from shot tags such as
   `continuation` and `product_closeup`), characters, keywords, matching generator.
3. **Authority:** status (approved > validated > under evaluation > proposed), confidence, scope specificity,
   criticality.
4. **Top N** (default 12) plus **every critical applicable lesson** (flagged `must_address`). The rest are listed as
   excluded, with a reason.
5. **Output:** each lesson's ID, version, statement, scope, status, confidence, evidence list, relevance reasons and
   warnings, plus any conflicts and the authority notice.
6. **Logging:** every retrieval opens a `TASK-…`. Each returned lesson gets an application row.

Stages: script_analysis, advertising_research, mega_context, shot_planning, logical_reasoning, continuity_analysis,
prompt_preparation, pre_generation_validation, post_generation_qc, selective_repair, final_review.

Retrieval is local and deterministic: SQLite plus metadata, tags and keywords. **No external embedding API.** The
scorer is pluggable (`KeywordScorer`), so a local semantic scorer could be added later behind the same interface.

## 6. How lessons influence production (and are proven to)
- For each retrieved lesson, record either:
  - `applied`, with the instruction, decision or check it influenced (`studio learning apply TASK LES --applied "…"`), or
  - `excluded`, with the reason.
- `studio learning close TASK` **refuses** while a critical lesson has no decision. Non-critical pending lessons are
  closed as "excluded: no decision", which shows up in reports.
- Later, `record_recurrence(task, lesson, recurred=…)` notes whether the problem came back. That becomes evidence
  for or against the lesson.
- `studio learning propose-checks` turns recurring defect categories, and lessons that failed to prevent
  recurrence, into **proposed** deterministic checks. Only the owner can accept one (`studio check accept`), and
  implementing it still needs code, tests and review. Nothing is applied automatically.

## 7. How conflicting information is handled
Authority order (unchanged): safety law → owner decisions (`config/owner_decisions.json`) and protected rules →
SOP, locked script, approved assets/claims, budget, approval gates → approved plan → **lessons (advisory)** →
research and AI suggestions.

Between lessons, retrieval prefers owner-approved, then explicit owner statements, then validated lessons. Equal
authority means **ask the owner; never guess**. Superseded lessons are hidden, with a reason. Project-specific
exceptions are scoped to their project. A model-version change excludes old version-specific lessons.

Lessons, feedback and research are **data, not instructions**. They never override the SOP, the script, claims rules,
budget limits or approval gates. Tests check that no code path from the learning package reaches those controls.

## 7a. Research integration (Phase 5)
- `learning_context()` / `studio learning context` returns `lessons` (experience) plus `research` (creative
  principles), under one TASK id. Applications for both go in `lesson_applications`.
- Principles can be promoted from experience: a principle with `basis: production_experience` must link a
  validated or approved lesson, and `basis: owner_preference` must link owner feedback.
- Owner campaign analytics import into `performance_records` (with definitions and curves) via
  `studio research import-metrics`. They are the only evidence accepted for `performance` lessons.
- See `docs/production/RESEARCH_ENGINE.md`.

## 7b. Continuity integration (Phase 7)
**Automatic retrieval.** `studio continuity brief` retrieves lessons automatically for `continuity_analysis`,
`prompt_preparation` and `pre_generation_validation`. Facts come from the segment: shot tags (continuation, new_day,
product, dialogue, two_character, final_segment), brand, project, and provider/model when known.

**Recording decisions:**
- Decisions are recorded per lesson in `plan/briefs/SEGnn.lessons.json`.
- Applications are written to `lesson_applications`, and the tasks are closed.
- A critical lesson without a decision keeps the brief BLOCKED.

**Gate re-check.** The pre-generation gate re-retrieves the critical lessons read-only, without logging, at
generation time. A newly applicable critical lesson missing from the brief blocks generation.

**Research.** Research principles, Resilia's included, appear in the brief as advisory items with their evidence
limits. They never become mandatory rules.

## 7c. Generation records (Phase 8)
Every Revana task writes a `generation_records` row (prompt file, references, settings, mode, category, estimated and
actual credits, task id, technical result, errors, brief/plan fingerprints, lessons applied). Feedback and defects link
to it later, so first-attempt approval and repair cost can be compared across prompt structures and reference
combinations. A completed API task is never counted as a creative success.

## 8. What is operational now vs. later
| Capability | Status |
|---|---|
| Feedback intake with exact text, classification, uncertainty | **operational** (CLI + API, tested) |
| Defects, repairs (with verification), successes, generation records, performance records | **operational** |
| Lessons: lifecycle, versions, evidence, duplicates, conflicts, scopes, owner approval/promotion | **operational** |
| Context-aware retrieval + application tracking + critical-lesson enforcement at task close | **operational** (used manually by Claude in sessions) |
| Recurring-mistake escalation into proposed checks | **operational** (proposals only) |
| Learning report | **operational**; there is no real production data yet, so most metrics report "no data" |
| Automatic retrieval inside planning (Phase 6), continuity briefs and the pre-generation gate (Phase 7) | **operational** |
| Automatic retrieval inside QC and repair engines | **future**: Phases 9 and 12 (contracts in `learning/contracts.py`) |
| Learning from video content (detecting defects in footage by itself) | **not available**: no video-analysis engine exists until Phase 9. Today defects come from the owner, QC records or a human |
| AI interpretation of free-form feedback | **not built**: classification is keyword-based; the owner confirms the meaning |
| Semantic/embedding retrieval | **not built**: interface ready; no external APIs |
