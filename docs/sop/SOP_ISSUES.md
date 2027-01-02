# SOP v2.0: ambiguities, contradictions, missing capabilities and risks

The SOP has **not** been modified. Each item below is reported for an owner decision, with how the system currently
handles it in the meantime (always the more cautious option). IDs are referenced from the traceability register.

## Resolved by owner decisions (2026-11-23, `config/owner_decisions.json`)
| Issue | Decision |
|---|---|
| I-01, I-02 | PDF registered as official v2.0 (Phase 3); adopted |
| I-03 | **OD-006:** SOP v2.0 completely supersedes the original SOP |
| I-05 | **OD-001:** default 9:16; other ratios only with explicit owner approval (enforced in preflight) |
| (SOP 01 480p) | **OD-002:** 480p throughout unless authorized (enforced in preflight; output checks Phase 9/12) |
| I-07 | **OD-005:** substantiation + brand/compliance clearance; creative approval isn't clearance (enforced) |
| I-08, M-01 | **OD-003:** owner approves the character sheet and master creative plan via a concise overview before paid generation (template now; gate Phase 7) |
| C-02 | **OD-004:** context-dependent reference selection, no fixed priority; essential references never silently omitted; limit conflicts block (Phase 8) |
| C-06 | **OD-007:** revalidate **all** potentially affected downstream segments (enforced: every later segment approved before the change needs owner revalidation; no regeneration) |
| — | **OD-008** mandatory human approvals; **OD-009** ~30 s without padding |

Still open: I-04 (provider facts, Phase 8), I-06 (speech-rate estimate), I-09 (retention policy), I-10 (voice
workflow).

## Inputs and ambiguities (owner decision needed)
| ID | Issue | SOP ref | Current handling |
|---|---|---|---|
| I-01 | **File name and format.** You described `sop/Everwell_AI_Video_Production_SOP_v2.md`; the file present is a **PDF** with that name. The SOP itself recommends `sop/everwell-production-sop.md`. | 02, 15 | The PDF is the single authoritative copy, registered in `config/sop.json` (logical ID `everwell-production-sop`). No Markdown copy was created, to avoid two diverging versions. If you later want a Markdown master, it becomes a new registered version. |
| I-02 | The document still describes itself as a "Proposed replacement standard; adopt after owner review". | Status | Your instruction ("new official production SOP") is recorded as the adoption (2026-11-23) in `config/sop.json`. |
| I-03 | It refers to the **original four-page "Raw Editing SOP"** (e.g. for the Seedance default). That document isn't in this project. | 01 | Only SOP v2.0 is used. Please confirm nothing else from the original still applies. |
| I-04 | "Seedance 2.5 through Revana" and "480p" are stated defaults, but the model name, availability, durations, resolutions, reference modes and pricing are unverified. | 01, 10 | Recorded as UNVERIFIED in `config/settings.json`. `provider_max_segment_seconds` stays `null`. Verification happens in Phase 8 from official docs. **Revana since 2026-12-22 (OD-074).** |
| I-05 | "The approved aspect ratio" is never specified. | 01, 14 | Required per project. An unknown aspect ratio blocks preflight. |
| I-06 | Dialogue timing: "natural reading or an authorized timing track". No reading speed or timing source is given. | 08 | A planning estimate of 2.5 words/second (`config/settings.json`, adjustable) is used only to flag crammed shots. It is not a measured voice rate. |
| I-07 | Who performs "brand/compliance review" of questionable claims (you, a reviewer, legal)? How is clearance recorded? | 01, 08 | Every claim not marked `approved_substantiated` blocks the affected production. Today that status is a file field; see R-01. |
| I-08 | Should the mega context and shot plan require **your approval** before paid generation? | 02, 06, 08 | **Resolved (OD-003, Phase 7):** `studio plan approve` (owner only) binds plan, assets, script ledger and settings; the pre-generation gate refuses without it. |
| I-09 | The retention policy for large raw videos and sensitive assets is "owner-defined" but not defined. | 14 | Nothing is deleted. The policy is marked UNKNOWN in `knowledge/everwell/brand-profile.md`. |
| I-10 | "Owner-approved consistent audio workflow" for voice drift isn't defined (e.g. separate voice generation). | 05 | Escalate to you if voice drift persists. Any new audio provider would need its own approval and budget routing. |

