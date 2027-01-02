---
name: cleanup-after-each-ad
description: "Owner wants disk space freed after every finished ad with tools/cleanup_project.py, keeping lessons, SOP, approved takes and evidence"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-02T21:50:20.233Z
---

Owner (2026-12-02): remove unneeded files after each finished ad (the goal is thousands of ads), and keep everything the studio learns from. Also: use the find-skills skill to find/install skills that make each video better (global CLAUDE.md: install without asking, report afterwards).

**Why:** ~3-8 GB per ad of QC frames, discarded takes and repair intermediates; thousands of ads won't fit.
**How to apply:** at the end of each ad: record lessons (studio lesson create, linked to owner feedback), then run `tools\cleanup_project.py <project>` as a dry run, show the totals, get the owner's OK for the permanent deletion, then `--apply` (protect unapproved/pending segments with --skip-segment, and the final ad / chosen music with --keep-output). It never touches approved/current takes, plans, records, scripts or the database. At the start of each ad, search find-skills for relevant skills. Related: [[owner-wants-full-autonomy]].

**Finished videos (owner, 2026-12-22):** removing the final video is a standard step after every finished ad (after captions and upscaling), so they don't pile up. Name the exact files, ask whether they are saved in the person's Google Drive, wait for the yes, then move them to the Recycle Bin. Don't search their Drive to work it out. Approved clips stay.

**Whole folder, not just videos (owner, 2026-12-22):** the owner wants the project neat after every ad. Use `cleanup_project.py <project> --finished` (name never-approved segments with --skip-segment), and also check the project root for audio exports (.MP3), caption files and empty folders of that ad. The plain mode misses most of the space (QC images, mixes, test renders, duplicate clips).

**Reference videos too (owner, 2026-12-31):** `--finished` also removes the reference video, character sheets, place pictures and everything else that takes up space and that later ads don't need. Approved clips, voice samples, caption and upscale recipes, plans and records stay. Committed pictures can be restored from the git history; reference videos cannot. Burn the captions first (they copy the reference video's style). Keep a source video that a later ad may reuse (a founder's avatar) with `--keep-output`.

**Timing (owner, 2026-12-22):** clean up only after the full ad is finished and approved, never during an ad. Then commit and run `tools\publish.py --push` as the last step. Every upload replaces the history on GitHub, so only the newest version is online (owner, 2026-12-31); the tool does this by itself.
