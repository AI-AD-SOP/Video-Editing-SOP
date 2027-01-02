# Persistent learning: original design (Phase 3)

> **Superseded for current behaviour by `LEARNING_ENGINE.md` (Phase 4, implemented).** This file keeps the original
> Phase 3 design. Differences: lessons, defects and feedback now live in `state/studio.db`, not in Markdown/JSON
> folders. The statuses are proposed / under_evaluation / validated / approved / superseded / retired / rejected.
> Scopes add `preference` and `performance`, and `model` is called `generator`.

Source: SOP v2.0 Section 13 (and 12 for defects).

## Lesson scopes (never mixed)
| Scope | Applies to | Stored in |
|---|---|---|
| `universal` | every ad, every brand | `memory/universal-lessons.md` (+ `memory/lessons/` JSON in Phase 4) |
| `everwell` | Everwell preferences and brand rules | `knowledge/everwell/lessons/` |
| `project` | one advertisement only | `projects/<id>/lessons/` |
| `model` | a specific provider, model or version (e.g. a generator's habit) | `memory/model-specific/` |

**Promotion rule.** A correction starts as a `project` lesson (status `candidate`). It is promoted to a wider scope
only when **both** of these hold:
- it is validated by evidence in more than one context, or the owner explicitly says it applies more widely;
- the owner confirms the promotion.

One example never becomes a universal rule by default. A lesson that would change the SOP or a protected rule is a
**proposal** for owner review, never applied automatically.

## Defect record (`templates/project/defects/defect.json`)
`defect_id`, `project_id`, `segment_index`, `version_no`, `content_sha256`, `interval {start_tc, end_tc}`,
`shot_ids`, `line_ids`, `category` (QC category), `severity`, `observed_issue`, `intended_behaviour`,
`owner_feedback_verbatim`, `classification` (current_repair | reusable_preference | protected_rule_change | one_off),
`root_cause_hypothesis` (labelled hypothesis), `affected_neighbours`, `proposed_remedy`, `repair_level` (1-5),
`repair_result`, `validation_evidence[]`, `status` (open | repaired | accepted_by_owner | wont_fix).

## Lesson record (`templates/project/lessons/lesson.json`)
| Field | Content |
|---|---|
| `lesson_id`, `created_at` | identity |
| `source` | `{project_id, segment_index, version_no, content_sha256}` |
| `original_instructions_ref` | path or ID of the exact generation brief or plan version used |
| `output_evidence[]` | frames, timecodes, transcripts of the actual output |
| `owner_feedback_verbatim` | the owner's exact words, never rewritten |
| `defect_classification` | QC category + severity (+ defect_id) |
| `root_cause_hypothesis` | labelled as a hypothesis |
| `proposed_repair` / `actual_repair_result` | what was tried and what happened (failures are recorded too) |
| `validation_evidence[]` | proof that the fix worked (or didn't) |
| `scope` | universal / everwell / project / model (+ `model_ref` for model scope) |
| `prevention_strategy` | future preflight check, QC check, reference strategy, or automated test |
| `trigger` | when to retrieve it (e.g. "two-character dialogue shots", "product close-up") |
| `confidence` | low / medium / high |
| `status` | candidate → validated / rejected → superseded (with `superseded_by`) |
| `linked_rules`, `approval_history[]` | links to SOP requirement IDs and owner decisions |

Validation rules for Phase 4:
- `validated` requires non-empty `validation_evidence`.
- Scopes wider than `project` require an owner-confirmed `approval_history` entry.
- `owner_feedback_verbatim` is immutable.
- Model-scoped lessons record the model/version and a review date (stale assumptions are retired).

## Retrieval interface (Phase 4)
```
find_lessons(scope_filter, trigger_tags, project_id, model_ref) -> [validated lessons, ranked by authority/scope]
record_feedback(project_id, segment_index, version_no, owner_words, timecodes?) -> defect + candidate lesson
promote_lesson(lesson_id, new_scope, owner_confirmation) -> requires HumanConfirmation (same mechanism as approval)
```
Only `validated` lessons are retrieved for planning and generation. Candidates are shown to the owner, not
silently applied. Recurring defects should become explicit preflight/QC checks or automated tests.

## Metrics (Phase 4/14)
First-pass approval rate, repair rate, cost per accepted segment, script mismatches, continuity defects, time to
approval. All are computed from `state/studio.db`. Real ad performance only from owner-authorized campaign data.

## Owner-reported problems with the previous workflow
These are recorded as **candidate** Everwell lessons in `knowledge/everwell/lessons/known-generation-problems.md`,
each mapped to the mechanism intended to prevent it.
