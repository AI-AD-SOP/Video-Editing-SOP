# ROADMAP

Legend: `[x]` done · `[ ]` not started · `[~]` in progress
Rule: a new phase starts only after the owner explicitly approves it. Record the approval date below.
On 2026-11-23 the owner replaced the original 9-phase outline with the 14-phase plan below. The original outline's
items were carried over into the new phases (mapping at the end). Phases 1-2 are unchanged history.

## Phase 1 — Project foundation  `[x]` (completed and approved 2026-11-23)
- [x] Inspect project directory (was empty)
- [x] Create folder structure and purpose docs
- [x] Write `CLAUDE.md`, `README.md`, `ROADMAP.md`, `CHANGELOG.md`
- [x] Create `.gitignore`, `.env.example`, `config/budget.json` (paid calls disabled)
- [x] Create protected rule files in `.claude/rules/`
- [x] Set up memory files (`memory/`)
- [x] Check dependencies and report (no installs)

## Phase 2 — Dependencies and safety enforcement  `[x]` (completed 2026-11-23; approved by owner 2026-11-23)
- [x] Installed and verified Python 3.12.10, pip 25.0.1, Git 2.56.1, FFmpeg/FFprobe 9.1 (see `docs/SETUP.md`)
- [x] Project virtual environment `.venv` (stdlib only, no third-party packages)
- [x] Local Git repo (no remote), ignore rules verified, baseline commit `f6b7da0`
- [x] Checkpoint process: `tools\checkpoint "message"` (commit + state backup, refuses secrets)
- [x] Language decision: Python (see `memory/decisions.md`)
- [x] Budget guard `tools/studio/budget.py` (limits, reservations, duplicates, retries, authorization, reconciliation)
- [x] Segment state machine and approval gate `tools/studio/segments.py`
- [x] Owner confirmation flow `tools/studio/human.py` (real console + one-time code)
- [x] Mandatory entry point `tools/studio/pipeline.py` and provider base class
- [x] Spend ledger: SQLite tables `budget_transactions`, `budget_decisions`, `reconciliations` (replaces the planned ledger.json)
- [x] `studio` command-line tool
- [x] 59 automated tests, all passing (simulated providers only)
- [x] Docs: `docs/ARCHITECTURE.md` (incl. enforcement limits), `docs/SETUP.md`
- [x] Owner ran `studio terminal-check` in their own terminal: OK (real console path verified)
- [x] Owner approved the path/terminology update to two protected rule files (applied, see CHANGELOG)

## Phase 3 — Advanced SOP integration  `[x]` (completed 2026-11-23; approved by owner 2026-11-23)
- [x] Located official SOP (PDF, not .md); registered version 2.0 + SHA-256 in `config/sop.json`; integrity check
      `studio sop verify`; generation blocked if the SOP is missing/changed; no duplicate copies
- [x] Read all 16 pages incl. Appendices A and B (text extraction; PDF has no images)
- [x] Requirements traceability: 168 requirements in `docs/sop/requirements.json` → `REQUIREMENTS_TRACEABILITY.md`
      (22 enforced, 31 validator-ready, 53 partial, 38 specified, 24 pending), honesty checked by tests
- [x] SOP issues report `docs/sop/SOP_ISSUES.md` (ambiguities, tensions, missing capabilities, risks)
- [x] Operating procedure, lifecycle, mega context, data, continuity, reasoning, QC, learning and creative-provider
      specifications in `docs/production/`
- [x] Templates: mega context (12 SOP sections + all requested topics), segment brief, review record, project record
      skeletons (`templates/project/`)
- [x] Deterministic validators: script ledger, asset manifest (hash/stale/approval/derivation), claims holds, shot plan
      (fields, IDs, links, coverage, exact text/speaker, durations, segments, final padding, wardrobe/prop/day logic),
      mega context sections (`tools/studio/validation.py`, `project.py`); `studio validate <project>`
