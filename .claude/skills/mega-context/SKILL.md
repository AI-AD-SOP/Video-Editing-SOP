---
name: mega-context
description: Run the Phase 6 creative planning workflow for an ad project — intake, mandatory knowledge retrieval, Claude-authored creative plan, deterministic validation, independent multi-pass review, bounded refinement, rendering of the mega context and owner overview, and segment brief compilation. Use when a project has a locked script and needs (or needs to resume) its creative plan.
---

# Mega context workflow (resumable at any step)

Start with `studio plan status <project>`. It reports the stages done and still missing, readiness, and the next
action. Then continue from there.

1. **Intake** (deterministic)
   - `studio plan init <project> --brand <b> --title "<t>"`
   - `studio plan ingest-script <project> <file> [--variant X] [--cta L0nn]`. The original is copied read-only and
     fingerprinted. Unresolved alternates and ambiguities block; ask the owner.
   - `studio plan register-asset <project> <file> --asset-id … --type … --purpose … [--role style_only]` for each
     reference. Approval is an owner decision; never mark an asset approved yourself.
2. **Mandatory knowledge retrieval:** `studio plan knowledge <project>`. This writes `plan/knowledge-context.json`:
   lessons plus research, from 16 base queries (add per-scene queries for specific scene types or shot tags).
3. **Author the plan:** use the `creative-director` agent, or do it yourself following
   `.claude/agents/creative-director.md`. It writes `plan/shot-plan.json` (schema 2, `plan_version` n). Mark
   stages as you go: `studio plan stage <project> <stage> completed`.
4. **Validate:** `studio plan validate <project>`. Fix every BLOCKER/MAJOR in the plan. Never weaken validators.
   Production-only blockers (missing style reference, unapproved product asset) may remain while planning is
   provisional.
5. **Record the version:** `studio plan record-version <project> --note "…"`, then
   `studio plan validate <project> --record` (logs pass A).
6. **Render:** `studio plan render <project>` produces the mega context, its index and the overview.
7. **Independent review:** the `plan-reviewer` agent covers passes B–G and writes
   `reviews/review-v<n>-….json`. Record each pass:
   `studio plan review-record <project> --pass B --reviewer-type ai_independent --reviewer plan-reviewer --result issues --file <json>`
   (extract the pass's findings into the file).
8. **Refine (bounded):** fix the findings in the plan, keeping the strong decisions. Bump `plan_version`, then
   repeat steps 4–7. Use at most 3 review iterations. If material ambiguities or blockers remain, stop and ask the
   owner (put them in `open_questions`).
9. **Compile briefs:** `studio plan compile <project> [--profile simulated.json]`. A provider conflict blocks; the
   brief is never truncated.
10. **Record knowledge use:** `studio plan knowledge <project> --record` copies `knowledge_applications` into the
    Phase 4 records and closes the retrieval tasks.
11. **Readiness (OD-012, default):** when validation and reviews pass, run `studio plan ready <project>` (internal
    decision, not an approval; the owner does not approve the plan). Earlier rule, still accepted:
    point the owner to `plan/creative-overview.md`. They run `studio plan approve <project>`
    themselves; it is bound to this plan version and asset set. **Never run it for them.**

AI review passes do not guarantee a flawless plan. The owner, segment QC and Phase 7 continuity checks still apply.

**Pronunciation (OD-014):** for Everwell scripts, list each line's guide words (`studio.pronunciation.hard_words`) and,
where the story allows, place those lines on off-screen or cutaway shots so a wrong take can be swapped without
lip-sync problems. Keep drug names in a list separated, as written. Never change the script text.
