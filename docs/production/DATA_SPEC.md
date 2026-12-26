# Production data specification

All records are JSON with `schema_version`. Field-level rules are enforced by `tools/studio/validation.py`,
`continuity.py` and `qc.py`. That code is the precise definition; this document explains it. Blank starting files
live in `templates/project/`. A complete fictional example is built by `tests/fixtures/synthetic_project.py`.

## Single source of truth
| Kind of information | Authoritative store |
|---|---|
| Segment state, versions, footage hashes, human decisions, QC reports, budget ledger | `state/studio.db` (SQLite) |
| Official SOP identity and hash | `config/sop.json` |
| Plans, scripts, assets, claims, observed continuity | files under `projects/<id>/` (hash-bound to the DB where relevant) |
Nothing else is authoritative. Chat history, notes and AI recollections never are.

## Project folder `projects/<project-id>/`
```
project.json               brief + settings + SOP binding + list of unknowns
inputs/                    immutable originals (script, reference video, packaging images, ...)
derived/                   crops, extracted frames, previews (never overwrite inputs)
assets/manifest.json       asset registry
script/ledger.json         locked verbatim script
claims/register.json       claims + compliance status
plan/mega-context.md       master blueprint (versioned)
plan/shot-plan.json        characters, voices, shots, segments
footage/seg-NN/vK.mp4      generated versions (written by the pipeline, never overwritten)
continuity/observed/       seg-NN-vK.json observed ending records
qc/                        optional human-readable exports (the DB is authoritative)
defects/                   defect records (Phase 9)
lessons/                   project-specific lessons (Phase 4)
```

## Records (summary of required fields)
**project.json:** `project_id`, `brand`, `title`, `sop_id`, `sop_version`, `sop_sha256`,
`settings{platform, aspect_ratio, resolution, language, target_audience, cta}`, `unknowns[]`.
Use the literal `unknown` for anything not supplied. An unknown aspect ratio or resolution blocks production.

**assets/manifest.json:** a list of assets with:
- `asset_id`, `type`, `path` (relative to the project), `sha256`, `version`, `source`,
- `permission_to_use` (granted|not_granted|unknown),
- `approval_status` (approved|pending|rejected|not_required|superseded),
- `purpose`, `derived_from`.

**script/ledger.json:** `source_asset_id`, `source_sha256`, `locked: true`, and `lines[]` with:
- `line_id`, `order`, `kind` (spoken|narration|stage_direction|scene_cue), `text` (verbatim), `speaker`, `presence`,
- `contains_claim`, `claim_ids[]`, `is_cta`, `ambiguity` (null, or the open question).

**claims/register.json:** `claims[]` with `claim_id`, `line_ids`, `text`,
`status` (approved_substantiated|needs_compliance_review|unresolved|prohibited), `evidence_ref`, `decided_by`.

**plan/shot-plan.json:**
- `plan_version`,
- `characters[]` (`character_id`, `identity_asset_ids`, `voice_id`, `speaking`),
- `voices[]`,
- `shots[]` (SOP 07 fields, see MEGA_CONTEXT_SPEC),
- `segments[]` (`segment_id`, `index`, `shot_ids`, `is_final`, `planned_seconds`, `rationale`, `reference_strategy`).

**continuity/observed/seg-NN-vK.json:** see `CONTINUITY_SPEC.md`.
**QC report:** see `QC_STANDARDS.md`.
**Lesson / defect:** see `LEARNING_SPEC.md`.

## ID conventions
`L001` lines · `S01` shots · `SC1` scenes · `SEG01` segments · `CHAR_<NAME>` characters ·
`WARD_<CHAR>_<DAY>_<DESC>` wardrobe states · `LOC_<NAME>` locations · `PROP_<NAME>` or a plain prop name ·
`AST_<NAME>_V<n>` assets · `V_<CHAR>` voices · `CLM001` claims · `LES-0001` lessons · `DEF-0001` defects.
IDs are never reused for different content. A new asset version gets a new ID, and the old one becomes `superseded`.
