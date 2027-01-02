> **OD-012/OD-013 (2026-11-24):** plan approval → internal readiness decision; owner checkpoints = character sheet +
> each segment (chat); delivery = individual approved clips; final assembly optional.

# Production lifecycle: intake to archive

Source: SOP v2.0 Section 02 "Required lifecycle", plus Sections 03-14.
**Support column:** what exists **today** (not what is planned).

| # | Stage | SOP | Gate type | Supported today | Future phase |
|---|---|---|---|---|---|
| 1 | Asset intake and registration | 03 | deterministic | Manifest schema and validator; `studio plan init / register-asset` copies originals read-only into `inputs/` with sha256; style reference recorded as style-only | Media probing of reference videos in intake (ffprobe exists for research videos) |
| 2 | Script locking and analysis | 03, 06 | deterministic + AI | `studio plan ingest-script` parser → ledger (line IDs, speakers, variants block, ambiguities); script interpretation section in the plan | — |
| 3 | Advertising research retrieval | 04 | AI + human | Research DB + guards; 40 principles (incl. Resilia collection); `studio plan knowledge` mandatory retrieval with recorded applications | Resilia full pass after Phase 9 |
| 4 | Character sheet generation | 05 | paid generation | `generate_reference_asset()` + `RevanaImageProvider` (Nano Banana Pro): gate profile reference_asset + budget guard; results registered UNAPPROVED. Offline-tested only | Live verification (Phase 8 Stage B) |
| 5 | Character sheet approval | 05, 13 | **human** | Owner-only `studio asset approve` (DB, SHA-256-bound; manifest field alone does not count); enforced by the pre-generation gate | Dashboard (Phase 11) |
| 6 | Mega context creation | 06 | AI + deterministic | Claude-authored plan schema 2 with explicit instruction scopes -> rendered mega context + index + owner overview; versioned; review B-G; owner-only `studio plan approve` (binds plan, assets, script ledger, settings) **enforced by the gate** | - |
| 7 | Complete shot planning | 07 | AI + deterministic | Detailed shots, transitions for every pair, segment map; planning validator (pass A); segment briefs (`studio plan compile`) | Provider-verified limits (Phase 8) |
| 8 | Logical preflight | 08 | deterministic + AI | `studio validate` + `studio continuity check` (classification-driven planned-state reasoning); continuity-reviewer agent for judgment; **preflight is a gate check** | Multimodal judgment (Phase 9) |
| 9 | Segment planning (boundaries) | 08, 09 | deterministic + AI | Segment map checks: final-segment padding, over-target, unsupported duration, completed boundary | Provider-verified durations (Phase 8) |
| 10 | Video generation | 10 | **deterministic gates** | `generate_segment()`: SOP -> approval gate -> continuity gate (incl. review findings, claim clearance, provider request, unresolved tasks) -> budget guard -> `RevanaVideoProvider` (Seedance 2.5; uploads, task polling, download, technical check). Offline-tested only | Live verification (Phase 8 Stage B) |
| 11 | Technical and creative QC | 11 | deterministic + AI + human | QC report schema; computed outcome; UNVERIFIED never passes; hash-bound | FFprobe technical checks, multimodal review (Phase 9) |
| 12 | Selective repairs | 12 | AI + deterministic | Versioned footage; approved footage protected; retry limits | Repair engine, splice validation (Phase 9) |
| 13 | Human segment approval | 13 | **human** | `studio approve` (console + one-time code, version/hash bound) | Dashboard (Phase 11) |
| 14 | Learning from feedback | 13 | AI + human | Lesson/defect schemas specified | Learning engine (Phase 4) |
| 15 | Continuity state updates | 09, 13 | deterministic + AI + human | Observation schema 2 (all-unknown drafts, evidence methods), ending-frame extraction, planned-vs-actual assessment with adjustments, owner acceptance, transition preview (FFmpeg direct cut) | Multimodal inspection filling observations (Phase 9) |
| 16 | Subsequent segment generation | 01, 09 | **deterministic** | Gate requires the accepted, current observation of N-1, compatible opening, complete contract and a current continuity brief; downstream impact report | - |
| 17 | Final assembly | 14 | deterministic | `approval_status()` can verify every segment | FFmpeg assembly and manifest (Phase 12) |
| 18 | Final quality control | 14 | deterministic + AI + human | QC checklist specified | Phase 12 |
| 19 | Human final approval | 14 | **human** | Confirmation mechanism reusable | Export-bound approval (Phase 12) |
| 20 | Project archival | 14 | deterministic + human | Git checkpoints + DB backups | Archive bundle; owner retention policy (Phase 12) |

## Invariants that hold at every stage
- No subsequent segment starts production generation until the preceding segments are approved: by the owner, or by
  Claude under the owner's recorded permission for that ad (OD-082; enforced in code).
- About 30 seconds (25-30) per segment, only the last may be shorter, in a single generation request, **when the verified provider supports it**.
  The final segment is never forced to 30 seconds.
- There is exactly one generation path (`studio.pipeline.generate_segment`) and one approval path (owner console
  confirmation). New stages must reuse them, never add alternatives.

## Segment state machine (Phase 2, extended in Phase 3)
`NOT_STARTED → PLANNED → GENERATING → GENERATED → QC_IN_PROGRESS → AWAITING_APPROVAL → APPROVED`,
plus `CHANGES_REQUESTED → REPAIRING → GENERATED` and `FAILED`.
Phase 3 additions:
- **QC outcome is computed.** `incomplete` keeps the segment in QC, `repair_required` moves it to CHANGES_REQUESTED,
  and `ready_for_owner` moves it to AWAITING_APPROVAL.
- **APPROVED → APPROVED (owner revalidation)** is required when an earlier segment received a newer approved version.

Not yet in the state machine (to be added without bypassing existing gates):
- project-level stages 1-9 (asset approval, mega context approval, preflight record),
- final assembly, final approval, archive.
