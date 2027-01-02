# Operating procedure for Claude Code sessions

Detailed companion to `CLAUDE.md`. Source: SOP v2.0 Sections 01, 02, 12, 13 (registered in `config/sop.json`).

> **Default since 2026-11-24:** the chat-first workflow (`docs/production/CHAT_FIRST_WORKFLOW.md`, OD-012/OD-013).
> The owner approves the video model (OD-080) and the character sheet, then reviews all the segments together at the end (OD-082).
> Claude approves each segment under the owner's recorded permission for that ad.

## 1. Session startup (every new or resumed session)
1. `studio sop verify`. If it fails, **stop all production** and tell the owner. The SOP is missing or changed.
2. Read `ROADMAP.md` (current phase; is the requested work authorized?) and `.claude/rules/`.
   Then run `studio tasks next`: tasks the owner queued from the dashboard that wait for Claude (Phase 11).
3. For production work, identify the project ID and run `studio next <project>`. It reads **stored state only** and
   reports:
   - the current segment and its state,
   - who acts next (Claude or the owner),
   - blockers (SOP problems, pending paid requests).
4. Load the project records (layout in `docs/production/DATA_SPEC.md`):
   - `project.json`
   - `assets/manifest.json` (use only `approved`, hash-current assets)
   - `script/ledger.json` (locked)
   - `claims/register.json`
   - `plan/shot-plan.json` (authoritative) and the rendered `plan/mega-context.md`. Check freshness with
     `studio plan status <project>`, which reports the plan version, missing stages, readiness and whether the owner's
     plan approval is still valid.
   - the latest **accepted** observed record in `continuity/observed/`
5. Load applicable lessons through retrieval, not by reading files. Run
   `studio learning context --stage <stage> --brand everwell --project <id> …`.
   - It returns only applicable, relevant lessons, with evidence and warnings.
   - Unverified lessons are hypotheses. Critical ones must be applied or explicitly excluded with a reason.
   - Record each decision (`studio learning apply …`), then `studio learning close <TASK>`.
   - Details: `docs/production/LEARNING_ENGINE.md`.
   - Owner decisions: `config/owner_decisions.json`.
6. Run `studio budget show`. Pending requests must be reconciled before any new submission.
6a. Run `studio provider unresolved`. Any uncertain or unfinished provider task must be settled first:
   `studio provider resume` (not billable), or the owner runs `studio provider reconcile`. Never resubmit.
6b. Run `studio continuity status <project>`. It reconstructs the continuity state from records:
   - asset and plan approvals;
   - accepted observations per segment;
   - stale records;
   - the gate result for the active segment;
   - the next action.

   Before generating segment N, follow the `continuity` skill: compile the brief (`studio continuity brief`),
   dry-run the gate (`studio continuity ready`), then generate through the pipeline. Record an
   evidence-backed observation of the ending; approving the segment accepts it, and only then can N+1 start.
7. If records disagree (e.g. the plan references a superseded asset, or an observed record doesn't match the approved
   hash), **stop paid execution** and reconcile first.

Never rely on chat history, earlier sessions or recollection for approvals, versions or decisions.

## 2. Finding the next authorized action
`studio next <project>` is the authority. In summary:

| State | Next action | Who |
|---|---|---|
| NOT_STARTED / PLANNED | complete the plan (`mega-context` skill), `studio continuity check`, character sheet approved by the owner in chat (`studio review present-sheet` / `approve`), then `studio plan ready` (OD-012; owner plan approval optional), `studio continuity brief`, `studio continuity ready`, then generate (gate + budget guard) | Claude / **Owner** |
| APPROVED, next segment waiting | `studio continuity draft-observation` (inspect, fill only what was seen), `observe`, `discrepancies`, `preview`; the **owner** runs `studio continuity accept` | Claude / **Owner** |
| GENERATING / REPAIRING | an attempt is in flight: reconcile, do not resubmit | Claude |
| GENERATED / QC_IN_PROGRESS | QC on the actual output; UNVERIFIED keeps it here | Claude |
| AWAITING_APPROVAL | present the review package, then the owner runs `studio approve` / `studio request-changes` | **Owner** |
| CHANGES_REQUESTED / FAILED | diagnose, record the defect, least-destructive repair | Claude |
| APPROVED but needs revalidation | owner re-approves the boundary (`studio approve`) | **Owner** |

**Resuming from the last approved segment.** The first segment that is not validly approved is the active one.
Its starting state comes from the previous segment's **accepted observed ending**, not from the original plan.

