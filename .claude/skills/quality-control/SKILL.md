---
name: quality-control
description: Run the Phase 9 quality-control and selective-repair workflow for a generated segment version: local technical/audio/shot inspection, exact dialogue verification, evidence frames, independent AI review, the consolidated QC report, transition inspection, defect handling, least-destructive repair planning, local repairs, automatic re-inspection, and the owner review report. Use after every generation or repair, before asking the owner to approve a segment, and when analysing a reference ad.
---

# Quality-control workflow (resumable; every step is cached by footage fingerprint)

Rules and details: `docs/production/INSPECTION_ENGINE.md`. Nothing here approves anything or spends credits.

1. **Retrieve lessons** for QC: `studio learning context --stage post_generation_qc --brand everwell --project <id>`
   (record `studio learning apply` decisions, then `studio learning close`).
2. **Inspect** the current version: `studio inspect segment <project> <n>`.
   It measures technical properties, audio, cuts vs the plan, transcribes locally (plus a script-primed verification
   pass), compares every word with the ledger, extracts targeted frames + contact sheets, and records defects.
   If `plan_ledger_conflicts` is not empty: stop and tell the owner (never change the script).
   **Listen** at the same time with the `earshot` skill (local, about a minute per clip):
   `& "$HOME\.earshot-venv\Scripts\earshot.exe" timeline <clip>` (Mac: `~/.earshot-venv/bin/earshot timeline <clip>`), plus one
   `api.match` script with the wanted and unwanted sounds. Labels are hints: confirm each unexpected sound at its timestamp
   before recording a defect. Limits: `.claude/skills/README.md`. If earshot is not installed, say so; never report the sound as checked.
3. **Transition** (segment 2+): `studio inspect transition <project> <n>`.
4. **Look** at the contact sheets/frames (Read the PNGs) or delegate to the `qc-reviewer` agent for an independent
   view. Need more evidence? `studio inspect frames <project> <n> --interval A B --dense-fps 8` (or `--at T…`).
5. **Record AI reviews** bound to the frames actually viewed: `studio inspect review <project> <n> --category …
   --verdict … --reviewer "claude (AI, frames only)" --method contact_sheet_inspection --manifest <dir> --sheets …
   --notes "…" [--findings file.json]`. Fails become SUSPECTED defects. Never use `--kind human` (owner only).
6. **QC report**: `studio inspect qc <project> <n>` (use `--dry-run` first). Outcome is computed:
   `repair_required` -> CHANGES_REQUESTED; `incomplete` -> still unverified items; `ready_for_owner` -> AWAITING_APPROVAL.
7. **Suspected defects**: verify with more evidence (dense frames, measurements). Only the owner confirms by eye/ear
   (`studio inspect defect-confirm … --method human`) or resolves (`studio inspect defect-resolve …`). Show them the
   exact command, with timestamps to check.
8. **Repair** (confirmed defects only): `studio inspect repair-plan <project> <n>` ->
   `studio inspect repair-preview <plan>`. Levels 1-2 (local, free): `studio inspect repair-apply <plan>` (re-inspects
   automatically). Levels 4-6 run only through the pipeline (`studio.inspection.loop.execute_plan` ->
   `pipeline.generate_repair` / `generate_segment`) with the OD-011 cost notice and budget guard; real production stays
   disabled until the owner sets standing limits. Never repeat a failed strategy; keep repairing
   and re-inspecting until no known flaw is left (OD-070), at most 20 failed attempts per defect.
9. **Owner report**: `studio inspect report <project> <n>`: give the owner the file, what was measured, what an AI
   judged from N sampled frames, what needs their eyes and ears, open defects, and the exact `studio approve` /
   `studio request-changes` command for them to run.
10. **Feedback**: record the owner's exact words (`studio feedback add`) and follow LEARNING_ENGINE.md.

**Reference ads** (research, not production): `studio inspect reference <file> --advertiser … --collection resilia`,
look at the contact sheets, then `studio inspect reference-confirm-frames <ad> --frames N --reviewer … --notes …` and
add time-coded visual observations. Never store competitor script text; never infer commercial success.

**Whole advertisement (Phase 12):** when every segment is approved, run `studio assemble <p> --dry-run` (check the
timeline), then `studio assemble <p>`. Read the full-ad checks: a FAIL (e.g. a discontinuous join) means planning a
local fix or a scoped repair through the guarded pipeline (never effects to hide it). "Needs you" items go to the
owner's final review. Never approve the final ad; the owner does (`studio final approve`, owner only). Spec:
`docs/production/DELIVERY_SPEC.md`.

**Pronunciation (OD-014):** a mispronounced guide word is a dialogue defect for a person to confirm by listening.
The transcript may show the respelling (e.g. "Sistine" for cysteine): that alone is not a script error. Repair order:
1. regenerate the smallest interval with the guide's spelling;
2. after two failed takes, use the backup spelling;
3. then report (the owner's guide also suggests recording the word through a voice changer: the owner's call).
