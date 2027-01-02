# Architecture: Budget Guard and Approval Gate (Phase 2)

## The one rule for all future generation code
**Every paid generation must go through `studio.pipeline.generate_segment()`.**
It runs, in order: approval gate → budget guard (credits reserved) → state change → provider → result
recording. Provider classes (e.g. the future Revana client) subclass `GenerationProvider` and only
implement `estimate_cost()` and `_submit()`. The public `submit()` re-checks that it holds a live budget
reservation matching the exact request before anything is sent.

```
generate_segment()
  ├─ sop.verify_active()              official SOP present and byte-identical
  ├─ segments.assert_can_generate()   earlier segments validly approved? this one allowed?
  ├─ continuity.gate.assert_ready()   Phase 7: 18 checks (approvals, preflight, claims, accepted previous ending,
  │                                   contracts, lessons, current brief, references, provider capabilities); logged
  ├─ budget.reserve()                 all spending rules; credits held; decision logged
  ├─ segments.begin_generation()      gate re-checked inside a DB transaction
  ├─ provider.submit()                verifies reservation → marks submitted → _submit()
  └─ budget.mark_completed/failed()   actual cost reconciled; version registered or FAILED
```

## Files
| File | Role |
|---|---|
| `tools/studio/db.py` | SQLite schema (`state/studio.db`), transactions, append-only triggers, backup |
| `tools/studio/budget.py` | Budget guard: config validation, authorization, reservations, limits, reconciliation |
| `tools/studio/segments.py` | Segment state machine and approval gate |
| `tools/studio/human.py` | Owner confirmations (interactive terminal + typed one-time code) |
| `tools/studio/providers.py` | Provider base class + `SimulatedProvider` (tests only) |
| `tools/studio/pipeline.py` | `generate_segment()`, the mandatory entry point |
| `tools/studio/continuity/` | Phase 7 continuity engine; `gate.py` is the mandatory pre-generation gate |
| `tools/studio/cli.py` | `studio` commands (status, budget, approve, request-changes, reopen, history, backup) |
| `tools/checkpoint.py` | Git checkpoint + state backup |

## Budget guard rules (checked in this order; first failure blocks)
1. `budget.json` must be valid. Otherwise → `CONFIG_INVALID`
2. Must be authorized (see below). Otherwise → `CONFIG_UNAUTHORIZED`
3. `paid_generation_enabled` must be true. Otherwise → `PAID_DISABLED`
4. `ALLOW_PAID_REQUESTS=true` must be set in the environment or `.env`. Otherwise → `PAID_SWITCH_OFF`
5. The cost must be known, finite and ≥ 0. Otherwise → `UNKNOWN_COST`
6. Per-request limit → `OVER_REQUEST_LIMIT`
7. No identical request may be pending or completed → `DUPLICATE_PENDING` / `DUPLICATE_COMPLETED`
8. Attempt limits → `MAX_ATTEMPTS` (all attempts per segment) / `MAX_AUTO_RETRIES` (`reason="auto_retry"`)
9. Segment, project and daily totals → `OVER_SEGMENT_LIMIT` / `OVER_PROJECT_LIMIT` / `OVER_DAILY_LIMIT`
10. Above `require_owner_confirmation_above_credits`, a single-use owner confirmation for that exact
    request and cost is needed → `OWNER_CONFIRMATION_REQUIRED`

**How totals are counted:** pending (reserved/submitted) requests count at their estimate. Finished
requests count at their actual cost if the API reported one, or else at the estimate. Cancelled requests
count as 0. Only never-submitted reservations can be cancelled.

**Authorization of limits:** the last authorized policy is stored in the database.
- Tightening changes (lower limits, turning paid generation off) are accepted automatically and logged.
- Loosening changes (any higher limit, enabling paid generation, a higher confirmation threshold) block all
  paid requests until the owner runs `studio budget authorize` in their own terminal.
- The shipped config (paid generation off, all money limits 0) is the "safe baseline". It needs no authorization.

