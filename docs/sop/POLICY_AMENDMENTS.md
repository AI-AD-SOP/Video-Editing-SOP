# Owner policy amendments to the SOP's implementation

The official SOP PDF (`sop/Everwell_AI_Video_Production_SOP_v2.pdf`) is never edited. When the owner changes how a
requirement is implemented, the change is recorded here, in `config/owner_decisions.json` and in `CHANGELOG.md`.
Owner decisions rank above plans and lessons (CLAUDE.md, SOP authority order: owner decisions).

## PA-001 (OD-011, 2026-11-24): automatic spending within standing limits
**Owner decision:** Claude may spend Revana credits automatically on production tasks within the standing limits.

**What changed**
- **Spending.** No per-request, per-repair or terminal budget authorization is required within the standing limits.
- **Standing limits.** Limits equal to an active owner decision (topic `standing_spending_limits`, exact values) are
  accepted automatically by the budget guard. `studio budget authorize` still works as an alternative.
- **Cost notices.** Before every paid request a cost notice is printed and stored (`spending_notices`), and then the
  request proceeds. The notice is informational, not an approval checkpoint.
- **Rule file.** `.claude/rules/spending-limits.md` was amended accordingly. Its old line "Before the first paid
  request of any session, state the expected cost and get a clear yes" was replaced by the cost notice.

**What did NOT change**
- **Budget guard checks:**
  - paid-generation switch;
  - unknown or stale pricing blocks;
  - per-request, segment, project and day limits;
  - attempt and automatic-retry limits;
  - duplicate blocking.
- **Provider safeguards:**
  - the live balance check;
  - uncertain-submission holding;
  - cost reconciliation.
- **Other protections:**
  - no unauthorized model or resolution changes;
  - selective repair;
  - approved-footage protection.
- **Mandatory creative approvals, kept separate from spending:** the character sheet, the master creative plan, each
  segment before the next, and the final ad.

**Honest boundary.** A standing-limit decision lives in a project file that Claude writes after the owner states it.
Code can't prove the owner said it; the provenance is the decision log and Git history. The guard prevents a limit
from being exceeded or silently raised beyond the recorded decision, but the record itself depends on Claude
following the rule. The terminal confirmation (`studio budget authorize`) remains the stronger option when wanted.

**Current standing limits**
- **Real Everwell studio:** none. Paid generation is disabled and every limit is 0, until the owner sets standing
  limits.
- **Isolated smoke studio** (`examples/smoke-studio`): OD-012 sets 150 credits in total, one attempt, no automatic
  retries. These are restored to 0 after the test.

## PA-002 (OD-012 + OD-013, 2026-11-24): chat-first workflow with two owner checkpoints
**Owner decision:** the only recurring creative approvals are the character sheet and every completed video segment. Plans, prompts, camera decisions and continuity records need no owner approval. The master workflow is
`Everwell_Claude_Code_Master_Workflow.md`.

**What changed**
- **Plan approval.** The owner's approval of the creative plan (SOP checkpoints; OD-003) is replaced by an internal,
  hash-bound production-readiness decision (`plan_readiness_decisions`). It is recorded only when deterministic
  validation and review passes A–G pass, and it is labelled automated validation.
- **Chat approvals.** The owner's approvals can be given as chat messages. These are recorded by the Claude Code
  UserPromptSubmit hook (HMAC-chained), bound to the most recent presentation, strictly classified and used once.
  One segment approval also covers the human audiovisual checks listed in the presentation and the acceptance of the
  observed ending.
- **Owner-supplied references** are accepted from the chat message that supplied them.
- **Delivery.** The deliverable is the individually approved segment clips (`studio deliver`). The assembled
  advertisement and its final approval are optional, on request only (OD-008 amended).

**What did NOT change**
- **Protected files and owner-only commands:** the SOP PDF (byte-identical), `.claude/rules/`, every owner-only
  command (all still available).
- **Approvals:** the character sheet and each segment, in order; segment N+1 is never generated before N is approved
  and its ending accepted.
- **Gates and spending:**
  - the pre-generation gate, including the continuity review, claims clearance and assets;
  - budget limits, cost notices and uncertain-submission handling;
  - selective repair, QC evidence rules, script integrity, data-sharing grants.
- **Learning and research:** all lessons, research and Resilia knowledge are kept.

## PA-003 (OD-014, 2026-11-24): pronunciation guide added to the SOP as a supplement
**Owner decision:** the guide is part of the SOP.

**What changed**
- **Registration.** `EverWell Black — AI Voice Pronunciation Guide` is registered in `config/sop.json` as an SOP
  supplement (`sop/supplements/`), hash-verified with the SOP. The SOP PDF is unchanged.
- **Prompts.** Voice directives are added to Everwell prompts.
- **Planning and repair.** Guidance for hard words is added to planning and repair.

**Waiting for the owner**
In-line respelling of dialogue in prompts amends the protected rule "Dialogue … in prompts must match the approved
script exactly". It needs the owner's approval of this exact text in `.claude/rules/script-integrity.md`:

> - Pronunciation exception (OD-014): in the prompt sent to the video/voice model ONLY, a scripted word may be replaced
>   by its spoken respelling from the owner's pronunciation guide (sop/supplements/), and numbers, units and
>   abbreviations may be written as the words that are spoken. The rendering is generated by code from the locked script
>   and the guide, never by hand, and is recorded with every request. The words heard must be the script's words; the
>   script ledger, captions and on-screen text keep the original spelling.

**Approved by the owner on 2026-11-27** ; applied to `.claude/rules/script-integrity.md`.

## PA-004 (OD-081, 2026-12-28): one confirmation for all claims of an ad
**Owner decision:** EverWell's scripts are cleared with the brand before editors get them. The person confirms that once per ad.

**What changed**
- `studio claims clear-all <project>` lists every open claim, asks the person for one typed code, and writes the sign-off record itself.
  The per-claim command with a supporting document stays available.

**What did not change**
- Only a person can confirm, in their own terminal. Claude never does. A `prohibited` claim is never cleared.
- A changed script or claim needs a new confirmation. Pictures that promise a medical result stay forbidden.

## PA-005 (OD-084, OD-085, 2027-01-01): the fast process is the standard
**Owner decision:** future ads are made like the Dewly Laundry Mistakes ad, with the same quality.

**What changed**
- The whole ad is planned and reviewed once, the clips are made back to back, and Claude delivers finished, captioned videos (one per
  hook) instead of separate clips only. Steps: `docs/production/CHAT_FIRST_WORKFLOW.md`, "The standard process".
- ChatGPT is used only on request. An independent Claude reviewer does the second check.
- New required check: every shot at full size by a fresh reviewer before the person sees the videos.

**What did not change**
- The SOP PDF (byte-identical) and `.claude/rules/`.
- Character sheet approval, the person's own delegation message per ad, clip order, the pre-generation gate, claims clearance, spending
  limits, script integrity, repair until clean (OD-070), and every owner-only command.

## PA-006 (OD-088, 2027-01-01): film all clips first, repair them together
**Owner decision:** for every ad: film all clips once, repair them all at the same time, join, watch, repeat until clean.

**What changed**
- `.claude/rules/approval-gates.md` has one exception, and the approval gate follows it, only for an ad whose recorded owner message
  says to make all the clips first. Clip order, a recorded ending of the clip before and unchanged footage are still required.

**What did not change**
- The SOP PDF, character sheet approval, claims, spending limits, script integrity, and approval of every clip before a finished video
  is shown or delivered.