- [x] Continuity records (planned vs observed, evidence-linked) and transition check (`tools/studio/continuity.py`)
- [x] QC report validation with computed outcome; wired into the state machine (`tools/studio/qc.py`)
- [x] Downstream revalidation after an earlier segment changes (SOP §12)
- [x] Resume support `studio next <project>` (`tools/studio/status.py`)
- [x] Provider-neutral creative planning interface (`tools/studio/creative.py`), no external provider connected
- [x] Everwell knowledge structure (`knowledge/everwell/`), all unsupplied facts marked UNKNOWN
- [x] 136 tests passing (59 Phase 2 + 77 Phase 3; fictional fixtures only)
- [x] Owner decisions recorded 2026-11-23 as OD-001…OD-009 (`config/owner_decisions.json`); still open: I-04, I-06, I-09, I-10

## Phase 4 — Persistent learning and memory engine  `[x]` (completed 2026-11-23; approved by owner 2026-11-24)
- [x] Owner decisions applied: 9:16/480p preflight checks with owner-approved exceptions; claim substantiation +
      clearance; downstream revalidation of **all** later segments (OD-007); creative-overview template (OD-003)
- [x] Migration framework (`tools/studio/migrations.py`), schema v2, automatic pre-migration backup, no data loss
- [x] Learning database: feedback (immutable original text), generation records, defects, repairs (verified outcomes),
      successes, lessons + versions + evidence + links + owner decisions, performance records, tasks, applications,
      retrieval log, check proposals, audit history
- [x] Scopes: universal, Everwell, project, generator (model-version aware), preference (explicit vs inferred),
      performance (metrics only)
- [x] Feedback intake + conservative classifier with recorded uncertainty; CLI `studio feedback …`
- [x] Lesson lifecycle (proposed → under_evaluation → validated → approved; superseded/retired/rejected), evidence
      rules, duplicate and conflict detection, owner approval/promotion via console confirmation
- [x] Context-aware retrieval (`studio learning context`), application tracking, critical-lesson enforcement,
      recurrence tracking, escalation into proposed checks
- [x] Learning report (`studio learning report`), "no data" when no data
- [x] Integration contracts for 11 lifecycle stages (`learning/contracts.py`); engines consume them in later phases
- [x] 176 tests passing (138 existing incl. Phase 3 updates + 38 new; synthetic data only)
- [ ] Real production feedback (arrives with the first real Everwell project)

## Phase 5 — Advertising research and creative intelligence  `[x]` (completed 2026-11-24, awaiting owner review)
- [x] Migration v3: research sources, ad records, time-coded observations, findings, principles, evidence links,
      contradictions, versions, objectives; performance_records extended for campaign analytics
- [x] Guards: attribution, access/inspection honesty, evidence types, metric definitions, no success-by-popularity,
      confidence caps, no script changes, no claim authorization, injection flagging, dedup
- [x] Retrieval shared with Phase 4 (`studio learning context` returns lessons + research; influence tracked)
- [x] `ad-researcher` agent + `ad-research` skill; `studio research …` commands
- [x] Research pilot (real, 2026-11-24): 41 sources (25 full text, 14 partial, 1 snippet, 1 blocked), 61 findings,
      35 principles (14 high / 17 medium / 4 low), 1 ad inspected by 9 sampled frames; dataset in Git
- [x] Generated Everwell creative playbook (`knowledge/everwell/creative-playbook.md`)
- [x] 205 tests passing
- [ ] Everwell proprietary data (approved/rejected ads, analytics) — owner to supply when available

## Phase 6 — Mega context generation engine  `[x]` (completed 2026-11-24; approved by owner 2026-11-24)
- [x] Migration v4: plan versions, planning stages, plan reviews A–G, plan approvals (append-only); research
      `priority`/`collection` fields and local-media fields on ad records
- [x] Intake (`studio plan init / ingest-script / register-asset`): read-only fingerprinted inputs, style reference
      recorded as style-only, script → persistent line IDs with speakers, stage directions and ambiguities
- [x] Mandatory knowledge retrieval (16 base queries + per-scene) with recorded applications/exclusions
- [x] Plan schema 2 (one structured `plan/shot-plan.json`): interpretation, creative direction, style / character /
      development / chronology / environment / product / audio bibles, scenes, detailed shots, segments, transitions
- [x] Deterministic validation (pass A) incl. script integrity, continuity, chronology, claims, knowledge, staleness,
      boundary/transition consistency; production-only blockers kept separate
- [x] Independent multi-pass critique B–G (`plan-reviewer` agent), max 3 iterations, recorded in `plan_reviews`
- [x] Rendered master mega context + index + concise owner overview, stamped with the plan fingerprint
- [x] Provider-independent segment compiler: essential vs supporting, shot-only instructions scoped per shot,
      conflicts block, never truncates; briefs in `plan/briefs/`
