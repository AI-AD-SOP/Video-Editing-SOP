# Creative-provider architecture (Claude now, GPT optional later)

Source: SOP v2.0 Section 02. Code: `tools/studio/creative.py`, config `config/creative_providers.json`.

## Roles
- **Production controller (fixed): Claude Code.** It owns state, gates, budget, file writes, tool calls and the
  editing pipeline.
- **Creative planner (swappable):** drafts or critiques mega contexts, script analyses, shot plans, generation
  briefs and QC opinions. It can be:
  - Claude in-session (today),
  - a future OpenAI model,
  - another model,
  - a human.
- **Approver (fixed): the owner,** via the console confirmation (later the dashboard). No model is ever an approver.

## Contract every planner obeys
1. Implements `CreativePlanner._run(task)` and is called only through `run_creative_task()`.
2. Receives a `CreativeTask` (`kind`, `project_id`, `inputs`, `shares_brand_assets`, `source_hierarchy`).
3. Its output is validated by the **same deterministic validators** as hand-written records
   (`validate_mega_context`, `validate_plan`, `validate_ledger`). Critiques and QC opinions are marked
   `method: ai_judgment`, which is advisory.
4. It never writes approvals, never changes protected files, and never bypasses the budget guard.
5. External providers:
   - must be `enabled` in config,
   - need `external_sharing_authorized` (owner decision) before any brand asset is sent,
   - are blocked while paid until their costs are routed through the budget guard (Phase 10).

Task kinds: `analyze_script`, `draft_mega_context`, `draft_shot_plan`, `critique_plan`, `draft_generation_brief`,
`qc_review`.

## Switching providers
Add a subclass (e.g. `OpenAIPlanner`) in its own reviewed module, add it to `ALLOWED_NETWORK_FILES` in the tests, and
add its config entry. Nothing else in the production system changes. Independent critique works by running the
same task through a second planner and comparing the outputs. Disagreements become findings for the owner.

## Status
| Item | Status |
|---|---|
| Interface, authorization checks and validation of AI output | built and tested with a fake planner |
| OpenAI connection or API key | **none** |
| Cost routing for external models | Phase 10 |