## Tensions between requirements (resolved conservatively, please confirm)
| ID | Tension | Current resolution |
|---|---|---|
| C-01 | **Immutable script vs. truthful advertising.** A locked line could contain an unsupported claim. | SOP 01: preserve the script, flag the claim, hold the affected production. The system blocks (`CLAIM_HOLD`) and never rewrites. |
| C-02 | **"Include the approved character sheet in every generation"** vs. **"choose relevant references; don't exceed verified limits"**. With several characters plus the product plus a continuity frame, a provider's reference limit may be exceeded. | Identity references are mandatory (missing ones block the plan). If limits make it impossible, stop and ask for an approved fallback. **Needed from you:** a priority order for references when limits bind (suggested: identity > product > continuity frame > environment). |
| C-03 | **One ~30 s request per segment** vs. an unknown provider maximum. | If the verified maximum is under ~30 s, use shorter natural segments (SOP 08 allows this). Never split mid-line. |
| C-04 | **Boundary preview before owner review** (SOP 09) needs FFmpeg tooling, but "automated editing and assembly" is roadmap Phase 12. | Roadmap dependency D-2: a small boundary-preview tool must be built with the QC engine (Phase 9), before the first real segment review. |
| C-05 | SOP 11 lists PASS / FAIL / NOT VERIFIED; your Phase 3 brief adds NOT_APPLICABLE and REQUIRES_HUMAN_INSPECTION. | Implemented as a superset. NOT VERIFIED = UNVERIFIED (never a pass). REQUIRES_HUMAN_INSPECTION items go to you, listed on the approve screen as "YOU MUST CHECK". Your approval then means you inspected them. |
| C-06 | Downstream approvals after changing accepted footage: the SOP allows "invalidate **or** require documented revalidation". | Implemented: if segment N gets a newer approved version, segment N+1's older approval stops counting until you revalidate it (`studio approve`). Further segments are not re-locked because their own boundary didn't change. **Tell me if you'd prefer every later segment to be invalidated.** |
| C-07 | "Select the shortest suitable supported generation duration and trim the clean unused tail" (final segment) means editing generated footage. | Treated as repair level 1. The trimmed file becomes a new version needing approval; the original is kept. |
| C-08 | "Planning … may continue within the current authorized stage" while only one unapproved segment exists. | Planning ahead is allowed, but every plan for N+1 must be re-checked against the **accepted observed** ending of N before generation. |

## Missing capabilities (planned, not built)
| ID | Capability | Where it's planned |
|---|---|---|
| M-01 | Owner-controlled, hash-bound **asset approval** (character sheet, packaging) in the database | **Done (Phase 7):** `asset_approvals` + `studio asset approve`; enforced by the gate |
| M-02 | Preflight and continuity checks as **mandatory generation gates** (recorded pass per plan version) | Phase 7 |
| M-03 | Intake tool: copy originals into read-only `inputs/`, ffprobe media, parse the script into the ledger | **Done (Phase 6)**; ffprobe of style references in intake still open |
| M-04 | Frame/excerpt extraction, observed-record drafting and automatic promotion on approval | Phase 7 |
| M-05 | Technical QC (ffprobe), multimodal visual/audio QC, transcript comparison | Phase 9 |
| M-06 | Boundary preview and splice validation | Phase 9 (dependency D-2) |
| M-07 | Media provider with verified capabilities, polling, ambiguous-submission reconciliation, download verification | Phase 8 |
| M-08 | Learning engine (defects, lessons, retrieval, promotion) | Phase 4 |
| M-09 | Research engine with permitted sources | Phase 5 |
| M-10 | Final assembly, final QA, export-bound approval, archive | Phase 12 |

## Risks
| ID | Risk | Mitigation now | Mitigation later |
|---|---|---|---|
| R-01 | Asset approvals, accepted deviations and claim clearances were **file fields**. | **Phase 7-8:** asset approvals, observation acceptance, accepted adjustments and claim clearance (bound to evidence, authorization and script version) live in the DB behind the console confirmation; file fields alone never count. | Resolved. Same-computer DB edits remain detectable, not impossible. |
| R-02 | Validators were not **forced** before generation. | **Resolved (Phase 7):** the continuity gate runs inside `generate_segment()` before the budget guard; a static test checks no other provider call exists. | Same-computer file/DB edits remain possible (detected by hashes, not prevented). |
| R-03 | The local database and files can be edited by any process on this computer (Phase 2 limitation). | Append-only triggers, hash binding, documentation. | Dashboard with authenticated owner actions (Phase 11). |
| R-04 | The SOP was read through text extraction (the PDF renderer is not installed). | I checked that the PDF contains no images, forms or links. All 16 pages of text were read, including Appendices A and B. | — |
| R-05 | The traceability register paraphrases the SOP. | The PDF is authoritative, and each row cites its section. | Re-check the register whenever the SOP version changes. |
| R-06 | AI judgment (identity, voice, pacing) can be wrong or overconfident. | It is always labelled `ai_judgment`, never final; human inspection is flagged. | Independent second reviewer (Phase 10). |
| R-07 | Planning estimates (speech rate, provider limits) may not match reality. | Flagged as estimates; unknown limits are reported, never assumed. | Measure actual durations from generated footage (Phase 9). |
