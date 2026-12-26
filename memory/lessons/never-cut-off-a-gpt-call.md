---
name: never-cut-off-a-gpt-call
description: never put a time limit on a ChatGPT consult; a killed call holds the shared slot for 30 minutes for every chat
metadata:
  type: feedback
---

Run `studio reasoning consult` (and any script that calls it, such as a project's go.sh) as a background job without `timeout`.

**Why:** a call killed by a 110 s limit stayed "submitted" in the records, so every later call, in every chat, was refused with CONCURRENCY until the 30-minute cut-off (Seedance pool ad, clip 1).

**How to apply:** start it in the background and read its output when it ends. If the slot is already held by a dead call, never edit the records: use the documented Claude path (two refused calls) or wait. Related: [[gpt-in-every-ad]].
