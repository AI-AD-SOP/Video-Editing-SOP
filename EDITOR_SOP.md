# Editor SOP: rules, costs and help

To make ads you only need the guides: set up your computer once ([Windows](GUIDE_1_SET_UP_WINDOWS.md) or
[Mac](GUIDE_1_SET_UP_MAC.md)), then [make an ad](GUIDE_2_MAKE_AN_AD.md). This page is for looking things up.

## Rules
1. **Keys stay private.** Never put one in the chat, a screenshot or GitHub.
2. **Finish the script first.** If a line must change later, get a new final script.
3. **Health claims:** use only the approved script. Never ask for visuals that promise a medical result. The claims in approved EverWell
   scripts are already cleared with the brand: Claude gives you one command to confirm them. Is one new, or does it look wrong? Ask the
   team lead first.
4. **All the clips first, one review at the end.** Claude makes and checks every clip, then you watch them all and send your fixes in one
   message. Clips are about 30 seconds long; only the last one may be shorter. Check the characters well before you approve them: every
   clip copies them. You can still ask for one clip at a time.
5. **One ad per chat, one chat at a time.** It also saves your Claude usage.
6. **EverWell work only.** Don't use the team's Claude for personal projects or other clients. Usage is monitored.
7. **Don't share your Claude login** with anyone.
8. **Keep hitting your usage limit on EverWell work?** Tell the team lead, who can look at upgrading your seat.
9. **All video is made through Revana.** You can add your own skills and connectors to Claude, but never make video with them.

## Which video model
Claude suggests one for each ad and waits for your answer before it makes any clip.

| Model | Use it for | Makes | 30 seconds cost about |
|---|---|---|---|
| **Muse** | AI UGC and founder ads. Not dramas yet: it needs more testing there. | 720p | $1.50 |
| **Seedance** | Dramas and everything else | 480p | $2.70 |

Prices are from December 2026, for one try without fixes. The final video can be upscaled to 1080p either way.

## Changing how it works
The way of working is a starting point, not a strict rule. Ask Claude to change a step, a rule or a tool, for one ad or for good.
You don't need the team lead, and nobody else's copy changes.

- Ask Claude instead of editing files in `sop`, `config`, `state`, `secrets` or `.claude` by hand.
- Leave the SOP PDF as it is: video-making stops if it changes. Claude adds new rules next to it.
- Don't upload changes to GitHub. If one would help everyone, tell the team lead.

## Cost
Claude states the cost before each paid step, then continues without waiting. To see the total, ask
*"How many credits has this ad used?"* Our first five ads used about 7,400 to 66,500 credits each (roughly $37 to $332
at $0.005 per credit). Most of the difference is retries, so clear feedback saves money.

## If something goes wrong
Each guide ends with a help table. Also:

| What you see | What to do |
|---|---|
| "No key", or "paid switch is off" | Repeat Guide 1, Step 5. |
| The Revana balance is too low | Add credits to your Revana account. |
| Claude stops because of a health claim | Run `.\studio.cmd claims clear-all [project]` in PowerShell (Mac: `bash studio.sh claims clear-all [project]`), read the list, and type the code it shows. Then send Claude: *"continue"*. |
| You can't download a video from Atria | Send Claude the Atria link. It tries to get the video itself, and tells you if it can't. |
| Claude gives you a command to run | Read what it says the command does, then run it in the command window (Guide 1, Step 5). Some confirmations only work when you type them. |

## Getting a newer version
**Your copy never changes by itself.** Changes the team lead makes don't reach it, so the rules stay the same for your
whole ad. To get the newest version:

1. Finish the ad you are working on first.
2. Download the ZIP from GitHub again and unzip it into a **new** folder, for example `AI-Ad-Studio-2`. Never unzip it
   over the old folder: that mixes two versions.
3. Do Guide 1 again in the new folder, including your key.
4. Your own changes are not in the new download. Ask Claude to bring over the ones you want from the old folder.
5. Keep the old folder. Your earlier ads and their approvals live there, so make any later changes to them there.

