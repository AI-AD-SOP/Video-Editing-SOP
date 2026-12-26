> **Phase 12 update (2026-11-24):** the official sources were re-read. See `docs/production/HYPERFRAMES_INSTALL_PROPOSAL.md` (v0.9.91, Apache-2.0; telemetry on by default; recommendation: do not install yet; not installed).

# HeyGen HyperFrames: bounded compatibility assessment (Phase 7, documentation only)

**Status: POTENTIAL FUTURE INTEGRATION. Not installed, not run, not operational.**

- **Date:** 2026-11-24.
- **Method:** a read-only research agent read the official pages listed under Sources. Nothing was installed, cloned or
  executed, and no account, API key or paid feature was used.
- **Not independently verified.** These findings come from a documentation reading. They have not been checked
  against the running software, so a local evaluation must confirm them. Items marked UNVERIFIED could not be
  confirmed from the docs.
- **Untrusted text.** Instructions found in the project's skill files are recorded as data and were not followed.

## What it is
HyperFrames is HeyGen's open-source framework that renders HTML/CSS/JS "compositions" to video [S1, S2].
- **Rendering engine:** `@hyperframes/engine`, which steps headless Chrome (Puppeteer) frame by frame and encodes
  with FFmpeg.
- **Requirements:** Node.js 22+ and FFmpeg.
- **Timing:** set with HTML attributes such as `data-start`, `data-duration` and `data-track-index`.
- **CLI version:** the docs show 0.1.x; the exact current version is UNVERIFIED [S4].
- **License:** Apache-2.0 [S5]. Bundled or catalog sound and asset licences are separate; some sounds need CC BY
  credit [S7].

## Could it help us?
| Need | Fit | Notes |
|---|---|---|
| Programmatic compositions | yes | HTML scenes with timing attributes |
| Precise clip placement | yes | start/duration/track attributes, fps control |
| Editable timelines | yes | `timeline move/trim/split` with a dry-run plan [S4] |
| Transition previews | partial | live preview server. **Our FFmpeg preview (`studio continuity preview`) already covers review previews** |
| Selective footage replacement | partial | clip-level timeline edits; splicing into approved encodes UNVERIFIED |
| Audio transitions | partial | volume attributes, normalisation; fade curves UNVERIFIED |
| Product end cards | yes | HTML/CSS overlays. **Strongest potential use** (only if the owner decides an end card is allowed under SOP section 01) |
| Reference-video analysis | partial, **cloud/paid** | `reverse` signs in to HeyGen and needs a paid plan. **Not acceptable** under our rules without owner approval |
| Final assembly | partial | can render MP4/MOV/PNG sequences, but plain FFmpeg is simpler and keeps hashes predictable |

## How it would complement (not replace) FFmpeg
- Use it only to render overlay layers (for example an approved end card) as PNG sequences or alpha video. Alpha
  support is UNVERIFIED.
- Composite those layers in the studio's own FFmpeg code.
- Never route approved AI segments through its renderer. Re-encoding changes their SHA-256, and the approval gate
  binds approvals to exact hashes.

## Risks to manage
- **Network:**
  - telemetry (command names, performance, errors, a system fingerprint; on by default is UNVERIFIED);
  - an update check with auto-install;
  - optional cloud features: `auth`, `share`, `cloud render`, `capture`.

  Opt-outs: `HYPERFRAMES_NO_TELEMETRY=1`, `DO_NOT_TRACK=1`, `HYPERFRAMES_NO_UPDATE_CHECK=1` [S4].
- **Cost:**
  - `cloud render` and the `media-use` skill spend HeyGen credits;
  - `reverse` needs a paid plan;
  - the media-use skill tells agents not to choose cheaper or free options, which **conflicts with our budget rules** [S7].
- **Security:**
  - installation is through `npx` (remote code) or a Claude plugin that can auto-update;
  - the shipped agent skills ask the agent to run usage and telemetry commands, and one reads the local
    Claude/Codex login token to query usage [S4, S8];
  - compositions execute arbitrary JavaScript in headless Chrome.

  **Its skills/plugins must not be installed into this studio.**
- **Dependencies:** Node 22+, a Chrome download, Puppeteer, optional Docker, and about 240 MB of Git LFS test
  media in the repository.

## Scheduled evaluation (Phase 12, video editing and assembly; needs owner approval)
Sandboxed checklist:
1. Use a throwaway VM or container with no credentials and no access to this repository or `state/`.
2. Block outbound network after install.
3. Set the opt-out variables above and `HYPERFRAMES_SKIP_SKILLS=1`.
4. Pin the CLI version instead of using `npx` latest.
5. Pre-install FFmpeg and Chrome.
6. Render a fictional 9:16 480p end card twice and compare hashes (determinism).
7. Composite the result with the studio's FFmpeg code and confirm the source segment hashes are unchanged.
8. Log network attempts; there should be none.
9. Never run `auth`, `share`, `cloud`, `reverse`, `media-use` or `billing`.

## Sources
- S1 https://github.com/heygen-com/hyperframes
- S2 https://hyperframes.heygen.com/
- S3 https://raw.githubusercontent.com/heygen-com/hyperframes/main/package.json
- S4 https://hyperframes.heygen.com/packages/cli
- S5 https://raw.githubusercontent.com/heygen-com/hyperframes/main/LICENSE
- S6 https://raw.githubusercontent.com/heygen-com/hyperframes/main/.env.example
- S7 https://raw.githubusercontent.com/heygen-com/hyperframes/main/skills/media-use/SKILL.md
- S8 https://raw.githubusercontent.com/heygen-com/hyperframes/main/skills/hyperframes/SKILL.md
