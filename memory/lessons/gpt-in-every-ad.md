---
name: gpt-in-every-ad
description: Owner wants GPT-6.2 working with Claude on every ad; hand over the 7 authorize-data commands at the start of each new project
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-08T22:30:12.477Z
---

Owner (2026-12-08, Reunion ad): work with GPT 6.2 on every ad. Each new project starts with NO OpenAI data grants, and only the owner can grant them.

**Why:** the owner expects GPT on plan review, segment prompts and QC; a missing grant silently drops GPT out.
**How to apply:** right after a new project's intake, give the owner the 7 `studio reasoning authorize-data <p> openai_plan <category>` commands in one message (commercial_use_confirmed, script, plan, character_images, footage_frames, measurements, transcripts; retention "store:false; local records only"). Then use GPT via `studio reasoning consult` for plan review, every segment prompt and the second QC. Related: [[owner-speed-fewer-review-rounds]].

**Every segment (OD-072, 2026-12-22):** GPT helps write each segment's prompt and checks the version being presented; the code blocks generating or presenting without it unless ChatGPT is unavailable or failed twice for that item. The owner's limit: it must not add much time, so run each call alongside Claude's own review (prompt ~80 s, check ~60 s). Earlier ads lost GPT partway because of the studio's own cap (20 calls per project per day, `PLAN_PROJECT_CAP`); if a call returns that code, tell the owner at once and give the `studio reasoning chatgpt-limits` command.
