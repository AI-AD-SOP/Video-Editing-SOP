> **OD-012 (2026-11-24):** the owner no longer approves the plan. `studio plan ready <p>` records an internal,
> hash-bound production-readiness decision after validation and reviews pass. `studio plan approve` remains optional.

# Planning engine (Phase 6): from locked script to mega context and segment briefs

Code: `tools/studio/planning/`. CLI: `studio plan …`. Workflow skill: `.claude/skills/mega-context/SKILL.md`.
Agents: `creative-director` (the single plan author) and `plan-reviewer` (independent critic, passes B–G).

The planning engine **plans**. It never generates, never approves, and never connects to Revana or OpenAI.
Its output is a structured plan the owner approves (`studio plan approve`, OWNER ONLY). Phase 7 will make that
approval a mandatory gate before generation.

## 1. Layers of truth
| Layer | File | Who writes it |
|---|---|---|
| Original script (immutable) | `inputs/<script>` (read-only, sha256) | owner supplies; intake copies |
| Script ledger | `script/ledger.json` (persistent line IDs `L001…`, speakers, kinds) | `studio plan ingest-script` (deterministic) |
| Assets | `assets/manifest.json` (asset_id, sha256, type, role, approval, permission) | `studio plan register-asset`; approval = owner |
| Retrieved knowledge | `plan/knowledge-context.json` | `studio plan knowledge` |
| **Authoritative plan** | `plan/shot-plan.json` (schema 2) | Claude (`creative-director`) |
| Rendered mega context | `plan/mega-context.md` + `mega-context.index.json` | `studio plan render` (generated; never hand-edited) |
| Owner overview | `plan/creative-overview.md` | `studio plan render` |
| Segment briefs | `plan/briefs/SEGnn.json` / `.md` | `studio plan compile` |
| Reviews | `reviews/*.json` + `plan_reviews` table | `plan-reviewer` agent; recorded via CLI |
| Versions, stages, approvals | `plan_versions`, `planning_stages`, `plan_approvals` (append-only) | CLI |

Rendered files carry `plan_sha256:`. If the plan changes, validation reports `RENDERED_CONTEXT_STALE` until they are
re-rendered. The mega context is never edited by hand: it is regenerated from the plan.

## 2. Information status
Every bible fact is one of `supplied`, `approved`, `observed`, `creative_decision` or `unknown`.
- Style may be `observed` only if a style reference is registered. That reference is **style-only**: it never
  supplies characters, story or product.
- Product details stay `unknown` until an approved product reference has been inspected.

## 3. Script format (parser)
```
[Stage direction]                  -> stage_direction (scene_cue if it starts with SCENE / INT. / EXT.)
SPEAKER: words                     -> spoken, on-screen
SPEAKER (V.O.): words / NARRATOR:  -> narration
SPEAKER (O.S.): words              -> spoken, off-screen
SPEAKER: (softly) words            -> delivery note stored separately, never spoken
ALT HOOK A - SPEAKER: words        -> variant; BLOCKS until the owner selects one (--variant A)
```
- Unrecognised lines become ambiguities.
- Ambiguities and unselected variants block planning. Ask the owner.

## 4. Plan schema 2 (top-level sections)
- **`script_interpretation`:** per-line meaning, intent, delivery, subtext and visual opportunity; turning points,
  claims flags and ambiguities.
- **`creative_direction`:** logline, experience, tone, message and key decisions.
- **Style bible:** `style_bible`. 9:16 and 480p by default (OD-001/002). Observed vs recommended.
- **Character bible:** `characters` and `wardrobe`, plus `development` (variable states by scene, each with a reason).
  A change is never product-attributed.
- **Chronology:** `chronology` (story days and time jumps vs runtime).
- **Environment and product bibles:** `environments`, `props` and `product`.
- **Audio bible:** `audio_bible` and `voices`. The speech rate is provisional.
- **`scenes`, `shots`:** extends the Phase 3 SHOT_SPEC with performance detail, environment, rationale,
  engagement, generation guidance, research/lessons, and `state_in` / `state_out`.
- **`segments`:** ~30 s single-request units (25-30 s, OD-082; only the final one may be shorter: `SEGMENT_UNDER_TARGET`). The final segment is never padded. Per-shot generation must be justified.
- **`transitions`:** one for every consecutive shot pair. Segment boundaries need `must_match` and `may_change`.
  The shot-level `boundary.transition_to_next` uses the Phase 3 vocabulary and must agree with the transition kind.
- **`knowledge_applications`:** every cited lesson or principle, applied or excluded, with a reason.
- **`risks`, `open_questions`:** what the owner must decide.