- [x] Owner plan approval command bound to plan version + asset fingerprints (`studio plan approve`, OWNER ONLY);
      readiness report; `studio plan status` resumes after context loss
- [x] Synthetic demo (`examples/demo-studio/`, Hearthstone Tea, not Everwell): plan v1 → v3 after two independent reviews
- [x] Resilia benchmark: permanent priority source registered; pass 1 (2 ads, 15 sampled frames) imported;
      `knowledge/advertising/collections/resilia.md`; `studio research ingest-video` for owner-supplied files
- [x] 238 tests passing (33 planning tests, including deliberately broken plans); SOP hash verified unchanged
- [x] Owner reviewed and approved Phase 6 (2026-11-24). Owner-only `studio plan approve` is never run by Claude
- [x] Phase 6 weaknesses found by the demo were fixed in Phase 7 (instruction scopes, structured fallback splits)

## Scheduled research
- [ ] **Resilia full pass** — after the Phase 9 multimodal QC engine works: audio + transcript-timed shot lists for every
      animated long-form Resilia ad (owner-supplied MP4s via `studio inspect reference <file> --advertiser Resilia --collection resilia`).
      See `knowledge/advertising/collections/resilia.md`.

## Phase 7 — Logical reasoning and continuity engine  `[x]` (completed 2026-11-24; approved by owner 2026-11-24)
- [x] Phase 6 fixes:
  - explicit instruction scopes (universal → transition) with inheritance and mandatory-never-overridden;
  - structured fallback splits that require a complete continuity contract.
- [x] Migration v5:
  - asset approvals, observations, owner acceptances, generation briefs, continuity reviews, gate runs (append-only);
  - plan approvals now bind the script ledger and settings.
- [x] Continuity state model: intended / planned shot / planned segment / observed / human-confirmed / unknown /
  intentional, with persistent entity IDs, and off-screen state and held props carried forward.
- [x] Transition contracts for every shot, segment and fallback-split boundary; classification-driven checks
  (12 classes).
- [x] Deterministic reasoning:
  - wardrobe/grooming, time, location, position, screen direction, props (disappear/duplicate/transfer), lighting,
    ambience;
  - dialogue (missing/repeated/reordered/split), unfinished actions, cause and effect, product introduction,
    permanent identity, product-attributed change, music and voice.
- [x] Discrepancy classification (8 classes, with a reason each; protected areas never softened).
- [x] Evidence-based observations:
  - 9 methods; drafts start all-unknown; planned values never assumed;
  - `ObservationSource` interface for Phase 9;
  - owner acceptance bound to the exact plan adjustments.
- [x] **Mandatory pre-generation gate** inside `generate_segment()` (18 checks, logged); segment 1 needs no previous
  footage; reference-asset profile avoids circular approvals.
- [x] Owner asset approvals (`studio asset approve`) + plan approval enforced as gates; stale on any change; manifest
  field alone does not count.
- [x] Provider-independent reference selection (ending frame only for same-moment continuations; essential refs
  never dropped).
- [x] Continuity-aware briefs:
  - actual previous ending, adjusted opening, contracts, scoped instructions, references;
  - mandatory lesson retrieval with recorded decisions, research (advisory);
  - recorded sources; stale briefs refused.
- [x] FFmpeg transition preview (direct cut, originals untouched) and ending-frame extraction.
- [x] Downstream impact and stale-record reports; restart reconstruction (`studio continuity status`, `studio next`).
- [x] `continuity-reviewer` agent + `continuity` skill; `creative-director` extended (scopes, fallback splits).
- [x] HyperFrames documentation-only compatibility assessment (`knowledge/video-production/hyperframes-assessment.md`).
- [x] Synthetic demonstration (21 scenarios): `examples/demo-studio/reports/phase7-continuity-demo.md` (from
  `tests/demo_phase7.py`); demo plan v4/v5.
- [x] Tests: 46 new Phase 7 tests (scopes, reasoning, observations, gate, approvals, bypass attempts, integration,
  preview); every existing pipeline test now passes through the real gate.
- [x] Owner approved Phase 7 (2026-11-24). Its limitations (review findings, claim clearance, rigid reference rule) were
  fixed at the start of Phase 8.