**Duplicate detection:** a fingerprint of (project, segment, target version, provider, model, parameters).
A double-submit of the same attempt is blocked. A retry after a *failure* is allowed but counted.

## Segment states
`NOT_STARTED → PLANNED → GENERATING → GENERATED → QC_IN_PROGRESS → AWAITING_APPROVAL → APPROVED`,
plus `FAILED`, `CHANGES_REQUESTED` and `REPAIRING` (generating a replacement version).
- Automated code can never move a segment to `APPROVED`. Only `approve()` can, and it needs an owner
  confirmation naming that exact project, segment, version number and SHA-256 hash of the footage.
- Passing automated QC moves a segment to `AWAITING_APPROVAL`. Failing QC moves it to `CHANGES_REQUESTED`.
- **"Validly approved"** means: state is `APPROVED`, a matching human approval record exists, and the file
  on disk still has the approved hash. Editing the state column alone does not unlock anything.
- Segment N can start only if **every** segment 1..N-1 is validly approved.
- Approved footage: it can't be regenerated, no new version can be registered, and the file is set read-only.
  To change it, the owner runs `studio reopen`, which withdraws the approval and locks later segments
  again. The new version then needs a new approval.
- Every version is a new file (`projects/<name>/footage/seg-NN/vN.mp4`). Old versions are never overwritten.

## Owner confirmations: how they work
`confirm_in_terminal()` runs only when standard input is a real interactive console. On Windows this means
checking for a real console handle, because the null device falsely reports itself as a terminal. It shows a
random 6-character code that the owner must type back. Each confirmation:
- names one exact subject,
- can be used once (its nonce is UNIQUE in the database),
- is recorded with the operator's Windows username and a timestamp.

## Enforcement boundaries and limitations (honest)
These safeguards make accidental or automated spending and self-approval **very unlikely, and visible**.
They are **not** impossible to bypass. Specifically:
1. **Same-computer access.** Anything that can run arbitrary code or edit files in this folder could, in
   principle, delete or edit `state/studio.db` (including dropping the append-only triggers), use the
   Python internals that tests use to simulate the owner, or call an API directly without these modules.
   The protection against this is the rules in `CLAUDE.md`, the static tests, and Git history. It is not cryptography.
2. **Terminal tools.** Claude's normal command tool has no interactive console, so it is refused. A tool
   that types into a terminal window the owner has open (for example a "run in terminal" tool) could in
   theory complete a confirmation. `CLAUDE.md` forbids Claude from ever doing this.
3. **Only Python code is guarded.** A future integration written outside `tools/studio`, or one that skips
   `generate_segment()`, would not be guarded. `tests/test_persistence_and_cli.py` fails if any file in
   `tools/` imports networking modules without being added to an explicit, reviewed allow-list. That only
   catches the common ways of doing network calls.
4. **Cost accuracy depends on estimates.** If the provider's real price is higher than the estimate and
   the API doesn't report the actual cost, the recorded spend will be too low. Reconciliation fixes this
   only when actual costs are available.
5. **Stale pending requests** (e.g. after a crash mid-request) keep holding their credits until someone
   resolves them. This is deliberately conservative.
6. **The database is not in Git** (binary, changes constantly). Back it up with `studio backup` or
   `tools\checkpoint`. Losing it loses approval history, but footage files remain.
7. **The daily limit uses the computer's local date.**
8. **Read-only footage files** are a speed bump, not a lock. The hash check is the real detection.

## Database migrations (Phase 4)
- `tools/studio/migrations.py` holds numbered, additive migrations. `db.connect()` applies pending ones in order,
  each in its own transaction. `meta.schema_version` records the current version (now **5**: 2 learning,
  3 research, 4 planning, 5 continuity).
- An existing database is copied to `state/backups/pre-migration-v<N>-<time>.db` before migrating.
- Migrations never drop or rewrite data. Applied migrations are never edited; new ones are appended.

