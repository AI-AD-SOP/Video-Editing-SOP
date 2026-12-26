---
name: record-lessons-in-project
description: Owner 2026-12-21 - every lesson must also live in the project; run tools/sync_memory_lessons.py after any memory change and commit
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-21T05:34:54.281Z
---

Owner (2026-12-21): every lesson is always recorded in the project. Lessons that live only in this private memory folder are invisible to anyone else using the project. Editors get the lessons through the GitHub copy ([[project-goal-shared-sop]]).

**Why:** the owner wants the project itself to hold everything learned, so it can later be handed to other editors.
**How to apply:** after writing or updating any memory file, run `.venv\Scripts\python.exe tools\sync_memory_lessons.py` (copies to `memory/lessons/`) and commit those files; keep a recipe file next to every fix's work files. Rule written into CLAUDE.md "Persist everything important". Related: [[cleanup-after-each-ad]].