## 3. Handling conflicting information (SOP 02 authority order)
1. Safety, advertising law and platform requirements
2. Explicit owner decisions, approved production rules (`sop/`, `.claude/rules/`), budget limits
3. Locked script, approved character/product assets, style reference
4. Approved project plan and scoped, validated lessons
5. Advisory only: advertising research, AI suggestions (any provider)

- Observed approved footage governs immediate continuity, but never overrides the script or approved identity.
- If a conflict touches a mandatory rule, **flag it, don't propagate it**. Never change a protected rule to make a
  check pass.
- Conflicting lessons: prefer the higher authority and narrower applicable scope, flag the uncertainty, and never
  silently edit the SOP.

## 4. When to stop and ask the owner
Stop the affected stage and ask when:
- a required asset is missing, unreadable, unapproved or stale;
- a script line is ambiguous (speaker, variant, stage direction vs. speech);
- a claim isn't cleared: give the person the `studio claims clear-all <project>` command, then continue;
- a setting is unknown (aspect ratio, audience, platform, CTA). Do not invent it;
- a provider capability, limit or price is unverified or differs from what was requested;
- budget limits, attempt limits or auto-retry limits are reached;
- a change would loosen budget limits, enable an external provider, or share brand assets externally;
- a change would touch approved footage, `sop/`, or `.claude/rules/`;
- a QC item is `REQUIRES_HUMAN_INSPECTION`, or evidence is ambiguous (e.g. uncertain ASR);
- records disagree and the right source of truth is unclear.

## 5. Protecting approved footage and original scripts
- Approved footage is immutable. Changing it requires the owner's `studio reopen`, a new version, and new approval.
  Later segments must then be revalidated.
- Never edit `projects/<id>/inputs/` or the script ledger's verbatim lines. Proposed script changes go in a separate,
  clearly labelled file and need explicit approval.
- Never regenerate acceptable footage for a marginal improvement. Repair the smallest defective interval
  (`docs/production/QC_STANDARDS.md`, repair hierarchy).

## 4a. Using advertising research (Phase 5)
- `studio learning context` already includes relevant research principles. You can also query research only with
  `studio research context --stage … --scene-type … --emotional-effect … --creative-problem …`.
- Use principles to decide **how** scripted material is shown: framing, staging, performance, pacing, audio and
  transitions. Record each one applied or excluded. Low-confidence principles are hypotheses.
- If no relevant knowledge exists, note the gap and propose **targeted** research (ad-research skill). Never start
  open-ended research.

## 5a. Recording the owner's feedback (every time)
1. `studio feedback add --text "<exact words>"`, adding `--project`, `--segment`, `--version`, `--shots` and `--at`
   timecodes where known. Never paraphrase into `--text`.
2. If the result says UNCERTAIN, or the type is a guess, ask the owner what they meant. Then record it with
   `studio feedback confirm`.
3. Corrective feedback: record the defect (intended vs. observed), repair it the least destructive way, verify the
   repair with evidence, and create or extend a lesson (project scope by default).
4. Positive feedback: record a success tied to the exact footage version. It says nothing about sales.
5. An instruction or preference that the owner says applies to all ads or to Everwell can be recorded as an
   explicit owner statement. A one-off exception stays project-scoped.

## 6. Owner-only actions (never performed by Claude, by any means)
`studio approve`, `studio request-changes`, `studio reopen`, `studio budget authorize`, `studio lesson approve`,
`studio lesson promote`, `studio check accept`, `studio inspect review --kind human`, `studio inspect defect-confirm
--method human`, `studio inspect defect-resolve`, `studio final approve`, `studio final request-changes`,
`studio controller authorize`. Also any decision recorded as
"accepted by owner" (deviations, exceptions, claim clearance, asset approval). Claude prepares the evidence and shows
the exact command. The owner runs it. Since Phase 11 the owner may make the same decisions in the local dashboard, in a session they started
themselves. Claude never starts an owner session, never clicks approve/confirm for the owner and never automates the
owner's browser.

## 6a. After every generation or repair (Phase 9)
Use the `quality-control` skill: `studio inspect segment` -> (`transition`) -> look at the frames / `qc-reviewer` ->
`studio inspect review` -> `studio inspect qc` -> repair plans for confirmed defects -> `studio inspect report` for the
owner. Details: `docs/production/INSPECTION_ENGINE.md`.

## 7. What Claude must never claim
- That footage, a frame, audio or a label was inspected when it wasn't accessible.
- That an UNVERIFIED check passed.
- That a planned or documented feature is operational. Check `docs/sop/REQUIREMENTS_TRACEABILITY.md` (status column).