## Phase 8 — Kie AI integration  `[~]` (Stage A completed 2026-11-24; Stage B needs separate owner approvals)
**Stage A (offline): done.**
- [x] Phase 7 fixes:
  - **mandatory resolution of MAJOR/BLOCKER review findings** for the current plan version (re-review or owner
    decision; protected areas cannot be waived);
  - **claim clearance** behind the owner confirmation (claim text + evidence files + authorization + script
    version; a file field never clears);
  - **flexible reference selection** (frame, short excerpt, or the whole previous segment only on explicit request;
    cost-aware).
- [x] Official docs researched 2026-11-24: Seedance 2.5 (+ Flash/Draft), task detail, credits, uploads,
  download-url, pricing, Nano Banana Pro. Registry config/providers/revana.json, with documented / not_documented /
  conflicting status and live_verified=false.
- [x] OD-010 recorded: Seedance 2.5 preferred; no silent model, resolution or strategy changes.
- [x] OD-071 (2026-12-21): Revana selectable per project; one live 4 s clip verified.
- [x] OD-074 (2026-12-22): Revana is the only provider for all media. The notes below keep the old name as history.
  References, dialogue, single-shot repairs and picture-only edits all worked live (2026-12-22).
- [x] Secure credentials: .env or environment only; owner-only hidden-input studio provider set-key; redaction;
  key sent only to the Kie hosts over HTTPS; no redirects on authenticated calls.
- [x] Single reviewed network module tools/studio/revana/transport.py (exact-path allow-list in the static test).
- [x] Kie client (fixed endpoints only), video provider and image provider, all through the central pipeline.
  Additional gate checks: provider_request, no_unresolved_tasks, review_findings.
- [x] Mode selection (text / first frame / first+last / multimodal), with conflicts and alternatives instead of
  silent combination.
- [x] Prompt compiler (exact dialogue verified present, scoped instructions, numbered references, actual previous
  ending, lessons); never truncated.
- [x] Conservative cost estimates (reference-video billing, automatic duration at the maximum, 30-day pricing
  freshness; credits vs USD).
- [x] Persistent tasks (intent before submission, task id stored immediately, events), bounded backoff and rate
  limiting, uncertain-submission state + owner reconciliation, restart recovery (
esume_generation).
- [x] Uploads (validated, hashed names, reuse within the 24 h retention, refresh) and downloads (allow-listed hosts,
  no auth, atomic, size cap, FFprobe technical check, last-frame evidence).
- [x] Generation records for learning; repair task categories with required scope (repair engine = Phase 9).
- [x] Reference-asset generation entry point (gated, budgeted, registered unapproved); voice capabilities
  documented.
- [x] 36 offline Kie tests + end-to-end simulated production request.
**Stage B (live): NOT started. Needs separate owner approvals:**
- [x] Owner configured the key (`studio provider set-key`), 2026-11-24 (stored in `.env`; shown only as ****f742)
- [x] Owner-authorized read-only account check, 2026-11-24 15:15 UTC: authentication OK; balance 197,181.65 credits on
  two consecutive calls (no credits used). This is connectivity only; **no video has been generated**
- [x] **Done 2026-11-24.** One Seedance 2.5 request, 112 credits, technical pass; first download blocked by the undocumented host, then recovered. Originally planned as an owner-approved paid smoke test: 4 s, 480p, 9:16, text-to-video, 112 credits expected, cap 150 credits.
  Afterwards record the result host, output pixels/fps and actual credits, and set live_verified.

## Phase 9 — Quality control and selective repair engine  `[x]` (completed 2026-11-24; approved by owner 2026-11-24)
- [x] Local dependency evaluation; Faster Whisper `small.en` installed (owner-authorized; CPU INT8, English, offline)
- [x] Inspection layers: technical (ffprobe/FFmpeg), audio, shot boundaries vs plan, targeted frames + contact sheets
- [x] Interchangeable local transcription + exact dialogue verification (confidence-graded; primed verification pass)
- [x] Fingerprinted cached inspection runs (migration v8), resumable after restart
- [x] Structured QC defects, AI/human review records bound to evidence, consolidated QC report into the state machine
- [x] QC approval gate (`QC_DEFECTS_OPEN`) and pre-generation check `previous_qc`
- [x] Transition inspection (direct-cut preview, join frames, measurements, dialogue boundary, measured observations)
- [x] Least-destructive repair planner (levels 1-6), Kie targeted repair requests, `pipeline.generate_repair`
- [x] Precise local replacement, join inspection, preserved-footage SSIM, re-inspection loop, bounded attempts, learning
- [x] Reference-ad analysis (research DB only; no competitor script text stored)
- [x] `studio inspect …` CLI, `qc-reviewer` agent, `quality-control` skill, owner review report
- [x] Real offline inspection of the Phase 8 smoke video; controlled defect demo
      (`examples/demo-studio/reports/phase9-qc-demo.md`)
