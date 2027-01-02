# Multi-model production intelligence (Phase 10)

Spec: `docs/history/Phase_10_GPT_Claude_Integration.md` (18 sections). Code: `tools/studio/multimodel/`. CLI: `studio reasoning …`.
Skill: `multi-model`. Tests: `tests/test_multimodel.py`. Research: `knowledge/models/openai-api-research.md`.
Registry: `config/providers/openai.json`. Policy: `config/model_routing.json`. Budget: `config/reasoning_budget.json`.

**Status (2026-11-24): Stage A + Sign in with ChatGPT integration complete; ChatGPT-plan connection LIVE-verified with fictional material (5 requests, $0 API): `docs/production/PHASE10_LIVE_VERIFICATION.md`.** Nothing has been sent to OpenAI. No key exists. Nothing
here is live-verified. The reasoning budget is disabled at $0, and real Everwell content has no data grants.

## 0. Primary GPT connection: the owner's ChatGPT plan (official Sign in with ChatGPT)
Owner decision (2026-11-24): the owner's existing ChatGPT Plus plan is the primary GPT connection, through OpenAI's
official Sign in with ChatGPT plan usage (`tools/studio/multimodel/chatgpt_plan.py`,
`config/providers/chatgpt_plan.json`).
- **What it uses:** the normal web browser, OAuth + PKCE and a loopback callback on 127.0.0.1.
- **What it never uses:** a desktop app, Codex, browser automation, cookies or an API key.
- **Tokens:** kept in `secrets/chatgpt_plan.json`. They refresh and rotate, and logout revokes them.
- **Preferences:** `gpt-6.2-sol` with reasoning effort `medium`, used only if the account lists the model. No
  substitution.

**Requests** go to `POST /v1/responses`:
- `store:false`, `stream:true`;
- none of the documented rejected fields: no `max_output_tokens`, so the output length can't be capped per request;
- `reasoning.effort` and a strict `json_schema` are sent, but are unverified for this connection. If OpenAI rejects
  either, the rejection is recorded and later requests omit it. Answers are always validated locally.

**Usage limits:**
- A 429 `subscription_sharing_usage_limit_exceeded` pauses GPT and Claude continues.
- **The paid API adapter is never used automatically.** It stays an optional, disabled fallback, used only when
  explicitly requested with `--provider openai`.
- Studio call caps: 40 per day and 20 per project per day by default, so the shared Plus allowance isn't drained.

**Privacy:**
- Default-deny grants for provider `openai_plan`.
- Non-synthetic projects also need the owner's `commercial_use_confirmed` record (OpenAI's terms plus the brand's
  permission).

**Automatic collaboration:** `consult()` (CLI `studio reasoning consult <role> …`) builds the minimal bundle, routes
by risk, dispatches to the plan connection when warranted, and files the exchange in a local **conversation record**.
- One record per project scope: plan, SEG01, SEG02 …, research.
- Each record holds the task, segment, model, reasoning settings, the context sent (labels, sizes, hashes, image
  ids), the response, validation, findings and decisions.
- View them with `studio reasoning conversations`; they're also available to the Phase 11 dashboard
  (`services.conversations`).

**Context:** never the whole project. Segment roles send excerpts only, and identical tasks reuse earlier results.
Sign-in steps for the owner: `docs/production/CHATGPT_SIGN_IN_GUIDE.md`.

## 1. Roles and authority
Claude Code is the production controller. GPT is an optional specialist that drafts or critiques. Deterministic code
stays authoritative for:
- script integrity, budgets, approval bindings, versions and media;
- provider validation and every gate.

| Role | Returns (schema) | Typical use | Default model (when enabled) |
|---|---|---|---|
| creative_director | complete shot plan (plan_draft) | very detailed visual treatment / mega-context source | gpt-6.2-sol |
| shot_planner | complete shot plan | timing and line allocation | gpt-6.2-sol |
| plan_reviewer | findings (plan_critique) | independent criticism: logic, contradictions, template leftovers, timing, claims, pacing | gpt-6.2-sol |
| continuity_reviewer | findings | transitions, wardrobe/day logic, props, screen direction | gpt-6.2-sol |
| prompt_specialist | suggestions + optional revised prompt | Seedance prompt effectiveness | gpt-6.1-terra |
| visual_qc_reviewer | evidence-bound findings | sampled frames vs plan and approved references | gpt-6.2-sol |
| repair_reviewer | repair advice | least destructive repair, join risks | gpt-6.2-sol |
| reference_analyst | observations + principles | Resilia and other authorized references (visual craft only) | gpt-6.1-terra |
| learning_reviewer | assessments | are candidate lessons supported? | gpt-6.1-terra |

**No role can ever:**
- dispatch Revana requests;
- edit the script;
- approve anything;
- change budgets or protected rules;
- write files.

Results are database records. The controller decides on each one (`model_decisions`). Adoption steps call existing
validators.

