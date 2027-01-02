# .claude/skills/

Future reusable skills: step-by-step procedures Claude can invoke (e.g. 'plan a segment', 'run QC'). Each skill lives in its own folder with a SKILL.md.

Current skills: `ad-research`, `mega-context`, `continuity`, `quality-control` (Phase 9: inspection, QC, repair, owner report).


Phase 10 adds `multi-model` (routing, bundles, GPT tasks, arbitration).

## Copied from other authors (unchanged; each folder has its LICENSE)
| Skill | Source (commit) | License | Used for |
|---|---|---|---|
| `seedance-2-5` | OpenMontageInc/OpenMontage (`ba0f204e`) | AGPL-3.0 | Prompt-writing ideas for Seedance 2.5 |
| `find-skills` | vercel-labs/skills (`204afa81`) | MIT | Finding other skills |
| `graphify` | Graphify-Labs/graphify (`d249de36`) | Apache-2.0 | Looking up the studio's code quickly |
| `video-perception` | jordanrendric/claude-video-vision (1.4.0) | MIT | Looking through a video |
| `ponytail` | DietrichGebert/ponytail (5.3.3) | MIT | Small code changes, fewer tokens; loaded in every chat |
| `earshot` | Leonxlnx/earshot (`613c8674`) | MIT | Checking the sound of a clip (listening part only) |

**`earshot` listens; it does not hear like a person.** Tested 2026-12-22 on real clips: it found a planted dog bark and
breaking glass at the right times, and separated shouting from quiet talk. It ranked a robot-filtered voice as robotic, but only
weakly. It does not judge accents, pronunciation, acting or whether a voice matches a character: those stay with the transcript,
the pitch checks and the person reviewing. Treat its labels as hints and confirm at the timestamp. Never use its sound-making
commands for an ad unless the owner asks, and never its `llm` command, which uploads audio to Google.

**Project rules win over these skills.** `seedance-2-5` describes other providers (fal.ai, Runway, Ark) and OpenMontage
tools: use only its prompting advice. All generation goes through this studio's Revana pipeline.

## Nothing to install by hand
Everything the ads need is in this folder, so editors add no plugins. The parts taken from two plugins:
- `video-perception` (skill), `frame-describer` (agent) and `.mcp.json` come from the `claude-video-vision` plugin 1.4.0: they let Claude
  look through a video. The program itself is fetched by Node.js at the fixed version in `.mcp.json`, the first time it starts. Use only its
  **local** backend, so footage stays on the computer; never set up its Gemini or OpenAI backend.
- `ponytail` is the main skill of the `ponytail` plugin 5.3.3: it keeps code changes and replies small, which saves tokens. `CLAUDE.md` loads it
  in every chat, so nobody installs the plugin. It must not shorten production work.
