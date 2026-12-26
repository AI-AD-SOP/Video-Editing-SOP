# Controller execution guide (Phase 12 §10-§11)

**Question:** can the dashboard trigger Claude work automatically?

**Answer today: it prepares the work automatically, and Claude does it when a Claude Code session processes the
queue.** Running Claude automatically through the official CLI is built and tested with a fake process only. It
stays **off** until you authorize it. Research: `knowledge/models/claude-code-headless-research.md`.

## What happens automatically now (no Claude session needed)
- **Production control** (Final review page → Start / Pause / Stop, or `studio production start <project>`). While a
  project is running, the dashboard's worker repeatedly queues the **next safe step**, one at a time:
  - after a segment is generated: inspection, then QC;
  - after you approve a segment: "record the observed ending" (Claude);
  - after you accept the ending: "generate the next segment" (Claude, through the pipeline: gate, budget guard and
    cost notice);
  - when every segment is approved: the draft assembly is built locally.
- Local tasks run by themselves:
  - inspection, QC, previews and free repairs;
  - plan rendering and validation;
  - assembly and audio measurement.
- Nothing is queued while another task of the project is active. Nothing is queued while a paid request is
  pending.

## What needs Claude (the manual queue — default)
These tasks appear as **waiting for Claude**:

- recording the observed ending, generating segments, paid repairs;
- turning feedback into repair plans, the visual review, plan work, GPT consults.

To process them:
1. Open Claude Code in the project folder.
2. Say "process the dashboard tasks", or run `.\studio.cmd tasks next`.
3. Claude does each task with the normal skills and gates, then marks it done, blocked or failed.

## Optional: automatic Claude through the official CLI (OFF)
- **Mechanism:** the unmodified `claude -p` with your own subscription login, in this folder.
  - Fixed prompts per task type; task data fenced as untrusted.
  - `--output-format json --permission-mode dontAsk --max-turns 40`.
  - An allow-list of tools (read, edit, `studio` commands, read-only git) and a deny-list: every owner-only
    command, `--synthetic-owner`, web tools, `.env` / `secrets/`, the SOP and rules, git push/remote.
- **Never:**
  - `--bare` (it skips the project rules and your subscription login, and would need an API key);
  - bypassPermissions / `--dangerously-skip-permissions`;
  - an API key: `ANTHROPIC_API_KEY`, auth/OAuth tokens and every `*KEY*` / `*TOKEN*` / `*SECRET*` variable are
    removed from its environment, and it refuses to run if an `apiKeyHelper` is configured.
- **Limits:**
  - a usage or rate-limit message pauses the controller; the task goes back to the queue (paid tasks become
    "uncertain" and are never retried);
  - resume with `studio controller resume-after-limit`;
  - a permission denial blocks the task.
- **Terms (from Anthropic's docs):**
  - signing in to the unmodified Claude Code with your own subscription is allowed;
  - routing subscription access for other people, or building a product for others on it, is not;
  - advertised limits assume "ordinary, individual usage".

  The docs do not say whether an automated personal queue counts as ordinary use. That is **your call**; you may
  ask Anthropic. It also uses your subscription's usage allowance.
- **To enable it (owner only, in your own terminal):**
  ```powershell
  .\studio.cmd controller authorize --words "I authorize the dashboard to run Claude Code with my subscription for my own production tasks"
  ```
  Then check `claude auth status` shows your subscription, not an API key. To turn it off:
  `.\studio.cmd controller revoke`.
- **Never tested live:** no live `claude -p` call was made during development (not authorized). The first live run
  after authorization should be one low-risk task, such as `record_observation` on a synthetic project.

## Restart behavior
- Leases:
  - the worker leases each task for 5 minutes and renews it with a heartbeat;
  - after a crash, expired local tasks are re-queued;
  - tasks another live worker holds are left alone.
- Interrupted Claude tasks:
  - return to "waiting for Claude";
  - **paid ones become "uncertain"** and are never re-run (reconcile with `studio provider resume` / the owner's
    `studio provider reconcile`).
- Duplicate requests merge (a unique active task per kind, project, scope and payload). The budget guard
  independently blocks duplicate paid submissions.

## Commands
```
studio production start|pause|stop|resume|status|next <project>
studio controller status | run-once | resume-after-limit
studio controller authorize --words "..."    # OWNER ONLY
studio controller revoke
studio tasks list|next|show|start|done|block|fail|cancel
studio worker [--once]
```