## 2. Routing (cost-sensitive, no blanket double review)
The routing modes are:
- **claude_only:** default when there are no risk factors.
- **second_opinion:** moderate risk (score ≥ 2).
- **claude_first_gpt_review:** high risk (score ≥ 4), or the policy default for deep roles under risk.
- **gpt_first_claude_review:** on request, for long drafting.
- **deterministic_only:** simple checks (measurements, word comparison, budget, schema, hashes, bindings) never use
  a model.

Risk factors: hero shot, identity/product continuity, complex dialogue, repair boundary, difficult visual
transformation, repeated failures (×3), reviewer disagreement (×3), evidence gap, first plan version.

If GPT is unavailable (disabled, no grant, no budget, no key, Stage B not authorized), the role's fallback applies:
- **claude_path:** continue on the existing Claude/agent path. That path was already sufficient before Phase 10.
- **pause:** stop with a blocker.

A REQUIRED review that is missing is never a pass. Review rounds are bounded: `max_rounds`, 2 by default, then the
controller stops. There are no open-ended debates.

## 3. Data flow

```mermaid
flowchart LR
  subgraph Local["This computer (source of truth)"]
    DB[(studio.db)] --> B[Evidence bundle<br/>minimal, hashed, fenced]
    F[Phase 9 frames + manifest] --> B
    P[plan / ledger excerpts] --> B
    B --> G{Gates: route, owner data grant,<br/>reasoning budget, cost notice}
    G -- "manual (owner)" --> X[exports/TASK.md + images]
    V[Validate: schema + role rules] --> R[(model_results / decisions)]
    R --> A[Arbitration] --> GATE[continuity gate check<br/>model_review_findings]
    R --> QC[Phase 9 review records<br/>+ SUSPECTED defects]
  end
  G -- "Stage B+ only" --> O[(OpenAI Responses API<br/>store:false, no tools)]
  O --> V
  X -. owner pastes into ChatGPT .-> C[(ChatGPT)]
  C -. owner saves JSON .-> V
```

## 4. Privacy and retention policy
- **Default deny.** Data may be sent only for a granted project × provider × category (`studio reasoning
  authorize-data`, owner terminal only). Categories: script, plan, character_images, product_images, style_images,
  footage_frames, transcripts, measurements, reference_frames, research, lessons, synthetic_test.
  - Revana authorization never implies OpenAI authorization.
  - A grant does not replace the brand's or employer's rights. The owner confirms both.
- **Minimal bundles:**
  - task-specific excerpts only, with ids and hashes;
  - never the repository, the database, credentials, unrelated ads or the full learning history.
  - Bundles stay in the git-ignored `projects/<p>/derived/models/`.
- **What OpenAI documents (2026-11-24):**
  - API data is not used for training by default.
  - `store` defaults to true (kept at least 30 days). The studio always sends **`store: false`**.
  - **Abuse-monitoring logs may still be kept up to 30 days**, so `store:false` is not zero retention. ZDR needs
    OpenAI's approval.
  - No tools, web search, file uploads, remote file stores or background mode are used.
- **Untrusted data.** Scripts, plans, transcripts, research and image text are fenced as data. Instruction-like text
  is flagged (injection scan) and never obeyed. Output is validated and never executed.

## 5. Credentials and network
- **Key:** `OPENAI_API_KEY`, separate from `REVANA_API_KEY`.
  - The owner stores it with `studio reasoning set-key` (hidden input, twice) into the git-ignored `.env`.
  - It is never typed in chat, never a command-line argument, never logged, never in a bundle or prompt.
  - Errors are redacted.
- **Network:** no new network module. The adapter reuses the single reviewed `revana/transport.HttpTransport`:
  - HTTPS with verified TLS;
  - the Authorization header goes only to `api.openai.com`;
  - redirects are refused;
  - one allow-listed endpoint, `https://api.openai.com/v1/responses`.
- **Not used:** `GET /v1/models` (its billing isn't documented, so it's treated as potentially billable). Model output
  is never used as a URL. Claude Code's own requests never go through this adapter.

## 6. Separate reasoning budget (USD)
`config/reasoning_budget.json` (disabled, $0) plus the process switch `ALLOW_PAID_REASONING=true`, with limits set by
the owner:
- either an owner decision with topic `reasoning_standing_limits` and exact values;
- or `studio reasoning budget-authorize`.

**OD-011 covers Revana credits only.** OpenAI charges need their own standing limits.

**Each call:**
- **Maximum cost** = text tokens at ≤ 3 chars/token, plus documented image tokens, all at the uncached input price,
  plus `max_output_tokens` at the output price. Reasoning tokens are billed as output. Requests over 272K input use
  the long-context rates.
- **Blocked** when pricing is unknown or stale (older than 30 days), the image-token rule is undocumented for the
  model, or the request exceeds the per-request, project, day or month limits, the attempt cap, the concurrency cap
  or the output-token cap.
- **Cost notice** before dispatch, then one call. Ambiguous (possibly charged) calls are held as `uncertain` and
  never resubmitted. A 429 is never retried automatically.
- **Reconciliation** from `usage`. Cached input is credited only when reported.
- **Reuse:** identical tasks reuse the earlier valid advisory result. Approvals are never cached.

