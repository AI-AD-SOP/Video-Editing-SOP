---
name: ad-research
description: Run targeted advertising research for the Everwell ad studio and turn it into retrievable, evidence-classified creative principles. Use when a production task lacks relevant creative knowledge (studio research gaps / empty research context), when research is outdated, or when the owner asks for research on a creative topic.
---

# Advertising research workflow (Phase 5)

Retrieve first, research second. Never launch open-ended research.

1. **Define the objective.** It must be a specific question tied to a production need. For example: "How should a
   two-character emotional conversation be paced in a 30 s vertical animated ad?"
   - Check existing knowledge first: `studio research context --stage <stage> …`, `studio research principles --search …`.
   - Check `studio research gaps`.
   - Stop here if the existing knowledge is adequate and current.
2. **Identify sources.** Use the source catalogue in `docs/production/RESEARCH_ENGINE.md` §3. Prefer primary sources:
   platform guidance pages, regulators, peer-reviewed abstracts, recognised craft educators.
3. **Collect evidence.** Delegate to the `ad-researcher` agent (Agent tool, `subagent_type: ad-researcher`) with the
   objective and a source budget (5-10 sources). It writes a draft dataset JSON under
   `knowledge/advertising/datasets/drafts/`.
4. **Review the draft yourself.**
   - Spot-check at least two cited pages.
   - Remove anything unverifiable.
   - Check evidence types, inspection levels, metric definitions and confidence caps.
   - Check that no principle touches the script, claims, SOP, budget or approvals.
5. **Import.** Move the reviewed file to `knowledge/advertising/datasets/`, then run `studio research import <file>`.
   The store refuses unsupported performance claims, metrics without definitions, overstated inspection or
   confidence, script changes, claim authorizations and duplicates.
6. **Record contradictions** (`contradictions` in the dataset) and supersede outdated findings rather than deleting
   them.
7. **Update the playbook:** `studio research playbook` regenerates `knowledge/everwell/creative-playbook.md`.
8. **Make it retrievable.** It already is: `studio learning context` returns lessons plus research principles for a
   task.
9. **Record influence.** For each retrieved principle that shaped a decision:
   `studio learning apply <TASK> <CP-…> --applied "what it influenced"`, or `--excluded "why"`.
10. **Evaluate later.** When real results exist (owner feedback, first-pass approvals, imported campaign metrics via
    `studio research import-metrics`), add supporting or contradicting evidence. Mark stale items with
    `studio research outdated <id> --reason …`.

## Never
- Fabricate findings, ads, inspections or metrics.
- Treat ad-library presence, views, likes or awards as proof of success.
- Change, add, remove or reorder scripted dialogue.
- Authorize health or product claims, or copy competitors' misleading tactics.
- Bypass logins or access controls.
- Paste long copyrighted passages.
