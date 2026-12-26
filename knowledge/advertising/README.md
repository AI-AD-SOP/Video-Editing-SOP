# knowledge/advertising/

Advertising research (Phase 5). The authoritative store is `state/studio.db` (research tables); this folder keeps the durable, reviewable inputs.

| Path | Contents |
|---|---|
| `datasets/*.json` | Reviewed research datasets (real research only, `synthetic: false`), imported with `studio research import <file>` (idempotent) |
| `datasets/drafts/` | Drafts written by the `ad-researcher` agent, awaiting review. Never imported unreviewed |

Current: `2026-11-24-foundation-pilot.json`: 41 sources, 1 ad (sampled frames), 61 findings, 35 principles.
How it works: `docs/production/RESEARCH_ENGINE.md`. Browsable view: `knowledge/everwell/creative-playbook.md`.
