# Chat-first production workflow (OD-012 / OD-013) — the default way to make an advertisement

The authoritative owner description is `Everwell_Claude_Code_Master_Workflow.md` (project root). This page is how the
studio implements it. Everything built in Phases 1–12 stays; the dashboard, assembly, final approval, the terminal
confirmations and the controller remain available as **optional** tools.

## The owner's part
1. Open a fresh Claude Code chat in this folder. Give the master workflow file and the script (pasted, attached or a
   file path), plus any missing references (product image, style reference) when asked.
2. **Checkpoint 1: the video model.** Claude suggests one and says why. Reply "approve", or name the other model.
3. **Checkpoint 2: the character sheet.** Reply "approve", or say what to change.
4. **Checkpoint 3: each finished clip.** Claude makes one clip, checks and fixes it, and shows it. Reply "approve", or say what to
   change. The next clip is made after the approval.
5. Collect the clips from `projects/<project>/outputs/approved-segments/` (`01.mp4`, `02.mp4`, …) and assemble them in
   their own editing app (CapCut, Premiere or another one).

Everything else is Claude's job:

- script analysis, knowledge and lesson retrieval, research gaps, visual direction;
- the mega context, independent reviews and the readiness decision;
- briefs, generation, QC, repairs and learning.

## Suggest the video model, then wait (OD-080)
Do this right after reading the script and the reference video and creating the project, before planning: the model decides the
resolution, the references and how prompts are written.

| Kind of ad | Suggest |
|---|---|
| AI UGC (a person talking to the camera like a customer) and founder ads | `muse-video-2.0` |
| Dramas (stories acted by characters), animation, and everything else | `seedance-2.5` |

Never suggest Muse for a drama: it needs more testing there. If a script mixes kinds, go by what most of it is and say so. A newer
instruction from the team lead wins over this table.

1. `studio review present-model <p> <model> --reason "<one plain sentence about THIS ad>"`. Show the person its text: the suggestion,
   the reason, the price and the other choice.
2. **Stop and wait.** No clip before the answer; the generation gate refuses it (check `video_model`).
3. "approve", or a reply that names a model ("use Muse instead") → `studio review approve <p>`. It sets the model and its
   resolution in `project.json` (Muse only makes 720p). If they pick against the table, say in one sentence what the team advises, then
   follow their choice.
4. A question → answer it, then present again. Never read silence or an unclear reply as a yes.
5. The model stays the same for the whole ad, repairs included. To change it, present the new one first.

Before planning a Muse ad, read `memory/lessons/muse-video-prompting.md`; for a founder ad also `founder-ad-seedance-lessons.md`.

## The person's first few ads
Claude learns an editor's style from feedback. During their first three ads, add one line when presenting a clip: ask for everything
they would change, small things too, with the second and what they want instead. Save it with `studio review changes`. When a wish
holds for all their ads, record it as their explicit preference (`LEARNING_ENGINE.md` §3), so `studio learning context` brings it into the
next ad.

## One clip at a time (OD-079)
Work this way without asking which way the person wants. Clips are about 25-30 s each, never over 30 s.

1. Make the clip, inspect all of it, and fix every flaw you find (OD-070), with ChatGPT's check (OD-072).
2. Present it with what you fixed and what it cost, then wait.
3. "approve" → make the next clip. Anything else → save the exact words, fix it, and present it again.

Each clip starts from the real ending of the one before, so a mistake caught here can't spread to later clips.

**This is the normal way, not a strict rule.** If the person asks to work differently, do what they ask, for this ad or as their new
normal. Only the approval, spending, key and SOP-file protections stay.

**If they ask Claude to go on without their approval of each clip**, the gate needs their permission on record:
1. They send one message that starts with "For the record" and says that for this ad. A clicked option is not enough.
2. Add a decision to `config/owner_decisions.json`: topic `segment_approval_delegation`, `status` active, this `project` only, and
   that message's id as `chat_entry_id` and `revalidation_chat_entry_id`.
3. Approve each clip with `studio review approve <p> --delegated`, only after the full check. The character sheet still needs
   the person's own approval, and reopening an approved clip stays owner-only (`studio reopen`).

## Claude's run (each step uses the existing engines)
| Step | What happens | Commands / engines |
|---|---|---|
| Start | Read the master workflow, CLAUDE.md, the SOP (verify), owner decisions, ROADMAP; restore state | `studio sop verify`, `studio workflow <p>`, `studio review status`, `studio budget show`, `studio chat status` |
| Intake | Project + locked script ledger (never reworded); reuse approved Everwell assets; owner-supplied files are accepted from the chat message that supplied them | `studio plan init / ingest-script / register-asset`, `studio review accept-supplied` |
| Knowledge | Lessons (all applicable scopes) + research + Resilia principles | `studio learning context …`, `studio research gaps` |
| Video model | Suggest one with the reason and price, wait for the answer | `studio review present-model`, `studio review approve` |
| Character sheet | Generate through the guarded asset pipeline (cost notice), present, apply the reply | `studio review present-sheet`, `studio review approve` / `changes` |
| Mega context | `plan/shot-plan.json` → validation A + independent reviews B–G (GPT where authorized) → fixes → render → **internal readiness decision** (not an approval) | `mega-context` skill, `studio plan validate / render / ready` |
| Segment N | Brief → gate → generate (one ~30 s request; cost notice; within standing limits) → inspect → QC → repair confirmed defects → record the observed ending → present | `continuity` + `quality-control` skills, `studio review present-segment` |
| Owner reply | "approve": the segment is approved, the human checks listed in the presentation are recorded, and the ending is accepted, all in one step. Anything else: exact words saved, the segment goes to changes requested, and learning + the least destructive repair follow | `studio review approve` / `studio review changes` |
| Delivery | Exact approved bytes copied, numbered; manifest and summary as sidecars | `studio deliver <p>` |

