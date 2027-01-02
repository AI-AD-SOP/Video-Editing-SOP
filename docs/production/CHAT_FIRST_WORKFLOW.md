# Chat-first production workflow (OD-012 / OD-013) — the default way to make an advertisement

The authoritative owner description is `Everwell_Claude_Code_Master_Workflow.md` (project root). This page is how the
studio implements it. Everything built in Phases 1–12 stays; the dashboard, assembly, final approval, the terminal
confirmations and the controller remain available as **optional** tools.

## The owner's part
1. Open a fresh Claude Code chat in this folder. Give the master workflow file and the script (pasted, attached or a
   file path), plus any missing references (product image, style reference) when asked.
2. **Checkpoint 1: the video model.** Claude suggests one and says why. Reply "approve", or name the other model.
3. **Checkpoint 2: the character sheet.** Reply "approve", or say what to change.
4. **Checkpoint 3: all the finished clips, together at the end.** Claude makes, checks and fixes every clip without stopping, then shows
   the full set. The person approves it, or lists what to change.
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

Before planning a founder ad, read `memory/lessons/founder-ad-seedance-lessons.md`.

## The person's first few ads
Claude learns an editor's style from feedback. During their first three ads, add one line when presenting the clips: ask for everything
they would change, small things too, with the second and what they want instead. Save it with `studio review changes`. When a wish
holds for all their ads, record it as their explicit preference (`LEARNING_ENGINE.md` §3), so `studio learning context` brings it into the
next ad.

## All clips first, one review at the end (OD-082)
Work this way without asking which way the person wants. After the character sheet is approved, make every clip back to back and ask for
no approvals in between. Stop only for a spending limit, a missing file or permission, or a flaw you cannot fix.

**Clip length: about 30 s, at least 25 s and never over 30 s. Only the last clip may be shorter**, when less of the script is left. Group the
shots of several scenes into one clip; a scene change is a cut inside a clip, not a reason to start a new one. Never plan one clip per
scene, and never pad a clip. The plan check refuses a shorter clip (`SEGMENT_UNDER_TARGET`): regroup the shots. If the person asks for
shorter clips, lower `min_segment_seconds` in `config/settings.json`.

**Permission.** The gate needs the person's permission on record:
1. The start message in `GUIDE_2_MAKE_AN_AD.md` begins with "For the record" and gives it, so the chat hook saves it. If it is missing, give
   them this line to send, together with the character sheet: `For the record: make all the clips first for this ad and approve them yourself
   after checking.` A clicked option is not enough.
2. Add a decision to `config/owner_decisions.json`: topic `segment_approval_delegation`, `status` active, this `project` only, and that
   message's id (read it in `state/owner_chat_log.jsonl`) as `chat_entry_id` and `revalidation_chat_entry_id`.

**The run:**
1. Before the first clip, dry-run the gate for every segment and hand over all commands only the person can run, in one message.
2. For each clip: make it, inspect all of it, and fix every flaw you find (OD-070), with ChatGPT's check (OD-072). Then
   `studio review present-segment <p> <n>` and `studio review approve <p> --delegated`, and go straight on to the next clip.
3. Decide retakes and repairs yourself. Record what was really seen; what could not be seen is unknown, never "as planned".
   Keep a short list of anything the person should look at.

The clips are made back to back, not at the same moment: each one starts from the real ending of the one before. That keeps faces, voices
and rooms the same.

**The review at the end:**
1. `studio deliver <p>`, then show every clip in order, with what you fixed, any flaw left and the total cost. Then stop and wait.
2. Changes → save the exact words first, one `studio feedback add --text "…"` per clip. Give the person one command for all the clips they
   listed: `studio reopen-many <p> <n> <n> --reason "…"`. They run it themselves.
3. Fix those clips, the earliest first. Check the joins to the clips before and after, and approve them again with `--delegated`. Then
   `studio review revalidate <p> --delegated` for the unchanged later clips, `studio deliver <p>` again, and show the fixed clips.
4. The set is finished when the person says so. Your own delegated approvals are never the person's final yes.

**One clip at a time** is there when the person asks for it: present each clip and wait for "approve" before the next one. Anything else they
reply → save the exact words with `studio review changes`, fix it, and present it again.

**This is the normal way, not a strict rule.** If the person asks to work differently, do what they ask, for this ad or as their new
normal. The approval, spending, key and SOP-file protections stay: the character sheet always needs the person's own approval.

