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
**How to apply:** at the end of each ad: record lessons (studio lesson create, linked to owner feedback), then run `tools\cleanup_project.py <project>` as a dry run, show the totals, get the owner's OK for the permanent deletion, then `--apply` (protect unapproved/pending segments with --skip-segment, and the final ad / chosen music with --keep-output). It never touches git-tracked files, approved/current takes, inputs/assets/plan/reviews or the database. At the start of each ad, search find-skills for relevant skills. Related: [[owner-wants-full-autonomy]].

**Finished videos (owner, 2026-12-22):** removing the final video is a standard step after every finished ad (after captions and upscaling), so they don't pile up. Name the exact files, ask whether they are saved in the person's Google Drive, wait for the yes, then move them to the Recycle Bin. Don't search their Drive to work it out. Approved clips stay.

**Whole folder, not just videos (owner, 2026-12-22):** the owner wants the project neat after every ad. Use `cleanup_project.py <project> --finished` (name never-approved segments with --skip-segment), and also check the project root for audio exports (.MP3), caption files and empty folders of that ad. The plain mode misses most of the space (QC images, mixes, test renders, duplicate clips).

**Timing (owner, 2026-12-22):** clean up only after the full ad is finished and approved, never during an ad. Then commit and run `tools\publish.py --push` as the last step.

**Update 2026-12-25 (Water's Perfect, Seedance):**
- `--finished` may refuse because of unused, empty clip numbers above the last clip: name them with `--skip-segment`.
- Name both final videos with `--keep-output` until the person confirms that they are saved; the tool lists everything else in `outputs/`.
- The paid upscaled clips in `outputs/upscaled/` are on the list too. Tell the person: without them a later caption change on the
  1080p video needs a new paid upscale.
- While another ad is being made in a second chat, keep all database backups (`--backups-keep 9999`), because both ads share them, and
  wait with the GitHub upload until that ad is finished too.