## Learning engine (Phase 4): enforcement boundaries
Full description: `docs/production/LEARNING_ENGINE.md`.
- **Lessons are data.** The learning package (`tools/studio/learning/`) does not call any budget, approval,
  state-machine or file-writing function. A static test enforces this. Retrieved lessons carry an authority notice
  and can't change the SOP, rules, script, claims, budget or gates.
- **Owner-only learning actions** (approve a lesson, promote its scope, accept a check proposal, supersede or retire
  an approved lesson) use the same console confirmation and one-time code as segment approval, bound to the exact
  lesson version.
- **Immutability:**
  - original feedback text can't be updated (trigger);
  - versions, evidence, owner decisions, performance records, retrieval logs and audit rows are append-only;
  - learning rows are never deleted.
- **Synthetic isolation:** writes flagged `synthetic` are refused when the studio root is the real project folder.
  Tests run in temporary folders. Reports label test data.
- **Limitations:**
  - Same-computer access can still edit the database (as in Phase 2).
  - Feedback classification is keyword-based, so the owner confirms meaning.
  - Retrieval is keyword/metadata based, not semantic.
  - Nothing yet *forces* future engines to call retrieval. Contracts exist (`learning/contracts.py`), and gating
    arrives with those engines.
  - The system can't detect defects in video by itself until the Phase 9 QC engine exists.

## Research engine (Phase 5): boundaries
- Schema v3 (migration 3) adds research tables and extends `performance_records`. See
  `docs/production/RESEARCH_ENGINE.md`.
- The research package doesn't call budget, approval, state-machine or file-writing functions (static test). The
  playbook file is written only by the CLI command.
- External content is data. Instruction-like text is flagged. Principles that would change the script, authorize
  claims or touch protected controls are refused at creation.
- The network check allows `urllib.parse`, which only parses URL text and opens no connection. No networking
  module is used in `tools/`. Web research happens through Claude's own tools during sessions, not through studio
  code.
- **Limitations:**
  - The guards use wording patterns: they can over-block harmless phrasing, and could miss cleverly phrased
    violations. Human review of draft datasets stays mandatory.
  - The research quality depends on the sources that were accessible: mostly platform guidance, craft convention
    and abstracts.

## Planning engine (Phase 6): boundaries
Full description: `docs/production/PLANNING_ENGINE.md`.
- **What it is:** `tools/studio/planning/` plans only. It has no networking and no provider calls, and it calls no
  budget or segment-state function.
- **Authorship and rendering:** Claude authors `plan/shot-plan.json`. The code validates it, renders the mega
  context and the overview from it, and compiles segment briefs.
- **Append-only records:** schema v4 adds `plan_versions`, `plan_reviews` and `plan_approvals`.
  `planning_stages` tracks the resumable workflow.
- **Owner approval:** `studio plan approve` is OWNER ONLY. It uses the same console confirmation and one-time code as
  segment approval, bound to plan version + `plan_sha256` + the asset fingerprints. Any change invalidates it.
- **Limitations:**
  - Plan approval is **not yet a gate inside `generate_segment()`**. That arrives in Phase 7.
  - AI reviews (passes B–G) are a second opinion, not proof of a flawless plan.
  - The claim check in the plan validator is a wording pattern, the same as the research guards.
  - Provider limits are unverified until Phase 8, so every brief is `UNVERIFIED_PROVIDER`.
  - Compiler scoping: an instruction missing from even one shot is shown as shot-only. That is correct for what the
    plan says, but plan authors must repeat segment-wide rules on every shot where they apply.

## Continuity engine and pre-generation gate (Phase 7): boundaries
Full description: `docs/production/CONTINUITY_ENGINE.md`.
- **Where the gate runs.** `continuity.gate.assert_ready()` runs inside `generate_segment()` after the approval gate
  and before the budget guard. A failure raises `GateBlocked("PRE_GENERATION_GATE")` before any credit is reserved.
  Every run is logged in `gate_runs`.
- **No bypass inside `tools/`.** A static test asserts that nothing else there calls a provider, and that the gate
  precedes `budget.reserve()`.
