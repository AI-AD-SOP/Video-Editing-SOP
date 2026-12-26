---
name: ending-and-crash-recovery
description: End an ad on the product, not an empty room; a small filmed pouch can be pushed in for free; after a sudden shutdown look for files full of zero bytes and rebuild them from the edit record
metadata:
  type: feedback
---

**End on the product.** An ending on an empty room corner with drifting light read as fog and looked bad. The last picture should be the product, readable and large.
**Why:** the closing frame stays on screen longest and has to say what the ad was for.
**How to apply:**
- If the take shows the pouch too small, push in locally (up to about 1.9x) and lay the real product photo on AFTER the zoom: the label stays sharp, only the background softens. Start the shot on the frame where the splash is already up, so it lands on the cut and on the sound.
- Keep the approved sound track as it is (`-c copy`). Mixing the new take's water into it made the splash sound like a zipper; `earshot` on the one second showed it.
- Joining kept and new video: make both parts `.ts` and use the concat demuxer; joining raw `.h264` lost two frames. Check that the kept frames' hashes are identical.

**After a sudden shutdown** files being written can be full of zero bytes or cut off (clip v4, the ChatGPT call counter, another project's check files). `STALE_FILE` or a JSON error at "char 0" is the sign. Search the minutes around the stop for all-zero files and run a database quick check. A joined clip can be rebuilt exactly: `media_edits` stores the full ffmpeg command and the expected hash; restore only on an exact match, never pay again.

See also [[small-props-by-code]], [[untouched-footage-bit-exact]], [[pool-ad-closing-lessons]].
