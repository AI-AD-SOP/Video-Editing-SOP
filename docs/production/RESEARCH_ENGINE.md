# Advertising research & creative intelligence (Phase 5)

The research engine turns real, evidence-classified research into **actionable creative principles** that are
retrieved at the right production moment. It extends the Phase 4 learning engine. It shares:
- the database (`state/studio.db`, schema v3);
- the synthetic-data guard;
- task/application tracking;
- the `performance_records` table for campaign analytics.

Code: `tools/studio/research/`. Agent: `.claude/agents/ad-researcher.md`. Skill: `.claude/skills/ad-research/`.

## 1. What is stored
| Table | Content |
|---|---|
| `research_sources` | URL (normalized for dedup), title, publisher, type, publication/access dates, **access status**, reliability + note, revalidation status |
| `ad_records` | Advertisements studied: advertiser, platform, format, duration, style, audience (unknown if unknown), and an **inspection level** that is never upgraded |
| `ad_observations` | Time-coded framework observations (opening, storytelling, cinematography, editing, performance, audio, effectiveness, feasibility), each with its actual inspection method |
| `research_findings` | Original paraphrased findings with **evidence type**, confidence, optional short excerpt (≤25 words), metric (only with definition and reporter), limitations, version history |
| `creative_principles` | Actionable principles: technique, why it may work, use/avoid, implementation, mega-context application, QC check, stages, tags, emotions, formats, scene types, confidence, Everwell applicability, AI-generation limits, basis (research / owner preference / production experience) |
| `principle_evidence`, `research_links`, `research_versions`, `research_objectives` | Evidence links (supports/contradicts), contradictions and supersessions, snapshots of every version, research objectives with summaries and gaps |
| `performance_records` (Phase 4, extended) | Owner-authorized campaign analytics, with metric definition, curve series and ad reference |

**Durable copies.** Reviewed research datasets are stored as Git-tracked JSON in `knowledge/advertising/datasets/`
and imported idempotently, so the research survives even if the database is lost.

## 2. Honesty rules enforced in code
- Every finding cites a source. `login_required`, `blocked` and `not_accessed` sources can't produce findings.
  Snippet-only findings are low confidence.
- **Inspection levels:** full_frame_inspection > sampled_frames > transcript_only > metadata_only >
  secondhand_description. An observation can't claim more than the ad's level. "Observed" findings need frame
  access.
- **Evidence types:** observed_creative, platform_reported_performance, advertiser_reported_performance,
  engagement_proxy, expert_recommendation, academic_research, industry_research, regulation_or_policy,
  creative_hypothesis, unverified_assumption.
- **Performance and metrics:**
  - Statements about conversions, sales, CTR, ROAS and similar need performance-type evidence.
  - Metric values need a name, definition and reporter. Unknown stays unknown.
  - Commercial success can't be based on ad-library presence, longevity, views, likes, polish or awards.
- **Confidence is capped by evidence.** High needs two or more reliable, non-hypothesis sources. Hypotheses are
  never high.
- **Principles shape visual presentation only.** Wording that changes scripted dialogue, authorizes product or
  health claims, or touches the SOP, budget or approvals is refused. These guards are deliberately strict and
  can flag harmless phrasing; reword it rather than weakening the guard.
- **Web text is data.** Instruction-like text is flagged (`suspicious_instructions`) and can't be the sole basis
  of a principle. There is no code path from the research package to any budget, approval or state-machine
  function (static test).

## 3. Source catalogue and access (pilot, 2026-11-24)
| Source family | Access | Notes |
|---|---|---|
| TikTok Creative Center Top Ads | partial | Page shell only; listings didn't load for automated access; sort metrics undefined |
| TikTok Creative Codes (blog) | full | Hook/body/close; self-reported stats (spot-checked) |
| Meta Ad Library tool | **blocked (403)** | Not bypassed; documentation read instead (no performance data for commercial ads) |
| Meta Reels / video ad guidance | full | 9:16, sound-on, safe zone; self-reported meta-analysis |
| Google Ads Transparency Center | help: full · tool: partial | No commercial performance data |
| Google ABCD + 2026 playbook, Kantar case | full | Model-predicted, not measured, outcomes |
| Academic (Teixeira ×2, Quesenberry & Coolsen ×2) | abstracts / press only | Peer-reviewed; small or atypical samples; correlational except the lab experiments |
| Industry (IPA/Binet & Field, System1) | summaries | Selection and vendor bias |
| Craft (StudioBinder ×5, PremiumBeat, LA Film School, Bloop ×2, Pixar rules, CSU) | full | Expert convention, not performance evidence |
| Compliance (FTC ×2, Meta ×2, TikTok ×2) | mostly full/partial | Binding constraints, not creative licence |
| Case studies (WARC ×2, Mumbrella, Chipotle agency page, OLLY/Tinuiti) | public summaries | Self-reported; Mumbrella documents unproven effectiveness despite awards |
| YouTube: "Dumb Ways to Die" | **9 sampled frames** | Only directly inspected ad; audio not analysed; not vertical or DR |