---

## Setup checklist for Claude
For Claude, when an editor asks to set up a computer. Installing the items below is authorized; nothing else is.
Skip what is already there. Never read or write `.env`; the editor does Guide 1, Step 5, themselves.

**On a Mac:** run `bash tools/setup_mac.sh` in the background instead of items 1 to 4 and the installs in item 6 (it is safe to
run again). If it says Homebrew is missing, the editor does the Homebrew part of Guide 1, Step 4 themselves, because it needs
their password. If the alias `.venv/Scripts` is missing, approvals are not recorded: the script makes it. Then do items 5 to 8
with the Mac commands (`CLAUDE.md`, "Windows and Mac"), and ask the editor to restart the Claude app.

**On Windows:**

1. `winget install --id Python.Python.3.12 --exact --scope user`, `winget install --id Git.Git --exact`,
   `winget install --id Gyan.FFmpeg --exact` and `winget install --id OpenJS.NodeJS.LTS --exact`. If a new command is not found, ask the editor to restart the Claude app.
2. `py -3.12 -m venv .venv`, then `.venv\Scripts\python.exe -m pip install -r requirements-inspection.txt`.
3. `.venv\Scripts\hf.exe download Systran/faster-whisper-small.en --local-dir models/faster-whisper-small.en`. The
   SHA-256 of `model.bin` must be `62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a`.
4. Load the shared research: `.\studio.cmd research import <file>` for each
   `knowledge/advertising/datasets/2026-11-24-*.json`.
5. Check: `.\studio.cmd sop verify`, `.\studio.cmd chat status` (`hook_configured: true`, and at least one entry once
   the editor has sent a message in a new chat), `.\studio.cmd provider config`, `.\studio.cmd budget show`.
   Before the first paid request `budget show` can say "Authorized: NO". That is normal: the settings in
   `config/owner_decisions.json` are accepted automatically at the first paid request.
6. Skills: all of them are in `.claude/skills/`, and the video viewer is in `.mcp.json`. The editor installs no plugins. Check that the
   `claude-video-vision` tools are loaded; if not, ask the editor to restart the app and allow the project's tool server.
   Then call `video_configure` with backend `local`, so footage never leaves the computer.
   For code lookups, install graphify in its own environment: `py -3.12 -m venv "$HOME\.graphify-venv"`, then
   `& "$HOME\.graphify-venv\Scripts\python.exe" -m pip install graphifyy==0.9.124`, then
   `& "$HOME\.graphify-venv\Scripts\graphify.exe" update tools`.
   For checking sound, install earshot the same way: `py -3.12 -m venv "$HOME\.earshot-venv"`, then with its `python.exe`:
   `-m pip install torch --index-url https://download.pytorch.org/whl/cpu`, then
   `-m pip install "earshot[listen,images] @ git+https://github.com/Leonxlnx/earshot@613c86743cc912c1dbbbf7a8c54ac472184b5b05"`,
   then `& "$HOME\.earshot-venv\Scripts\earshot.exe" doctor --fetch` (about 2.6 GB in all).
   For fixing voices, install Seed-VC: `.venv\Scripts\python.exe tools\voice_convert.py setup` (about 1.5 GB; the first use downloads
   about 3 GB more).
7. Keep this copy fixed. If there is no `.git` folder, run `git init -b main`, `git add -A` and
   `git commit -m "Downloaded version"`, so work can be saved locally. If the folder was cloned, run
   `git remote remove origin`. Never pull, fetch or download project updates into it.
8. Report in plain language what is ready and what the editor still has to do.

ChatGPT works with Claude on every segment: it helps write the prompt and checks the clip before the editor sees it. The
editor signs in with their own ChatGPT plan (`docs/production/CHATGPT_SIGN_IN_GUIDE.md`) and, at the start of each ad,
runs the data-grant commands Claude gives them. Without a ChatGPT sign-in, ads still work with Claude only.
