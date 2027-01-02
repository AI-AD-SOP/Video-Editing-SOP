# Mega context framework

Source: SOP v2.0 Sections 06, 07, 10. Template: `templates/mega-context.template.md`.

## Three layers (never confuse them)
| Layer | File(s) | Purpose | Size |
|---|---|---|---|
| **1. Master mega context** | `projects/<id>/plan/mega-context.md` | Complete human-readable creative and logical blueprint of the **whole** ad | Unlimited; clarity over brevity, no contradictions or redundancy |
| **2. Structured production records** | `script/ledger.json`, `plan/shot-plan.json`, `assets/manifest.json`, `claims/register.json`, `continuity/observed/*.json`, plus state in `state/studio.db` | Machine-checkable truth used by validators and gates | As needed |
| **3. Focused generation prompt** | segment brief (`templates/segment-brief.template.md`), rendered to the provider's format | Only what **this** segment's generation needs | Within the **verified** provider limit; never silently truncated |

Rules:
- Layer 1 and layer 2 must agree. They share stable IDs (`L###`, `S##`, `SEG##`, `CHAR_*`, `WARD_*`, `LOC_*`, `PROP_*`,
  `AST_*`, `V_*`, `CLM###`). A disagreement is a blocker to reconcile, never something to resolve by guessing.
- The SOP's `script-map.json` is implemented **inside** `shot-plan.json` (each shot lists its line IDs, and each
  segment lists its shots). The validator derives the coverage report from it. This is the "equivalent tested
  schema" the SOP allows.
- The complete context stays available throughout production. Briefs are re-extracted from it for every
  generation or repair.
- Every change after production starts bumps `Context version` and `plan_version` and is logged in the version log.
  Earlier versions are never silently replaced.

## Section coverage
The 12 SOP sections are mandatory headings (`## 1.` … `## 12.`), checked by
`validate_mega_context()`. The topics requested by the owner map into them:

| Topic | Section |
|---|---|
| Master creative direction | 1.1 |
| Audience and advertising objectives | 1.2 |
| Full script analysis | 2.1 |
| Animation style bible | 3.1 |
| Character identity bible | 4.1 |
| Character personality and emotional development | 4.2 |
| Character appearance progression | 4.3 |
| Voice and audio consistency | 4.4, 9 |
| Chronological story timeline | 5.1 |
| Wardrobe and grooming timeline | 5.2 |
| Environment and location bible | 6.1 |
| Physical interactions and object permanence | 6.2, 8 (per shot) |
| Product appearance and packaging bible | 7.1 |
| Complete script-to-shot mapping | 11.1 (+ shot-plan.json) |
| Extremely detailed individual shot descriptions | 8 |
| Camera composition and movement | 8 (per shot) |
| Natural facial expressions and body language | 8 (per shot) |
| Audience engagement and visual pacing | 10 |
| Shot-to-shot continuity | 8 (boundary contract) |
| Segment-to-segment continuity | 11.2 |
| Exact beginning and ending states | 11.3, 8 |
| Generation restrictions | 8 (per shot), 12.3 |
| Quality-control requirements | 12.1 |

## Per-shot specification (SOP 07)
Each shot in `shot-plan.json` must contain the fields in `SHOT_SPEC` (`tools/studio/validation.py`):
- identity and placement,
- camera (incl. movement start/end and motivation),
- performance,
- audio (exact line text and speaker),
- timing,
- purpose / new information,
- boundary contract (first/last state, completed action, props, gaze, camera relationship, transition type,
  carry-forward, intentional changes with reasons, day-change cue, failure modes, pass/fail evidence),
- product,
- generation restrictions.

The prose in Section 8 explains intent so that a different session could reproduce the shot.

## Segment brief extraction (built in Phase 6: `studio plan compile`, see PLANNING_ENGINE.md §7)
For segment N the brief contains:
- the fixed rules,
- approved style and identity references (asset IDs),
- the exact ordered lines and speakers (speech separated from visual direction),
- ordered shot actions and camera,
- allowed state changes,
- the start contract derived from the **accepted observed ending of N-1**,
- the end contract,
- product requirements,
- model constraints.

It omits unrelated plot that could cause premature scenes. Internal timestamps are for planning only and must never
be rendered as captions or spoken. If the brief cannot fit the verified limit, restructure the brief or the plan and
document the compromise. **Never truncate.**

## What exists today
- The template and the deterministic validators (sections, version line, placeholders, shot/segment fields,
  cross-references).
- **Phase 6 (built):** the planning engine (`docs/production/PLANNING_ENGINE.md`).
  - Claude authors one structured plan (`plan/shot-plan.json`, schema 2).
  - The mega context Markdown, its index and the owner overview are **rendered from that plan**, stamped with its
    fingerprint and checked for staleness.
  - Segment briefs are compiled with essential vs supporting context and are never truncated.
- **Not built yet:**
  - Phase 7: the start contract taken from the accepted observed ending, and plan approval as a mandatory
    generation gate.
  - Phase 8: verified provider limits.