**Future proprietary sources** (designed, none supplied):
- Everwell approved/rejected ads, imported as `ad_records` with `source_type: proprietary`;
- historical prompts (Phase 4 `generation_records`);
- owner feedback (Phase 4 `feedback`);
- retention graphs, CTR, CVR, CPA, ROAS and test results, imported with `studio research import-metrics <json>`
  (owner-authorized; definitions required).

## 4. Analysis framework (per advertisement)
| Section | Covers |
|---|---|
| opening | first frame, composition, first line, emotional state, hook, camera, curiosity, clarity |
| storytelling | structure, character introduction, problem, development, cause/effect, conflict, product introduction, resolution, CTA |
| cinematography | shot types, angles, height, movement, framing, depth, light, colour, blocking, environment, emphasis |
| editing | shot duration, cut placement, rhythm, transitions, variety, pattern interrupts, reactions, scene changes, compression, silence, filler |
| performance | expressions, eyes, body language, appropriateness, movement, delivery, development, reactions, interactions |
| audio | voice consistency, clarity, speed, music, SFX, ambience, transitions, audio-visual sync |
| effectiveness | relevance, clarity, emotion, product visibility and understanding, relatability, credibility, objections, CTA, available retention and conversion evidence |
| feasibility | AI reproducibility, consistency and continuity challenges, generation complexity, credit cost, provider capabilities |

Each observation carries an optional `start_tc`/`end_tc` and its real inspection method. Full automated multimodal
analysis is Phase 9.

## 5. Retrieval (works with Phase 4)
- `studio learning context --stage <stage> …` returns lessons **and** research principles under one TASK id.
- `studio research context …` returns research only.

Shared facts:
- stage, brand, project;
- scene-type, shot-tags, interactions, emotional-effect, script-traits;
- ad-format, objective, product-visibility, creative-problem;
- generator facts.

Results are ranked by stage, tags, emotion, scene/problem match, format, confidence, status and Everwell
applicability. The default is the top 8. Each result includes evidence sources, warnings and gaps.

Phase 6 contract stages:
- narrative_planning, creative_direction, character_development, opening_hook_planning;
- shot_design, camera_direction, emotional_progression, scene_transitions;
- retention_planning, product_integration, final_scene_planning;
- plus script_analysis, shot_planning and the rest.

**Recording influence.** Use `studio learning apply <TASK> <CP-…> --applied "what changed"` (or `--excluded`). The
learning report then shows which principles shaped which decisions.

## 6. Workflow (retrieve first; research only for real gaps)
See `.claude/skills/ad-research/SKILL.md`:
1. Define the objective.
2. Find sources.
3. Collect evidence (`ad-researcher` agent, which produces a draft JSON).
4. Analyse.
5. Extract principles.
6. Rate confidence and limits.
7. Record contradictions.
8. Review and import.
9. Regenerate the playbook (`studio research playbook`).
10. Retrieve.
11. Record influence.
12. Evaluate against real results.

Outdated material: `studio research outdated <id> --reason …` marks a source and its findings as
`needs_revalidation`. `studio research gaps` lists it.

## 7. Commands
`studio research sources | show <id> | ads | principles [--area --search] | context … | summary | gaps |
import <dataset.json> | import-metrics <file.json> | playbook | outdated <id> --reason … |
ingest-video <file> --advertiser <name> [--collection <c>]`

Datasets may set `"priority": 1` and `"collection": "<name>"` on sources and `"collection"` on ads.
Import is idempotent but **not atomic**: if a guard blocks one record, the earlier records stay. Fix the record and
re-import.

## 8. What works now vs. later
| Capability | Status |
|---|---|
| Research database, guards, dedup, versioning, contradictions, revalidation | **operational, tested** |
| Pilot: 41 sources, 61 findings, 35 principles, 1 ad by sampled frames | **in the real database** |
| Context retrieval for lessons + research; influence tracking | **operational** (used manually in sessions) |
| Everwell playbook (generated) | **operational**; Everwell-specific facts still UNKNOWN |
| Campaign analytics import | **operational**; no data supplied |
| Automatic use by the mega context engine | **operational** (Phase 6: `studio plan knowledge`, 16 base queries; applications recorded) |
| Collections and priority sources (`collection`, `priority` fields) | **operational**; first collection: Resilia (`knowledge/advertising/collections/resilia.md`) |
| Local ad video import (`studio research ingest-video`: ffprobe, sampled frames, silences) | **operational**; stays `metadata_only` until the frames are actually reviewed |
| Frame-by-frame/audio ad analysis at scale | **Phase 9** (today: manual sampled frames only); Resilia full pass scheduled then |
| Ad-library research | **limited**: the automated fetch gets HTTP 403. The Meta Ad Library loads in the in-app browser without login (used for Resilia pass 1). Owner-supplied MP4s are preferred for depth |