## What counts as an approval
- **Origin.** It must be a message **the owner typed**, recorded by the Claude Code UserPromptSubmit hook
  (`tools/owner_chat_hook.py`). The hook is harness-originated and HMAC-chained (`state/owner_chat_log.jsonl`).
  One-time setup by the owner: `CHAT_APPROVAL_HOOK_SETUP.md`.
- **Timing.** It must be recorded **after** the item was presented, and the item must be the most recent
  presentation. A newer presentation supersedes older ones.
- **Wording.** Short and unambiguous: "approve", "approved", "looks good, continue", "LGTM"… No "but", "not",
  "change", questions, or mentions of another segment.
- **Single use.** Each message decides **one** thing.
- **Never counts:** silence, assistant text, tool output, files, web pages.
- **Change requests:**
  - any non-approval reply that Claude treats as feedback is saved **verbatim** before anything else;
  - questions are answered and decide nothing.
- **Bundling:** the segment presentation lists exactly what the approval covers: the human audiovisual checks and the
  recorded ending. Nothing outside that list is attested.

## What replaced the owner's plan approval (OD-012)
`studio plan ready <p>` records a `plan_readiness_decisions` row. It requires:

- a recorded current plan version;
- no BLOCKER/MAJOR validation issue;
- review passes A–G passed for that version;
- a current rendered mega context.

The row is bound to the plan, assets, script ledger and settings fingerprints, so any change makes it stale. The gate
also still requires the independent continuity review, claims clearance, the asset approvals and the rest. It is
labelled automated validation, never a human approval. An existing owner plan approval is still accepted.

## Learning from every reply
- **Rejection:**
  - the feedback is recorded verbatim immediately (`feedback.original_text`, `recorded_by=owner-chat`);
  - Claude then follows `LEARNING_ENGINE.md` §3: defect, cause hypothesis, generation record and prompt references,
    the lesson at the right scope (project / everwell / generator / preference), and the least destructive repair;
  - if a repaired version is rejected, that repair is recorded as **failed** and its lessons get contradicting
    evidence.
- **Approval:**
  - a repaired version that is approved marks the repair **succeeded**, with the owner's approval as evidence, and
    adds that evidence to its lessons;
  - a first version approved without repair is recorded as a success (`first_attempt_approval`).
- **Retrieval:**
  - validated generator- and brand-scoped lessons, and owner preferences, are retrieved for new advertisements;
  - project lessons stay with their project until repeated evidence (2+ projects) or the owner widens them.

## Final assembled ad → captions (owner decision, 2026-12-21)
**Always done, for every ad, without being asked.** After the final ad is assembled (e.g. in CapCut), it is dropped into
the project's folder. Claude then burns captions onto it in the style of that project's reference video (`projects/<project>/inputs/` ref video):
- match its font weight, size, colour, background box and screen position, and its phrase length and punctuation
  (e.g. no closing full stops or commas; keep "?" and "!");
- caption words come from the locked script exactly; timing comes from local word timings of the final ad's audio;
- any word the owner removed during editing is dropped from its caption;
- check that every spoken line is captioned and no caption overlaps the next;
- save `<Ad name> - captions.mp4` next to the assembled ad.

Tool: `projects/everwell-black-treelot/derived/final-captions/` (`captions.py words|build`, then `fix_timing.py` for
measured timing fixes, the reference punctuation and owner-removed words; burn with ffmpeg `subtitles=`).

## Restart safety
Presentations, owner messages, approvals, segment states, budget reservations and tasks are all on disk. A fresh chat
runs `studio workflow <p>` / `studio review status` and continues. Pending or uncertain paid requests are never
resubmitted.

## Prerequisites on each computer
See `GUIDE_1_SET_UP_WINDOWS.md` or `GUIDE_1_SET_UP_MAC.md`: the Revana key, the paid switch and the chat hook (it ships in `.claude/settings.json`).
- **Claims clearance.** Only if the script makes product claims: list all claim lines once, together, keep the words as written, and ask the
  person to check them with the team lead. Then give them the `studio claims clear` commands. Never clear a claim for them.
- **GPT.** Real Everwell material is shared with GPT only after a data-sharing grant for that project (otherwise
  Claude-only).