## 5. Validation (pass A, deterministic)
`studio plan validate <project> [--record]` runs the Phase 3 preflight plus the planning checks:
- script coverage and verbatim text;
- schema fields;
- scene/shot/segment links;
- wardrobe and props;
- state continuity within a scene;
- chronology;
- transitions and boundary completeness;
- generation-unit justification;
- invented product details;
- unsupported visual claims;
- knowledge attribution and must-address items;
- stale renders.

Issue codes prefixed `PRODUCTION_` block **production only**, not plan approval. Examples: no style reference; a
placeholder product image.

## 6. Independent critique (passes B–G)
| Pass | Focus |
|---|---|
| A | deterministic validation (above) |
| B | performance and story |
| C | cinematography |
| D | engagement and pacing |
| E | continuity |
| F | generation feasibility and briefs |
| G | claims and compliance |

- The `plan-reviewer` agent did not write the plan.
- Only BLOCKER/MAJOR findings make a pass "issues"; "pass" is never approval.
- Refinement is bounded: at most 3 review iterations. After that, remaining questions go to the owner.

## 6b. Instruction scopes and fallback splits (Phase 7)
**Scopes.** Every rule lives at its true scope in `plan["instructions"]`:
`{"instruction_id", "scope": universal|brand|project|character|environment|scene|segment|shot|transition, "target",
"kind": critical|prohibited, "source", "text", "overrides"?, "reason"?}`.

- **Inheritance.** A shot receives every instruction whose scope applies to it.
- **No promotion.** Repeating a rule in every shot no longer promotes it; a segment rule needs ONE segment-scoped
  instruction.
- **Overrides.** An override must be narrower than the rule it replaces, give a reason, and apply only where it
  targets. A mandatory rule (sources sop, owner_decision, safety, claims) can never be overridden: that is a BLOCKER.
- **Added automatically:** universal SOP and claims rules, plus rules derived from the bibles (product prohibitions,
  style, character identity, environment continuity).

**Fallback splits.** A fallback split lives only in `segments[].fallback_splits`. Its transition needs a complete
continuity contract, otherwise `FALLBACK_SPLIT_INCOMPLETE` is raised. A split described only in prose raises
`FALLBACK_SPLIT_UNSTRUCTURED`.

## 7. Segment compiler
`compile_segment()` separates the brief into two parts:
- **Essential context** (must reach the generator):
  - the exact dialogue;
  - identities and refs;
  - wardrobe;
  - start/end state;
  - the shot sequence;
  - segment-wide critical and prohibited items;
  - product rules;
  - style rules;
  - reference assets;
  - QC criteria.
- **Supporting context:** environment detail, shot detail, audio, neighbouring context, and the knowledge used.

Rules:
- Instructions are grouped by explicit scope (global / character / environment / scene / segment / shot /
  transition). Shot-only instructions stay attached to their shot (`this_shot_only_*`), so an insert's
  "no face shown" never becomes a segment-wide order.
- The Phase 7 continuity-aware brief (`studio continuity brief`) extends this one with the actual previous ending,
  references, lessons and recorded sources. Generation requires that brief (see `CONTINUITY_ENGINE.md`).
- Provider limits are **unverified** until Phase 8. A simulated profile can test the conflict logic. Over-limit
  essential content gives status `BLOCKED` with a conflict. Content is **never truncated**, and essential references
  are never dropped (OD-004).
- The brief's start state is the plan. In Phase 7, the **accepted observed ending** of the previous segment overrides it.

## 8. Knowledge integration
- `studio plan knowledge` runs the 16 base retrieval queries (planning stages, mega-context, post-QC) through
  `learning_context` (Phase 4 lessons + Phase 5 research). Per-scene queries come on top.
- The plan may cite only retrieved items.
- `studio plan knowledge --record` mirrors applications into Phase 4 and closes the tasks.
- The retrieved context states the actual research limits. Each research collection has its own inspection depth;
  for example, Resilia pass 1 was 2 ads by sampled frames only (`knowledge/advertising/collections/resilia.md`).

## 9. Versions, readiness and owner approval
- `studio plan record-version` appends version n+1 with the plan, ledger, asset and rendered fingerprints.
- `studio plan status` shows:
  - stages done and missing for the current version;
  - `blocking_for_approval`;
  - `blocking_for_production`;
  - all reviews;
  - the next action.

  This is how a new session resumes after context loss.
- `studio plan approve` (OWNER ONLY, terminal confirmation) binds the decision to the plan version, `plan_sha256`
  and the asset fingerprints. Any later change to the plan or an asset invalidates it.

## 10. Demo
`examples/demo-studio/` is a separate studio (`STUDIO_HOME=examples\demo-studio`, own git-ignored database) with a
SYNTHETIC brand, Hearthstone Tea. It shows the complete workflow:
- plan v1, then v2, then v3 after two independent reviews;
- briefs compiled.

It is not Everwell and its records never enter `state/studio.db`.
