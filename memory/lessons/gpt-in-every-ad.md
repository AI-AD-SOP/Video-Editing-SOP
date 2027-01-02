---
name: gpt-in-every-ad
description: ChatGPT is used on an ad only when the owner asks for it (OD-085, 2027-01-01); no data-grant commands by default
metadata:
  type: feedback
---

Since 2027-01-01 (OD-085) ads are made without ChatGPT. Claude writes the prompts, and a fresh independent Claude reviewer does the second check.

**Why:** the owner preferred the faster process of the Dewly Laundry Mistakes ad, which did not use it.
**How to apply:** do not hand over data-grant commands at the start. Only when the owner asks for ChatGPT on an ad: give the 7 `studio reasoning authorize-data <p> openai_plan <category>` commands in one message (commercial_use_confirmed, script, plan, character_images, footage_frames, measurements, transcripts; retention "store:false; local records only"), then run each call alongside Claude's own review. Related: [[standard-fast-process]].
