# Final assembly and delivery specification (Phase 12)

Code: `tools/studio/delivery/` (timeline, assemble, final, audio_post, composition). Profile:
`config/delivery_profile.json`. Templates: `templates/compositions/`. Demo: `tests/demo_phase12.py`, which builds
`examples/delivery-demo/` and its report in `reports/phase12-delivery-demo.md`.

## 1. Lifecycle
- **Project-level readiness** (computed, not stored): every segment is validly approved, with the hash, version and
  OD-007 revalidation checked by `segments.approval_status`.
- **Assembly states:**
  ```
  assembling → technical_qc → audiovisual_review → ready_for_owner_review → approved → exported
                  │                 │                     │
                  └──── failed (render or source problem) └── blocked (blocking finding, or the owner asked for changes)
  ```
  Any state can become **stale**. That happens when any input changes: a segment approval, version or bytes, the
  script ledger, the plan, or the delivery profile. History and old export files are kept; a stale draft can never be
  approved or exported.
- **Records:**
  - `assemblies`: timeline, delivery manifest, profile, render, QC (rows are never deleted);
  - `assembly_events`: append-only;
  - `final_decisions`: append-only, bound to `output_sha256` + `inputs_sha256`, with a unique nonce;
  - `delivery_exports`: append-only.

  Migration v12 backs up the database first.

## 2. Timeline (dry run: `studio assemble <p> --dry-run`)
- Segment order comes from the registered map 1..N. A missing, duplicated or reordered segment, or a mismatch with
  the plan, blocks.
- For each approved version, the timeline records:
  - the exact decoded frame count (framemd5) and PTS regularity, plus variable-frame-rate detection;
  - the rational `r_frame_rate` and the exact audio samples at the native rate;
  - the provenance: generated, or repaired (`media_edits`).
- Output ranges are computed with exact `Fraction` arithmetic: start and end frame, PTS, seconds and sample. The
  final segment keeps its natural length; nothing is padded, sped up or dropped to hit a duration.
- **Dialogue accounting:** every spoken ledger line appears exactly once, in script order (orphaned, duplicated or
  reordered lines block).
- **Audio longer than video** by more than 0.25 s blocks (`AUDIO_OVERHANG`: trimming could cut words). Smaller
  differences are padded with silence or trimmed at the segment end, and reported.

## 3. Rendering (FFmpeg first)
- **stream_copy:** all segments share codec, geometry, rate, pixel format, audio format and near-equal A/V lengths,
  so the concat demuxer copies the packets. Verified afterwards as **decoded-frame identity** per segment: the md5 of
  every decoded output frame equals the source.
- **encode:** any difference triggers one controlled encode:
  - exact frame trims; `fps=` only when rates differ; `scale` only to downscale to the shared 480p geometry
    (upscaling and aspect changes block);
  - `setsar=1`, yuv420p, bt709 tags, libx264 CRF 18 preset medium;
  - AAC 192k 48 kHz stereo, `-movflags +faststart`; no subtitle or data streams.

  Preservation is then **measured** as SSIM per segment versus the approved source (≥ 0.95 passes; below that a
  person decides). Bit identity is never claimed.
- Geometry: 480x854 (observed provider output, 0.07% off exact 9:16) is kept as is. Mixed sources are downscaled to
  the most common 480p geometry.
- Frame rate: a shared constant rate is kept. Mixed or variable rates are normalized to 24 fps; the per-segment frame
  counts are reported. Tested: the real 97-frame 24 fps smoke clip mixed with 30 fps clips.
- Outputs:
  - written to `projects/<p>/delivery/ASM-xxxxxx/draft.mp4` through a temporary file + `os.replace` (atomic);
    nothing is ever overwritten;
  - source hashes are re-checked after the render;
  - a render failure leaves no partial file and marks the assembly `failed`.

## 4. Full-ad checks (evidence kinds kept apart)
| Kind | Checks |
|---|---|
| deterministic | decode integrity, resolution, exact frame count, duration, audio presence and A/V length, **no caption/extra streams**, segment preservation (identity/SSIM), joins (4 frames around each join + audio levels + word timestamps + duplicate frame across the seam + black/frozen frames near it, against the transition contract), black/frozen/duplicate runs anywhere, loudness (BS.1770 via ebur128, advisory) |
| statistical_transcript | the whole assembled audio is transcribed locally (Faster Whisper small.en) and compared word by word with the immutable ledger, every line once and in order. Low-confidence differences stay "suspected, needs listening", never confirmed. End-of-ad truncation check. |
| human | voices, lip-sync, performance, consistency, story/pacing, joins (previews), claims/no captions: always the owner's |

A FAIL blocks. REQUIRES_HUMAN and UNVERIFIED items become owner attestations (never pre-ticked).
Join previews (3 s + 3 s, direct cut) are built from the approved sources, including repairs.

## 5. Final approval and export
- `final.review_package` subject = `final-approve:<project>:<ASM>:<draft sha16>:<inputs sha16>:<checks sha16>`.
  Approval requires:
  - an owner confirmation (terminal: `studio final approve`; or the dashboard owner session);
  - every attestation ticked;
  - the draft bytes unchanged;
  - current inputs.

  Replays, stale pages and a changed file are refused.
- `final.export` copies the **approved bytes** to `outputs/<project>/<project>-ASM-xxxxxx.mp4` and writes
  `.audit.json` and `.audit.md` (manifest, checks, costs, `published: false`). The hash is verified after copying.
  It never publishes or uploads.
- The final approval also writes one learning `success` record tied to the exact versions. It describes creative
  approval only, never commercial performance.

## 6. Audio post (opt-in)
- `studio audio-plan <p>` (or "Measure audio" in the dashboard) measures each segment and *proposes*:
  - gain toward the median segment (+3 / −6 dB caps, never above −1 dBTP);
  - 10 ms fades only at joins that are already near-silent.
- Nothing is applied unless someone builds a separate variant with the plan (`assemble(..., audio_plan=...)`). It is
  another draft with its own measurements and final approval.
- Never: voice replacement, pitch or speed changes, speech synthesis, music, added ambience. There is a single mixed
  track, so no voice isolation is claimed.
- The review loudness target (−16 LUFS / −1 dBTP) is configurable and **not** a claimed platform requirement.

## 7. Compositions (optional; default off)
- Manifests reference only:
  - reviewed templates (pinned by hash);
  - approved, hash-current assets;
  - owner-authorized text (overflow checked);
  - short scalar parameters (no markup or URLs).

  `diagnostic_overlay` is refused for production.
- `HyperFramesAdapter` reports **not installed** (see `HYPERFRAMES_INSTALL_PROPOSAL.md`).
- `SimulatedCompositionAdapter` (tests only) exercises preview, check, render, cancellation and QC failures.

## 8. Commands
```
studio assemble <project> [--dry-run]
studio final status <project>
studio final approve <project> <ASM>                  # OWNER ONLY
studio final request-changes <project> <ASM> --feedback "..."   # OWNER ONLY
studio final export <project> <ASM>
studio audio-plan <project>
```

## 9. Restart and rollback
- A crash during a render leaves the assembly `assembling` or `failed` and no partial MP4. Build a new draft.
- Old drafts and exports are never deleted.
- Restore a database backup with `studio backup`; migration v12 wrote one automatically.
