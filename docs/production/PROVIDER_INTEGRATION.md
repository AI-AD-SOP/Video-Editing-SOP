# Revana provider integration

**Code:** `tools/studio/revana/`. **Commands:** `studio provider …`. **Capabilities and prices:** `config/providers/revana.json`
(machine-readable; the source of truth for limits and prices). Revana (revana.si) is the only provider for every generated
asset: video, images, speech, music, voice/music split and upscaling (OD-074).

## Verification status
| What | Status |
|---|---|
| Seedance 2.5 video (references, dialogue, edits, repairs) | used for real: nine approved clips, 2026-12-22 |
| Muse Video 2 video | used for real: one 16-clip ad, December 2026 |
| Nano Banana Pro images | used for real: character sheet, 2026-12-22 |
| ElevenLabs V4 speech, vocal split, upscaler | request shape and price confirmed by Revana's free quote call, 2026-12-22. **No paid run yet** |
| Suno V6 music | request shape accepted by the free quote call, 2026-12-22; price from the public model list. **No paid run yet** |
| Everything | offline-tested against simulated answers (`tests/test_media_provider.py`, `tests/test_revana_provider.py`) |

## 1. Models and prices
Source: https://revana.si/data/models.json, read 2026-12-22. The ledger unit is $0.005 ("credit"). Prices older than 30 days
count as *unknown*, which blocks spending until they are re-read.

| Job | Model | Price | Limits |
|---|---|---|---|
| Video | `seedance-2.5` | 480p: $0.09/s; $0.11/s with a first frame; $0.059/s with video input | whole seconds 4-30; prompt 30,000 characters |
| Video (AI UGC and founder ads, OD-080) | `muse-video-2.0` | 720p: $0.05/s; about $0.09/s of clip sent + video made with a video input | 720p only; whole seconds 4-30; at most 10 pictures; reference clips 4-30 s; no first or last frame. Used for real, December 2026 |
| Images | `nano-banana-pro` | $0.04 (1K/2K), $0.08 (4K) | up to 8 input images |
| Speech | `elevenlabs-v4` | $0.21 per 1,000 characters | 5,000 characters; text and voice only (no stability setting) |
| Music | `suno-v6` | $0.058 per request (two tracks) | 10-360 s |
| Voice/music split | `suno-vocal-split` | $0.07 per track | 2-480 s; gives voice and music, not separate sound effects |
| Upscale | `video-upscaler` | $0.015/s to 1080p, $0.03/s 2K, $0.06/s 4K | 2-60 s and 50 MB per piece; 4K up to 15 s; billed in whole seconds |

- **Video references:** the bill is the rate x (reference seconds + generated seconds). Images and audio add no seconds.
- **Examples at 480p:** 30 s = $2.70 (540 credits). 30 s with a 3 s video reference = about $1.95 (389.4 credits).
- No automatic duration. No returned last frame: extract it locally.

## 2. API
`https://api.revana.si`, called only from `revana/transport.py`:
- `POST /v1/generations` starts a job, `GET /v1/generations/{id}` reads it;
- `POST /v1/generations/quote` prices a job without creating it (free);
- `GET /v1/balance` (free), `POST /v1/uploads` (files last 14 days).

`revana/client.py` `to_wire()` turns the studio's request into Revana's fields. Every request carries `max_cost_usd`, so a
dearer job is refused. Failed jobs are free.

## 3. Credentials
- The key is `REVANA_API_KEY` in the git-ignored `.env`, or an environment variable. Claude Code cannot read `.env`.
- **Owner setup:** `studio provider set-key` (hidden input, asked twice, never a command-line argument).
- The key goes only to `api.revana.si` over HTTPS. Authenticated calls never follow redirects.
- `credentials.redact()` removes keys, Bearer tokens and link parameters from everything displayed or stored as an error.

## 4. How a generation request flows
**The only routes:** `generate_segment()`, `generate_repair()`, `resume_generation()`, `generate_reference_asset()`,
`generate_music()` (also speech, voice takes and splits) and `upscale_video()` in `studio.pipeline`. In scripts use the classes in
`studio.revana.provider` and pass `model=prov.model`.

1. **Gate.** The continuity gate, plus `provider_request`, `no_unresolved_tasks` and `review_findings`.
2. **Budget.** The estimate is reserved. Unknown or old prices block the request.
3. **Intent recorded** in `provider_tasks` before anything is sent.
4. **Uploads** of the selected reference files only, checked for format, size and length. File names sent are content
   hashes. An upload is reused while it has more than 3 h left and the local file is unchanged.
5. **Create** is sent once and never retried automatically. The job id is stored the moment it arrives.
6. **Polling** with growing pauses (8 s to 60 s).
7. **Download** to a new versioned file, size-capped, with its SHA-256; then the FFprobe check (length ±0.75 s, size, shape,
   sound). The version is GENERATED, never approved automatically.

**Repairs** need a stored repair plan. First/last-frame mode is used only when no identity or product reference is mandatory;
otherwise the frames go in as reference images.

## 5. Duplicate spending and interruptions
- **A definite rejection** (a 4xx answer) costs nothing and is recorded as `rejected`.
- **An uncertain submission** (timeout after sending, 5xx, unreadable answer, no job id) keeps its reservation, blocks new
  generations and is **never resubmitted**. The owner checks the Logs page on revana.si and runs
  `studio provider reconcile <KT-…> --found-task-id …` or `--not-submitted`.
- **An interrupted wait or failed download:** `studio provider resume <project> <segment> --live`. It never resubmits.
- A job's cost is the cost Revana reports for that job, never a difference in the balance.

## 6. Voices
- Voice references go in as audio clips, only with recorded permission to use.
- Speech voices are listed in `revana.json` under `elevenlabs-v4`. Liam, Brian, Callum and Laura are the ones past ads used.

## 7. Commands
```
studio provider config | models [--model] | estimate | validate | preview | references   (read-only / dry run)
studio provider uploads | tasks | task KT-… | unresolved | spend                          (read-only)
studio provider check-auth --live | credits --live | resume <p> <n> --live               (live, not billable)
studio provider set-key | reconcile KT-… (--found-task-id X | --not-submitted)            (OWNER ONLY)
```
Paid generation has no command of its own. It happens only inside the pipeline.