## Claude's run (each step uses the existing engines)
| Step | What happens | Commands / engines |
|---|---|---|
| Start | Read the master workflow, CLAUDE.md, the SOP (verify), owner decisions, ROADMAP; restore state | `studio sop verify`, `studio workflow <p>`, `studio review status`, `studio budget show`, `studio chat status` |
| Intake | Project + locked script ledger (never reworded); reuse approved Everwell assets; owner-supplied files are accepted from the chat message that supplied them | `studio plan init / ingest-script / register-asset`, `studio review accept-supplied` |
| Knowledge | Lessons (all applicable scopes) + research + Resilia principles | `studio learning context …`, `studio research gaps` |
| Video model | Suggest one with the reason and price, wait for the answer | `studio review present-model`, `studio review approve` |
| Character sheet | Generate through the guarded asset pipeline (cost notice), present, apply the reply | `studio review present-sheet`, `studio review approve` / `changes` |
| Mega context | `plan/shot-plan.json` → validation A + independent reviews B–G (GPT where authorized) → fixes → render → **internal readiness decision** (not an approval) | `mega-context` skill, `studio plan validate / render / ready` |
| Segment N | Brief → gate → generate (one ~30 s request; cost notice; within standing limits) → inspect → QC → repair confirmed defects → record the observed ending → present → approve under the delegation → next segment | `continuity` + `quality-control` skills, `studio review present-segment` |
| Full set | After the last segment: put the numbered clips in the folder, show them all, wait for the person's answer | `studio deliver <p>` |
| Owner reply, one clip at a time only | "approve": the segment is approved, the human checks listed in the presentation are recorded, and the ending is accepted, all in one step. Anything else: exact words saved, the segment goes to changes requested, and learning + the least destructive repair follow | `studio review approve` / `studio review changes` |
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

## Reference video from Atria (OD-081)
A link to an Atria ad is the person's request to fetch that video. Do it when they send a link or say the download doesn't work:
1. Open the link (`https://app.tryatria.com/ad/<id>`) in the built-in browser. Most ad pages open without an account.
2. Read the address of the page's video (`document.querySelector('video').currentSrc`). It must be an `.mp4` on `cdn.tryatria.com`.
3. Download it into the project's `inputs/` folder, check that it plays (`ffprobe`), and register it with
   `studio plan register-asset <p> <file> --asset-id AST_REF_STYLE --type style_reference_video --purpose "<what to copy>"`.
4. Tell the person which ad you got and how long it is. Only its style is copied, never its script, people, branding or claims.

**It didn't work** (sign-in page, removed ad, no video)? Say so at once and what you saw. If it needs an account, ask the person to sign in
in the browser pane themselves, then try once more. Otherwise ask for the MP4 or a screen recording. Never guess what the video looks like,
never bypass a sign-in, and never type a password.

## Fixing a voice or a word (OD-081)
`tools/voice_convert.py` keeps the words of one recording and gives them another recording's voice. It is free and local.

| Problem | Do this |
|---|---|
| One wrong or unclear word | Make the phrase with Revana speech, convert it to the character's voice, and splice in only that word |
| A character sounds different in one clip | Convert that character's lines to their approved voice sample, with `--keep-intonation` |
| The whole narration needs another voice | Split voice and music first, then convert line by line, with `--keep-intonation` |

- `python tools/voice_convert.py convert <source.wav> <voice.wav> <out.wav>`. The voice sample is 5-25 seconds of clean speech.
- Convert only what has to change: without a graphics card, one second of speech takes about 15-30 seconds. Keep the computer plugged in.
- Listen for joins, transcribe the result again, and keep the picture untouched. Lessons: `memory/lessons/revoice-workflow.md`,
  `memory/lessons/common-words-can-misrender.md`.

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
- **Claims clearance (OD-081).** Only if the script makes product or health claims. EverWell scripts are cleared with the brand
  before editors get them, so the person only confirms that here:
  1. Right after the script is locked and **before** `studio plan ready`, register every claim line, with the words as written.
  2. Show the claims once, in one list, and give the person this one command for their own command window (PowerShell on Windows):
     `.\studio.cmd claims clear-all <project>` (Mac: `bash studio.sh claims clear-all <project>`). It lists the claims, asks for one
     code, and writes the sign-off record itself. The person doesn't have to supply anything else.
  3. Continue as soon as `studio claims status <p>` shows them cleared. If the script or a claim changes, they run it again.

  Never run it for them, never change the script, and never make a picture that promises a medical result. A claim marked
  `prohibited` stays blocked. If a claim is new or looks wrong to the person, they ask the team lead before typing the code.
- **GPT.** Real Everwell material is shared with GPT only after a data-sharing grant for that project (otherwise
  Claude-only).
