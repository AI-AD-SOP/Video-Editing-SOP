# Setup and Installed Software

## Installed and verified (2026-11-23)
| Tool | Version | Installed via | Location |
|---|---|---|---|
| Python | 3.12.10 | `winget Python.Python.3.12` (user scope) | `%LOCALAPPDATA%\Programs\Python\Python312` |
| pip | 25.0.1 | bundled with Python | same |
| SQLite (inside Python) | 3.49.1 | bundled with Python | — |
| Git | 2.56.1 | `winget Git.Git` | `C:\Program Files\Git` |
| FFmpeg / FFprobe | 9.1 (gyan.dev full build) | `winget Gyan.FFmpeg` | `%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg_...` |
| Node.js / npm | 24.21.0 / 11.19.0 | already installed | `C:\Program Files\nodejs` |

How each was verified: version commands, plus a functional test. FFmpeg encoded a 1-second H.264 test clip
and FFprobe read back its codec, size and duration. Python created the virtual environment. Git
initialized the repository and made the baseline commit. winget verified every installer's hash.

## Project virtual environment
- Location: `.venv\` (git-ignored). Python 3.12.10, isolated from the rest of the computer.
- **No third-party packages are installed.** Everything so far uses Python's standard library only.

## Windows PATH note
Installers update PATH only for programs started **after** installation. If `python`, `git` or `ffmpeg`
says "not recognized", close and reopen the terminal (or restart the Claude app). Project scripts call
`.venv\Scripts\python.exe` directly, so they work regardless. Typing `python` alone can also launch the
Microsoft Store placeholder. If that happens, turn off the "python.exe" App execution alias in Windows Settings.

## Everyday commands (run from the project folder)
| Command | What it does |
|---|---|
| `studio status` | List projects / a project's segments |
| `studio budget show` | Show limits, authorization status, spending, pending requests |
| `studio terminal-check` | Check that owner confirmations work in your terminal (changes nothing) |
| `studio approve <project> <segment>` | **Owner only.** Approve the current version |
| `studio request-changes <project> <segment> --notes "..."` | **Owner only.** Reject with notes |
| `studio reopen <project> <segment> --reason "..."` | **Owner only.** Withdraw an approval |
| `studio budget authorize` | **Owner only.** Authorize loosened limits in `config/budget.json` |
| `studio backup` | Back up the state database |
| `studio sop verify` | Confirm the official SOP is present and unchanged |
| `studio next <project>` | Show where a project stands and the next authorized action |
| `studio validate <project>` | Deterministic preflight of a project's records |
| `.venv\Scripts\python.exe -m studio.traceability` (with `PYTHONPATH=tools`) | Regenerate the SOP traceability table |
| `tools\run_tests` | Run all automated tests (simulated, no network, no credits) |
| `tools\checkpoint "message"` | Git checkpoint + state backup before a major change |

In PowerShell, prefix with `.\` (e.g. `.\studio status`, `.\tools\run_tests`).

## Revana API key (owner only)
1. Create a key at https://revana.si.
2. In **your own** terminal, in the project folder, run `.\studio provider set-key`. Paste the key when asked. It is
   not shown, and it is asked for twice.
   - It is saved only in `.env`, which is git-ignored and not readable by Claude Code.
   - Never paste the key into the chat, into a command line, or into any other file.
3. Check the status without revealing the key: `.\studio provider config` shows `configured: true` and only the last
   4 characters.
4. Live checks (`.\studio provider check-auth --live`) run only after you authorize them.

**Separate safeguards.** Configuring the key does **not** enable spending. `config/budget.json`
(`paid_generation_enabled`, limits), your budget authorization and `ALLOW_PAID_REQUESTS` stay separate safeguards.

**Removing the key.** Delete the `REVANA_API_KEY=` line from `.env` yourself, or revoke the key at revana.si.

## Rebuilding on a new computer
```
winget install --id Python.Python.3.12 --exact --scope user
winget install --id Git.Git --exact
winget install --id Gyan.FFmpeg --exact
py -3.12 -m venv .venv        (or: python -m venv .venv)
tools\run_tests
```