- [x] Tests: `tests/test_inspection.py` (33); full suite re-run; docs + traceability (185 requirements)
- [ ] Not done here (needs the owner): live Kie targeted-repair verification (no credits in Phase 9); Resilia full pass
      (needs owner-supplied MP4s); transcription accuracy on real Everwell dialogue (needs real footage)

## Phase 10 — GPT and Claude multi-model integration  `[~]` (Stage A authorized by owner 2026-11-24)
- Owner (2026-11-24): Phase 9 complete; Phase 10 Stage A authorized. Stage A = research, interfaces, offline tests, manual alternative, report, checkpoint.
  No paid API requests, no Kie credits, no proprietary materials sent to OpenAI, no new credentials. Stage B (live
  OpenAI connectivity) and Phase 11 each need separate owner approval.
- Specification: `docs/history/Phase_10_GPT_Claude_Integration.md` (18 numbered sections; SHA-256 `99e1ee8b…fe4195`).
  Completion is tracked against its section numbers here, never from chat context alone.
- Stage A completed 2026-11-24 (offline). Status per specification section:
  - [x] 1 Official docs researched with dated citations (`knowledge/models/openai-api-research.md`); registry
        `config/providers/openai.json`; primary `gpt-6.2-sol`, economical `gpt-6.1-terra`, escalation `gpt-6.2-astra`;
        no native video; no Responses-API audio; ChatGPT subscriptions are not an API route (Codex sign-in only)
  - [x] 2 Role/route architecture (`multimodel/roles.py`, `router.py`, `config/model_routing.json`)
  - [x] 3 OpenAI Responses adapter through the existing reviewed transport; separate `OPENAI_API_KEY`; offline tests only
  - [x] 4 Default-deny data grants; minimal hashed bundles; `store:false`; injection flags
  - [x] 5 Separate USD reasoning budget (disabled, $0), cost notices, reconciliation, no re-buy of uncertain calls
  - [x] 6 Plan drafting role + adoption via deterministic validation (script byte-for-byte)
  - [x] 7 Independent critique + arbitration + gate check `model_review_findings`
  - [x] 8 Prompt specialist + bound prompt override in the Kie request builder
  - [x] 9 Visual QC bundles from Phase 9 frames; evidence-bound validation; AI records + suspected defects only
  - [x] 10 Audio stays local; boundaries documented
  - [x] 11 Repair advice validated against the Phase 9 hierarchy (no paid repair)
  - [x] 12 Reference-ad role (no competitor text; research DB only when permitted)
  - [x] 13 Strict schemas + validator; migration v9; persistence and restart
  - [x] 14 Manual export/import (`exports/`); read-only dashboard services
  - [x] 15 Benchmark with ground truth; deterministic baseline measured (7/10 seeded found by code); model metrics
        await real responses
  - [x] 16 `tests/test_multimodel.py` (18 tests) + full suite
  - [x] 17 Docs, traceability, decisions, skill/agents
  - [x] 18 Completion report; Stage B proposal (`docs/production/PHASE10_STAGE_B_PROPOSAL.md`)
- [x] Owner-requested investigation (2026-11-24): use the owner's ChatGPT Plus plan via OpenAI's official "Sign in
      with ChatGPT" plan usage instead of API credits. Findings + recommendation:
      `knowledge/models/chatgpt-siwc-research.md`. Browser automation of chatgpt.com / per-video ChatGPT projects: not
      recommended (spec section 1; SIWC cannot create ChatGPT projects). Owner preference recorded: gpt-6.2-sol, effort
      medium (to be confirmed on the account).
