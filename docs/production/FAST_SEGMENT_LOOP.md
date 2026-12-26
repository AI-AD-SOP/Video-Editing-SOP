# Fast segment loop (OD-044)

Target: one ~30 s segment in **about 8-10 minutes** from "start the segment" to "presented for approval".
Every gate, review, budget rule and owner approval still applies; this file only removes waste.

## Why the last ad was slow (measured from `state/studio.db`, Robert ad)
- Revana render time was not the problem: median **5.2 min**, 90th percentile 8.2 min per request.
- The problem was planning loops: **413 plan versions, 1,359 review passes** for 27 segments
  (SEG22: 14 versions / 52 reviews / 8.6 h; SEG25: 32 versions / 83 reviews / 38.7 h).
- Every reviewer read the whole plan (1.5 MB) and mega context (0.95 MB) on every pass: that is where the tokens went.

## The loop (per segment)
| Min | Step | Command / who |
|---|---|---|
| 0-1 | Skim every earlier approved segment, refresh environment notes | `.venv\Scripts\python.exe tools\env_skim.py <p> <n>` |
| 0-1 | Returning place without a matching approved frame? Cut one (OD-028, no approval needed) | `.venv\Scripts\python.exe tools\env_ref.py <p> <seg> <sec> <LOC> <AST_ID> "<what>" --shot S..` |
| 1-2 | Write the segment's shots ONCE, complete (beat by beat, framing copied from the matching earlier shot) | Claude, from the bundle |
| 2 | Build the bundle | `.venv\Scripts\python.exe tools\segment_bundle.py <p> <n>` |
| 2-3 | `studio plan record-version`, `render`, `compile`, `studio continuity brief` | Claude |
| 2-4 | **In parallel:** GPT writes the prompt (`prompt_specialist`, OD-044) **and** ONE `plan-reviewer` run (B-G + continuity findings, bundle only) | `studio reasoning consult prompt_specialist`; Agent `plan-reviewer` |
| 4-5 | Fold every MAJOR and MINOR fix into one edit. A new full review round only if a MAJOR changed staging; otherwise one short delta review of the changed shots | Claude |
| 5 | `studio plan ready`, `studio continuity ready`, generate (cost notice, no waiting) | pipeline |
| 5-10 | Revana renders (~5 min). Meanwhile prepare the QC checklist from the bundle | Revana |
| 10-12 | QC: deterministic and the `earshot` sound check at the same time, then **in parallel** one `qc-reviewer` **and** GPT's check (`studio reasoning consult visual_qc_reviewer <p> --segment N`, about 1 min, OD-072) on sampled frames; side by side with the previous segment's ending | `quality-control` skill |
| 12 | Present to the owner | `studio review present-segment` |

## Rules that keep it fast
- GPT works on every segment (OD-072): the prompt and the final check. Start each call at the same time as Claude's own
  review. Code blocks generating or presenting without it, unless ChatGPT is unavailable or failed twice for that item;
  the presentation then says so. GPT checks the version being presented, not every intermediate repair.
- Reviewers and GPT read **only** `plan/bundles/SEGnn.json` (≈100 KB, ~20× less than before). Earlier approved
  segments are frozen; never re-review them.
- One review round per segment. MINOR findings never open a new round.
- Never re-plan a whole segment for a local defect: repair the smallest interval (Phase 9).
- Code lookups: query the code graph first (`graphify query "<question>" --graph tools/graphify-out/graph.json
  --budget 800`, binary at `%USERPROFILE%\.graphify-venv\Scripts\graphify.exe`) instead of reading whole files.
  Refresh it after code changes with `graphify update tools` (local parsing, no AI calls, free).

## Environment lock (no drifting rooms or light)
- Every place filmed in an earlier segment must carry, per shot, an approved frame that matches that shot's angle
  (`generation.env_refs_only`). The brief is **BLOCKED** otherwise (`continuity/references.py`), and the frame is
  attached as essential.
- Same moment across the boundary: the accepted ending frame (+ motion excerpt) is attached automatically.
- If a segment still invents its own look, add `reference_overrides.previous_segment: "full"` (scene_match) so the
  whole approved previous segment is the look reference (costs rate × extra reference seconds).
- GPT gets the environments and environment notes (`ENV` item) and must describe each place exactly as filmed.

## Natural cuts
- Validator `JUMP_CUT`: a cut in the same moment and place that keeps the same shot size AND angle is MAJOR at a
  segment boundary (blocks generation) and MINOR inside a segment.
- Every multi-shot prompt carries: change shot size or angle, pick the action up mid-movement or on a look, no
  repeated action, no frozen first frame.
- Plan each boundary as a real cut (wide → close, or a 30°+ angle change) unless the plan locks the opening frame.
