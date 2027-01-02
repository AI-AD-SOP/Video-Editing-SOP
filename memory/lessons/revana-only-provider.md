---
name: revana-only-provider
description: "Every generated asset comes from Revana through the studio pipeline (OD-074); no other service, no money limit wanted"
metadata:
  type: feedback
---

Owner (2026-12-22, OD-074): Revana is the only provider, for video, images, speech, music, voice/music split and upscaling. No spending limit is wanted; do not ask for one.

**Why:** one provider, one budget. Music from another service was tried once and disliked.
**How to apply:** use the classes in `studio.revana.provider` through `studio.pipeline`; never call a connector directly. Pick the best Revana model per job; add a new one to `config/providers/revana.json` (limits, price, test) before its first paid use. `/v1/generations/quote` checks a request and its price for free. Speech, music, split and upscaling had no paid run yet on 2026-12-22: start with one short piece.
Differences from older ads: ElevenLabs V4 takes only text and voice (no stability); of the old voices only Liam, Brian, Callum and Laura exist; the split gives voice and music only; upscaling is $0.015/s. Related: [[final-edit-audio-preferences]], [[upscale-the-final-captioned-ad]].