- [x] Sign in with ChatGPT "plan usage" integration built offline (owner-authorized 2026-11-24): browser OAuth + PKCE,
      protected token storage, refresh/rotation, logout/revocation, model discovery, ChatGPT-plan provider as the
      primary GPT connection (gpt-6.2-sol, effort medium, never substituted), streaming, usage-limit pause, no paid
      fallback, commercial-use gate, call caps, automatic routed `consult`, local conversation records (migration
      v10), CLI, `tests/test_chatgpt_plan.py` (12). Guide: `docs/production/CHATGPT_SIGN_IN_GUIDE.md`. Never signed in.
- [x] Live verification (owner-authorized 2026-11-24; owner signed in): 5 of 6 allowed requests, fictional only,
      $0 API, no Kie. gpt-6.2-sol available; medium effort and strict JSON accepted; images accepted; all 3 seeded
      plan errors found; one real defect missed by code found (L014 presence); detailed mega-context draft kept the
      script byte for byte but was not adoptable as-is; dense-frame visual check matched human ground truth.
      Report: `docs/production/PHASE10_LIVE_VERIFICATION.md`
- [ ] Not live-verified yet: token refresh round trip, usage-limit behaviour, logout/revocation (offline-tested)

## Phase 11 — Visual production dashboard  `[x]` (authorized 2026-11-24; completion approved by owner 2026-11-24)
- Owner (2026-11-24): Phase 10 complete; Phase 11 authorized. Spec: `docs/history/Phase_11_Visual_Production_Dashboard.md` (17 sections; SHA-256 `78b320db…123631`).
  No Kie credits, no paid OpenAI requests, no additional ChatGPT inference, no real Everwell material, no new installs,
  no HyperFrames, no Phase 12 without approval.
- Built 2026-11-24 (offline; awaiting owner review). Status per specification section:
  - [x] 1 Scope: local browser dashboard connected to the existing services (no duplicate production logic)
  - [x] 2 Baseline verified (c2fe069, 392 tests); architecture = stdlib HTTP server + JSON API + static UI + durable
        queue (migration v11: `dashboard_tasks`, `dashboard_task_events`, `dashboard_actions`)
  - [x] 3 `studio dashboard` opens the browser with a one-time sign-in link; port fallback; Ctrl+C stops; restart-safe
  - [x] 4 Loopback only, Host/Origin/CSRF, HttpOnly SameSite cookie, owner capability only from the owner's own
        terminal, `human.confirm_in_browser`; threat model `docs/production/DASHBOARD_SECURITY.md`
  - [x] 5 Navigation: Home, Projects, Review queue, Work queue, Knowledge, Model activity, Spending, Settings
  - [x] 6 Project creation, script + reference upload (originals preserved, script locked), asset approve/reject
  - [x] 7 Character sheet / asset review and creative plan + mega context review with approve or change request
  - [x] 8 Segment review: 9:16 player with Range seeking, dialogue check, defects/frames that seek, evidence kinds
        labelled, never a green pass for unverified checks
  - [x] 9 Verbatim feedback; ONE consolidated approval (checks + defect resolutions + approval + observation),
        version-bound, stale/replay/duplicate safe, audited
  - [x] 10 Queue: local worker runs inspection/QC/preview/free repairs/plan rendering; Claude tasks wait for a Claude
        session (`studio tasks next`); `claude -p` verified installed but NOT enabled (needs owner authorization)
  - [x] 11 Spending: Kie, paid OpenAI API and ChatGPT-plan counts separately, from real configuration
  - [x] 12 Model activity view; bounded targeted plan completion (`multimodel/plan_completion.py`); approximate-target
        QC tolerance (`config/qc_tolerances.json`). Tested with simulated results only (no subscription calls)
  - [x] 13 Repair panel with before/after comparison
  - [x] 14 Knowledge view (lessons, principles, reference ads incl. Resilia)
  - [~] 15 Final review shows validly approved segments; assembly/export is Phase 12
  - [x] 16 `tests/test_dashboard.py` (34), `tests/test_plan_completion.py` (9), demo studio `examples/dashboard-demo`
        (`tests/demo_phase11.py`), real screenshots `docs/production/dashboard-screenshots/`
  - [x] 17 Docs: `DASHBOARD_GUIDE.md`, `DASHBOARD_SECURITY.md`, traceability P11-01…14, CLAUDE.md, decisions

