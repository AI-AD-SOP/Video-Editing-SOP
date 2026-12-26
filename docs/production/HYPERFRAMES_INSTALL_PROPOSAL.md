# HyperFrames: evaluation and pinned installation proposal (Phase 12 §7-§8)

**Status: NOT installed. Awaiting the owner's decision.** I installed, cloned, downloaded and ran nothing. Every fact
below comes from the official sources, accessed 2026-11-24:

- <https://github.com/heygen-com/hyperframes>, including its releases, LICENSE, package.json and the source of its
  telemetry and skills;
- <https://hyperframes.heygen.com/>, including the CLI, rendering, determinism and help pages;
- <https://registry.npmjs.org/hyperframes/latest>.

## 1. What it is
- An HTML/CSS/JS composition system. A composition is an HTML file with `data-width/height/fps` and clips with
  `data-start/duration`. It renders by seeking animations frame by frame in **headless Chrome**
  (puppeteer-core, `HeadlessExperimental.beginFrame`) and encoding with **FFmpeg**.
- Output: MP4 (default), WebM, MOV, GIF, PNG sequence or HLS; CRF quality; 1–240 fps. 480×854 is not explicitly
  documented, but no size limit is listed.
- Determinism: local renders "can shift by a pixel" across machines; `--docker` pins Chromium, fonts and the encoder.
- It does **not** improve generated character motion and does **not** repair continuity. It composes layers.

## 2. Version, license, requirements
| Item | Fact |
|---|---|
| Latest release | v0.9.91 (2026-11-24). v0.9.89 and v0.9.90 came out the same day, so the release pace is very fast. |
| npm package | `hyperframes@0.9.91`, Apache-2.0, ~26 MB unpacked, SLSA provenance |
| Node.js | >= 22. **Already installed on this PC: v24.21.0** (with npm), so no Node install is needed. |
| Chrome | Downloaded **at first run** by `hyperframes browser ensure` (cache `~/.cache/hyperframes`). The size is not documented; estimated 100–200 MB. |
| FFmpeg | Required; we already have it |
| OS | The Studio app supports Windows; the CLI says "any system". Windows 11 is not named explicitly. |
| RAM | Each render worker is a Chrome of about 256 MB; 1 worker at <= 8 GB RAM |
| Install scripts | None in the published package (no pre/postinstall) |

## 3. Network, telemetry, cloud
- **Telemetry is ON by default.** It goes to PostHog (`us.i.posthog.com`) and records command names, performance
  and a coarse system fingerprint. Disable it with `HYPERFRAMES_NO_TELEMETRY=1` and `DO_NOT_TRACK=1`.
- **Update checks and auto-install** run in the background. Disable both with `HYPERFRAMES_NO_UPDATE_CHECK=1` and
  `HYPERFRAMES_NO_AUTO_INSTALL=1`.
- **Cloud and paid features** exist: `auth login`, `cloud render` (uploads the project), `publish`/`share`, `lambda`,
  `capture <url>`, and Studio Pro at $25/month. Local renders are free with no watermark. We would use **none** of
  the cloud or paid features.
- **Agent skills** (`skills/`, `.claude/`): they send usage events, search a remote registry and source media,
  including from HeyGen. They would **not** be installed.

## 4. Security assessment
- Rendering executes the composition's HTML/JS in headless Chrome. The docs describe **no filesystem or network
  sandbox** for local renders; Docker mode is the documented isolation.
- Docker is not installed on this PC either. On Windows, the realistic isolation is a separate folder, a separate
  user profile or cache, environment variables for telemetry and updates, and only our reviewed templates. **That
  is not a sandbox:** Chrome could still read files the user can read and reach the network.
- Our own guard already blocks the main risk: compositions come only from reviewed local templates, never from model
  output (`tools/studio/delivery/composition.py`).

## 5. Comparison with the FFmpeg pipeline (built and tested in Phase 12)
| Need | FFmpeg path (now) | HyperFrames |
|---|---|---|
| Assemble approved segments, frame-accurate, no re-encode | Yes: stream copy with decoded-frame identity verified | Not its purpose |
| Mixed rates and geometry, controlled encode | Yes: tested, including the real 24 fps smoke clip | Not its purpose |
| Joins, audio, QC, transcript | Yes | No |
| Approved product end card / composited product insert | Possible with FFmpeg overlays, but limited typography and animation | **Strong**: HTML layout, fonts, precise placement, animation |
| Diagnostic overlays | Possible | Strong |

**Recommendation: do NOT install now.**
- The FFmpeg pipeline covers everything Phase 12 requires.
- End cards, inserts and text are never added by default, and no approved end-card asset or authorized text exists
  yet.
- Installing HyperFrames would add a downloaded Chrome and telemetry and update defaults that must be overridden,
  with no sandbox on this PC (Docker is not installed).
- Revisit it when the owner actually wants an approved end card or product insert for a real ad (Phase 13 or 14).

The adapter interface, composition manifests, reviewed templates and validation are built and tested with a
simulated adapter. `HyperFramesAdapter.available()` reports "not installed", and nothing is fabricated.

## 6. Pinned installation plan (only if the owner approves it later)
1. Use the existing Node.js v24.21.0 (no new runtime).
2. Create an isolated folder: `tools/hyperframes-sandbox/` (git-ignored), containing:
   - `package.json` pinned to `"hyperframes": "0.9.91"`, with no caret;
   - a committed `package-lock.json` with integrity hashes;
   - `npm ci --ignore-scripts`;
   - no global install.
3. Environment for every run:
   - `HYPERFRAMES_NO_TELEMETRY=1`, `DO_NOT_TRACK=1`, `HYPERFRAMES_NO_UPDATE_CHECK=1`, `HYPERFRAMES_NO_AUTO_INSTALL=1`;
   - `HYPERFRAMES_CACHE_DIR=tools/hyperframes-sandbox/cache`;
   - no inherited secrets (the same sanitizer as the controller);
   - working directory = the sandbox.
4. Run `hyperframes browser ensure` once (it downloads Chrome; the version is recorded), then `hyperframes doctor`.
5. Allowed commands only: `lint`, `check`, `render --quality local`. Never `auth`, `cloud`, `publish`, `lambda`,
   `capture` or the skills.
6. Benchmark on synthetic material against FFmpeg (same end card): output quality, duration accuracy, CPU/RAM,
   repeatability (render twice and compare hashes), and failure behavior.
7. **Storage estimate:** package and dependencies ~60–120 MB + Chrome ~150–250 MB ≈ **0.2–0.4 GB**.
8. **Rollback:**
   - delete `tools/hyperframes-sandbox/`;
   - remove `~/.cache/hyperframes` if created;
   - the adapter reverts to "not installed" automatically.
9. **Owner words needed** (example): "I authorize installing HyperFrames 0.9.91 in an isolated folder with
   telemetry and updates disabled, for a synthetic benchmark only."