- **Schema v5 (append-only):** `asset_approvals`, `continuity_observations`, `observation_acceptances`,
  `generation_briefs`, `continuity_reviews`, `gate_runs`. Plan approvals now also bind the script ledger and the
  settings.
- **Owner-only actions:** asset approval or rejection, observation acceptance and plan approval. They use the same
  console confirmation (single-use nonce, exact subject) and are bound to SHA-256 fingerprints. A changed file or
  record makes the approval stale.
- **Provider capabilities.** Providers expose `capability_profile()`. Unverified profiles block production. The
  simulated provider's profile is marked synthetic and refused in the real studio.
- **Limitations:**
  - Same-computer write access can still edit files or the database. Hashes detect changed files; they do not
    prevent the change.
  - The manifest `approval_status` field is only a convenience copy. Owner records in the database are authoritative.
  - Several deterministic checks rely on recorded structured fields or simple wording (left/right screen sides,
    product-attributed reasons), so the AI reviewer and the owner remain essential.
  - No real footage has been inspected yet. Frame and audio understanding is Phase 9.

## Revana provider (Phase 8): boundaries
Full description: `docs/production/PROVIDER_INTEGRATION.md`.
- **One network module.** `tools/studio/revana/transport.py` is the only module that opens connections. The static
  test allow-lists it by exact path.
  - It uses HTTPS only.
  - Credentials go only to `api.revana.si`.
  - Authenticated calls never follow redirects.
  - Downloads go only to allow-listed result hosts, without credentials, size-capped and written atomically.
- **Providers.** `RevanaVideoProvider` and `RevanaImageProvider` subclass `GenerationProvider` and do not override
  `submit()`.
  - They are reached only through `generate_segment()`, `resume_generation()` and `generate_reference_asset()`.
  - The client exposes fixed documented endpoints only; there is no generic request tool.
  - A static test checks that nothing else calls `create_task`.
- **Spending safety:**
  - The request intent is persisted before submission, and the task id the moment it returns.
  - Create-task is never retried automatically.
  - An uncertain outcome holds the reservation and blocks further generation until the owner reconciles it.
  - Status polling, which is harmless to retry, uses bounded backoff and a rate limit below the documented limit.
- **Configuration.** Credentials come from `.env` or the environment and are loaded by the process, never by Claude.
  Errors are redacted.
- **Limitations:**
  - Speech, music, split and upscaling are offline-tested and price-checked, not yet run for real.
  - Revana documents no idempotency, so an uncertain submission needs human reconciliation.

## Spending authorization (OD-011, 2026-11-24)
- **How limits are authorized.** `BudgetGuard._authorization_status` accepts a loosened `budget.json` when it is
  identical to an active owner decision (`topic: standing_spending_limits`, `limits: {…}`) in
  `config/owner_decisions.json`. It records the authorization with channel `owner-decision:OD-…`. Terminal
  authorization still works; tightening is accepted automatically; anything looser than the decision is blocked.
- **Cost notice.** `pipeline.cost_notice()` prints and stores (`spending_notices`, schema v7) an informational notice
  before every reservation, then proceeds. A blocked reservation is stored as `blocked:<code>`.