## Phase 12 — Automated editing, HyperFrames evaluation and dashboard execution  `[~]` (authorized by owner 2026-11-24)
- Owner (2026-11-24): Phase 11 complete; Phase 12 authorized. Spec: `docs/history/Phase_12_Automated_Editing_and_HyperFrames.md` (14 sections;
  SHA-256 `ae09c3f8…a3a2f9`). Offline implementation + documentation research only. NOT authorized: installs
  (HyperFrames or other dependencies), live Claude runner calls, Kie credits, ChatGPT inference, paid API requests,
  Everwell material. Installation needs a pinned proposal and separate owner approval. No Phase 13 without approval.
- Built 2026-11-24 (offline; awaiting owner review). Status per specification section:
  - [x] 1 Requirements honoured (480p 9:16, no captions/music/end cards by default, script and approved footage
        preserved, gates unchanged)
  - [x] 2 Baseline verified (f954a5c, 435 tests); assembly lifecycle + versioned timeline/delivery manifests;
        migration v12 (backup first); stale invalidation; history kept
  - [x] 3 Frame-accurate timeline compiler (rational, decoded frame counts, VFR, mixed rates incl. the real
        97/24 s smoke clip, dialogue accounting, dry-run preview)
  - [x] 4 FFmpeg stream copy (decoded-frame identity verified) or one controlled encode (SSIM measured);
        no upscaling; atomic outputs
  - [x] 5 Join measurement against transition contracts; join previews; no effects to hide joins
  - [x] 6 Opt-in audio mix plan (bounded; proposal only); loudness review target (configurable, not a platform
        claim); local re-transcription vs ledger
  - [x] 7 HyperFrames researched from official sources; pinned proposal
        (`docs/production/HYPERFRAMES_INSTALL_PROPOSAL.md`); NOT installed (recommendation: not yet)
  - [x] 8 Composition manifests + reviewed templates + deferred HyperFrames adapter + simulated test adapter
  - [x] 9 Full-ad QC, final review package, owner final approval bound to bytes + inputs, export + audit report
  - [~] 10 Official `claude -p` researched (`knowledge/models/claude-code-headless-research.md`); mockable
        adapter built and tested with a FAKE runner only; OFF until owner authorization; manual queue documented.
        Live execution NOT verified.
  - [x] 11 Production control (start/pause/stop/resume), leases + heartbeats, restart reconciliation, uncertain paid
        tasks never re-run, usage-limit pause, dashboard controls
  - [x] 12 Final approval writes an evidence-bound learning record (creative approval only); Resilia unchanged
        (no new reference media supplied)
  - [x] 13 Tests: test_delivery (19), test_controller (17), test_dashboard_delivery (6); demo `tests/demo_phase12.py`
        -> `examples/delivery-demo` (real local TTS + real local transcription); screenshots 12-16
  - [x] 14 Docs: DELIVERY_SPEC, CONTROLLER_EXECUTION, HYPERFRAMES_INSTALL_PROPOSAL, guide, security, CLAUDE.md,
        architecture, traceability P12-01…16, decisions D-0060…D-0064

### Earlier Phase 12 outline (kept for reference)
- [ ] Assembly manifest from validly approved versions only; FFmpeg concat; final QA; export-bound owner approval;
      delivery bundle and archive
- [ ] **HyperFrames sandboxed local evaluation** (owner approval required). Potential future integration, NOT
  operational. Scope:
  - overlays/end cards rendered to image sequences and composited by our FFmpeg code;
  - never re-encode approved segments;
  - no HeyGen cloud, skills, plugins or paid features.

  Checklist in `knowledge/video-production/hyperframes-assessment.md`.

## Workflow alignment (chat-first, OD-012/OD-013) `[x]` (owner instruction 2026-11-24; not a new phase)
- Owner: `Everwell_Claude_Code_Master_Workflow.md` is the authoritative description of how this system is operated. File: `Everwell_Claude_Code_Master_Workflow.md` (SHA-256 `30d0c494…0ff93b`).
- [x] Plan approval replaced by the internal readiness decision in code (gate, status, production control)
- [x] Chat-origin approvals (hook + HMAC log + `human.confirm_from_chat`); `studio review …`; one bundled
      segment approval