Local limits cannot cap the provider invoice, so also set a project budget/spend limit in the OpenAI account. The
docs say a hard limit returns `429`.

## 7. Arbitration
Findings are grouped by the ids they cite and their category:
- **agreed:** two or more sources raise it;
- **single_source:** one source raises it;
- **validated:** deterministic code confirms it.

Findings citing ids that don't exist are excluded. Rules:
- Deterministic constraints win.
- Protected categories (script integrity, claims) are rejected only by the owner's terminal confirmation, never by
  majority.
- Unresolved MAJOR/BLOCKER groups on the CURRENT plan version block generation (gate check `model_review_findings`).

## 8. Integration with earlier phases
- **Mega context (Phase 6).**
  - A plan proposal is adopted only if it keeps every spoken line exactly once, in order, with exact text and speaker.
    It must also pass `validate_bundle` and continuity reasoning with no blockers.
  - Adoption writes a new plan version and keeps the previous one in `plan/history/`. The owner's plan approval then
    goes stale automatically.
  - Next steps: `studio plan render/compile`, fresh reviews, owner approval. The structured plan stays the source of
    truth.
- **Prompts (Phase 8).**
  - An accepted revision is stored in `plan/briefs/SEGnn.prompt-override.json`, bound to the exact brief and compiled
    prompt. A stale revision is ignored.
  - Requirements: every exact line verbatim, no new quoted dialogue, the FORMAT line and every ALWAYS rule unchanged,
    within the verified 20,480-character limit. Model, duration, resolution and references cannot change. The
    original, revision and diff are kept.
- **Visual QC (Phase 9).**
  - Bundles hold selected individual frames: an overview, boundaries, suspicious intervals and focus intervals, with
    exact timestamps, source hash and unaltered size, plus approved references, a plan excerpt, the prior accepted
    ending, measurements and the transcript comparison.
  - Findings must cite sent frame ids and timestamps from those frames.
  - Accepted findings become Phase 9 AI review records plus SUSPECTED defects. Preferences never become defects.
    Nothing becomes a human verdict.
- **Audio.** Faster Whisper and FFmpeg stay local and authoritative. GPT may interpret transcript differences but
  receives no audio (the Responses API has no documented audio input). Voice identity, lip-sync, emotion and
  ambiguous words remain human checks. Two passes of the same model are correlated, not independent.
- **Repairs.** Advice is validated against the Phase 9 hierarchy:
  - the interval contains the defect;
  - no line is split;
  - provider limits are respected and nothing is padded;
  - no generative repair for unconfirmed defects.

  The advice is compared with the controller's plan. No paid repair is made in Phase 10.
- **Reference ads.** Observations that copy eight or more consecutive spoken words are rejected, and so are
  performance assertions. Observations enter the research database only when the ad's inspection level permits.
- **Learning.** Review is advisory. Lesson status never changes here, and the existing approval and promotion paths
  apply.

## 9. Manual alternative (no API)
1. `studio reasoning task <role> <project> …` creates the task.
2. `studio reasoning export <task>` creates `exports/<task>/TASK.md` with the schema, the images and a manifest.
   This needs the owner's grant for provider `openai_manual`, because using ChatGPT also shares the files with
   OpenAI.
3. The owner pastes it into ChatGPT and saves the reply as `response.json`.
4. `studio reasoning import <task> exports/<task>/response.json` runs it through identical validation (source
   `manual_external`).

The studio never touches ChatGPT cookies, sessions, conversations or memories. Claude-only production is fully usable
without any of this.

## 10. Evaluation (section 15)
`studio reasoning benchmark` reports to `examples/demo-studio/reports/phase10-benchmark.md`.

- **Ground truth** is defined in `multimodel/evaluation.py`.
- **Deterministic baseline (real):** existing code detects 7 of 10 seeded problems:
  - script change;
  - stray template character;
  - wardrobe change in a continuous scene;
  - prop teleport;
  - unplanned cut;
  - low-confidence hallucinated speech (kept suspected);
  - bad repair join.
- **Not detectable by code:** a logically leaked segment-wide instruction, an ambiguous expression and an unreadable
  label. These are the cases where a second model and the owner add value.
- **Controls:** the clean plan's only blocking items are pre-existing demo-plan blockers (missing style reference,
  knowledge not retrieved). The clean clip has none.
- **Model metrics** (detection, false positives on controls, evidence accuracy, schema validity, script preservation,
  latency, cost) are computed only from real responses (`--responses file.json`). None exist yet. No claim is made
  that GPT or the hybrid workflow is better.

## 11. Restarting after context loss
1. `studio reasoning status [--project p]`: provider availability, key status (masked), budget, data grants.
2. `studio reasoning tasks [project]` and `studio reasoning show MT-…/MR-…`: every task, result, validation and
   decision is in the database.
3. Arbitration records: `arbitration_records`. The gate reads the latest one for the current plan version.
4. Bundles: `projects/<p>/derived/models/<task>/bundle.json`. Manual exports: `exports/<task>/`.

## 12. Stage B proposal (needs separate owner authorization)
See `docs/production/PHASE10_STAGE_B_PROPOSAL.md`.