- **Balance check.** Revana providers check the live balance against the estimate before any upload or submission.
- **Limitation.** The owner-decision file is Claude-writable. Its integrity rests on the rule (recorded only from the
  owner's explicit words) and on the Git history, not on a cryptographic check.

## Inspection, QC and repair (Phase 9): boundaries
- `tools/studio/inspection/` measures actual footage (FFmpeg), transcribes locally (Faster Whisper, offline), records
  AI/human reviews bound to frames, builds the QC report for the existing state machine, plans and executes repairs.
  Full spec: `docs/production/INSPECTION_ENGINE.md`.
- **Gates added:** approval refused with open blocking QC defects (`segments.py`); `previous_qc` in the continuity
  gate; owner terminal confirmation for human verdicts and defect resolutions (`defects.py`, `review.py`).
- **Paid repairs:** only `pipeline.generate_repair` (gates, OD-011 cost notice, budget guard reason `repair`) or
  `generate_segment`; no CLI. Local edits (levels 1-2) are free and never touch the source version.
- **No network:** the inspection package imports no network modules; the model loads with `local_files_only` and
  `HF_HUB_OFFLINE=1`. The one-time model download happened outside `tools/` (owner-authorized).
- **Limits:** no continuous video/audio understanding; speaker/voice/emotion/lip-sync are human checks; Revana targeted
  repair is not live-verified.

## Multi-model intelligence (Phase 10): boundaries
- `tools/studio/multimodel/`: roles, router, strict schemas, bundles, data policy, a separate USD budget, the OpenAI
  Responses adapter (offline-tested; disabled), runner, integrations, arbitration, manual export/import, read-only
  services and evaluation. Full spec: `docs/production/MULTI_MODEL_ENGINE.md`.
- **Gates:**
  - the owner data grant (default deny);
  - the reasoning budget (disabled; owner-set limits; cost notice);
  - result validation (schema + role rules);
  - continuity gate check `model_review_findings` (unresolved major arbitration findings block generation).
- **No new network module;** both OpenAI adapters use the existing reviewed transport (now also form POST, SSE
  streaming and a one-time 127.0.0.1 OAuth callback listener). No SDK is installed.
- **Sign in with ChatGPT** (`chatgpt_plan.py`) is the primary GPT connection: tokens in `secrets/` (git-ignored;
  Claude denied), a usage-limit pause, no paid fallback, no model substitution.
- Claude Code's own model calls never pass through this adapter.

## Visual production dashboard (Phase 11): boundaries
- `tools/studio/dashboard/`:
  - `server.py`: the stdlib HTTP server on 127.0.0.1, the ONLY network listener besides the transport, on the
    allow-list;
  - `api.py`: views and owner actions that call the existing services;
  - `tasks.py`: the durable queue (migration v11);
  - `worker_ops.py`: local work only;
  - `static/`: the UI (text-only rendering, strict CSP).
- **Owner decisions:**
  - `human.confirm_in_browser` covers a session from a one-time launch link of a dashboard that the owner started in
    their own terminal; `--synthetic-owner` exists for synthetic studios only;
  - consolidated segment approval uses `human.derive` and keeps every existing guard;
  - all actions are audited in `dashboard_actions` (append-only).
- **No spending path:** the dashboard never calls Revana or a model. Creative, paid and GPT work is queued for Claude
  (controller tasks) and runs through the pipeline.
- Details: `docs/production/DASHBOARD_SECURITY.md` and `docs/production/DASHBOARD_GUIDE.md`.

## Editing, delivery and controller execution (Phase 12): boundaries
- `tools/studio/delivery/`:
  - `timeline.py`: an exact rational timeline from approved versions;
  - `assemble.py`: FFmpeg stream copy or a controlled encode, atomic outputs, assembly records and lifecycle;
  - `final.py`: full-ad checks, the review package, owner final approval, export with an audit report;
  - `audio_post.py`: an opt-in mix plan;
  - `composition.py`: reviewed-template manifests, a deferred HyperFrames adapter and a simulated test adapter.
- `tools/studio/controller/`:
  - `adapter.py`: manual queue (default), mock (tests) and the official `claude -p` adapter, disabled until owner
    authorization;
  - `production.py`: start/pause/stop and the next-safe-step rules.
- Migration v12 adds:
  - queue leases (`lease_owner`, `lease_expires_at`, `heartbeat_at`);
  - `assemblies`, `assembly_events`, `final_decisions`, `delivery_exports`;
  - `production_control`, `production_events`, `controller_runs`.
- No new network module. The controller adapter starts a local process only when authorized.

## Git checkpoints
Before any major system modification, run `tools\checkpoint "what is about to change"`. It commits
everything `.gitignore` allows, refuses if a secret-looking file is staged, and backs up the state
database. To see the history: `git log --oneline`. Nothing is ever pushed. The repository has no remote.