- [x] Rejection → exact words + failed-repair evidence; approval → repair succeeded + lesson evidence + success
      record; cross-project retrieval tested
- [x] Segment-only delivery (`studio deliver`); final assembly optional
- [x] Tests (`test_chat_workflow.py`) + offline end-to-end demo (`tests/demo_chat_workflow.py` →
      `examples/chat-workflow-demo/report.md`)
- [x] Chat hook registered in `.claude/settings.json` at the owner's explicit request (2026-11-24, commit 9121801);
      live-verified 2026-11-25: the owner's message "Test message" was recorded by the hook (source=hook, MAC verified)
- [x] OWNER: state standing spending limits once (OD-011), before the first paid Everwell generation

## Phase 13 — Complete Everwell advertisement testing  `[ ]`
- [ ] First full real Everwell project end to end (owner-supplied script, assets, claims)

## Phase 14 — Performance optimization  `[~]` (owner request 2026-12-01, OD-044)
- [x] Measured where segment time goes (planning/review loops, not Kie renders)
- [x] Fast segment loop: per-segment bundles, one review round, GPT writes prompts (`docs/production/FAST_SEGMENT_LOOP.md`)
- [x] Environment lock for returning places; natural-cut validator and prompt rule
- [ ] Verify the 8-10 min target on the next ad's first segments (record actual times)

## Architectural dependencies that may require adjusting the order
- **D-1** Owner-controlled asset/plan approvals and preflight-as-gate (Phase 7) must exist **before** the first paid
  generation (Phase 8), including character-sheet generation.
- **D-2** The SOP requires a boundary preview before each owner review (SOP §09). That needs a small FFmpeg tool in
  Phase 9, before full assembly (Phase 12) and before the first real multi-segment review.
- **D-3** Verified provider limits (Phase 8) determine segment durations and prompt-size limits used by the brief
  extractor (Phase 6). Phase 6 must treat them as unknown, or a read-only documentation check of Kie AI can be pulled
  forward (no API calls).
- **D-4** The learning engine (Phase 4) runs before real production data exists. It will be built and tested on
  synthetic records and then validated during Phase 13.
- **D-5** Since Phase 11, approvals can also be given in the local dashboard (owner-started session only); the console
  `studio approve` flow remains available.

## Mapping of the original outline (preserved history)
| Original | Now |
|---|---|
| Phase 3 SOP & knowledge intake | Phase 3 (done) + Phase 4 (lesson capture) |
| Phase 4 Kie AI integration | Phase 8 |
| Phase 5 Project workflow | Phases 6, 7, 9 (template and pre-generation checklist done in Phase 3) |
| Phase 6 Assembly & post-production | Phase 12 |
| Phase 7 Advertising research | Phase 5 |
| Phase 8 Specialized agents & skills | spread across Phases 7, 9, 10 |
| Phase 9 Review dashboard | Phase 11 |

## Approvals log
| Date | Phase | Approved by owner? |
|---|---|---|
| 2026-11-23 | Phase 1 requested | Yes (initial request) |
| 2026-11-23 | Phase 1 approved; Phase 2 authorized (incl. installing Python, Git, FFmpeg via winget) | Yes |
| 2026-11-23 | Rule-file path wording update approved; Phase 3 explicitly NOT yet approved | Yes / No |
| 2026-11-23 | Phase 2 approved; Phase 3 authorized; SOP v2.0 adopted as official; 14-phase roadmap adopted | Yes |
| 2026-11-23 | Phase 3 approved; Phase 4 authorized; owner decisions OD-001…OD-009 recorded | Yes |
| 2026-11-24 | Phase 4 approved; Phase 5 authorized | Yes |
| 2026-11-24 | Phase 6 authorized (Mega Context Generation Engine + permanent Resilia research requirement) | Yes |
| 2026-11-24 | Phase 6 approved; Phase 7 (Logical Reasoning and Continuity Engine) authorized, incl. HyperFrames documentation-only assessment | Yes |
| 2026-11-24 | Phase 7 approved; Phase 8 (Kie AI integration) authorized in two stages (Stage B needs separate approvals) | Yes |
| 2026-11-24 | Phase 8 Stage A approved; Stage B Step 1 (read-only auth + credit check) authorized and done | Yes |
| 2026-11-24 | Stage B Step 2 (paid smoke test); Phase 9 | Not yet approved |
