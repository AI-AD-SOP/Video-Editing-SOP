# Dashboard security and threat model (Phase 11)

Components:

- `tools/studio/dashboard/server.py`: the only network listener, on the reviewed allow-list in
  `tests/test_persistence_and_cli.py`;
- `dashboard/api.py`: views and actions over the existing services;
- `dashboard/tasks.py` and `worker_ops.py`: the queue and the local worker;
- `human.py`: the owner-browser confirmation channel;
- `static/`: the UI.

## What is protected

1. Owner-only decisions:
   - segment approval and change requests;
   - plan approval;
   - asset approval and rejection;
   - human QC verdicts;
   - defect resolution;
   - observation acceptance.
2. Spending (Revana credits, the OpenAI budget, ChatGPT-plan usage).
3. The locked script and the original files.
4. Credentials: none are ever served. `secrets/` and `.env` are never read by the dashboard.

## Threats and defences

| Threat | Defence | Test |
|---|---|---|
| Another computer on the network connects | Bound to `127.0.0.1` only | `test_binds_loopback_only` |
| A malicious website in the same browser (CSRF, DNS rebinding) | Host header must be `127.0.0.1:<port>` / `localhost:<port>`; POST needs a same-origin `Origin` and the per-session `X-CSRF-Token`; cookie `SameSite=Strict`; CSP `default-src 'self'`, `frame-ancestors 'none'` | `test_bad_host_refused`, `test_post_needs_same_origin_and_csrf` |
| Another local program or user reaches the port | No anonymous access: a session comes only from a **one-time** launch token (32 random bytes, 2-minute lifetime, consumed on first use) that is printed or opened by the process the owner started | `test_launch_link_is_one_time_and_cookie_is_httponly_strict`, `test_expired_launch_link_refused`, `test_unauthenticated_api_and_media_refused` |
| A stolen URL or browser history | The launch URL is useless after first use; the session id lives only in an HttpOnly cookie; nothing is kept in localStorage | same + `test_static_ui_served_with_strict_headers` |
| Automation approving on the owner's behalf | Owner capability exists only when the dashboard was started from an interactive terminal (`human.is_interactive`), or with `--synthetic-owner` on a non-production root. Otherwise the session is view-only. Confirmations are issued only in `human.py` (`confirm_in_browser`) for a registered, unexpired session and the **exact** displayed subject | `test_view_only_*`, `test_browser_confirmation_needs_live_session_and_exact_subject` |
| A stale page, replay or double click | Approval subjects hash the version, content hash, QC report, human checks, open defects and observation. A changed package means `STALE_PAGE` and nothing is recorded. Each action carries a unique `action_key`; a repeat returns the first outcome. All actions are written to the append-only `dashboard_actions` | `test_stale_subject_refused_and_nothing_recorded`, `test_consolidated_approval_records_and_unlocks_next_once` |
| Consolidation hiding a check | Each human check must be sent as literal `true`; blocking defects need an explicit resolution with a reason; sub-actions use `human.derive` from the one confirmation, and every existing guard still runs (approval gate, QC outcome, hash binding) | `test_human_checks_must_be_attested`, `test_blocking_defect_needs_explicit_resolution_with_reason` |
| Path traversal or reading arbitrary files | Media only for files registered in the database, manifests or inspection records; real path inside the project; symlinks refused; no directory listing. Upload names are sanitized; files are staged in `inputs/.incoming` and copied by the existing intake functions | `test_media_traversal_and_unregistered_files_refused`, `test_upload_image_registered_and_served_with_range` |
| Script injection through data (titles, feedback, model output) | JSON responses only; the UI builds DOM with `textContent` (no `innerHTML`); strict CSP | `test_markup_in_data_is_returned_as_json_text` |
| Leaking secrets | Responses never include tokens, keys or the session id; request logging is disabled (launch tokens never logged) | `test_no_secrets_in_responses` |
| Unbounded spending from the browser | The dashboard never calls Revana or a model. Paid work is a **controller** task that Claude runs through the pipeline (gates, budget guard, cost notice). The worker refuses paid repair levels (>2) | `test_worker_runs_local_task_and_controller_task_waits` |
| Resource exhaustion | JSON body limit 2 MB, upload limit 1 GB, streamed to disk | (code review) |

## Phase 12 additions
- New owner-only POST routes:
  - `/api/projects/<p>/assemble` and `/production`;
  - `/final/<ASM>/approve`, `/final/<ASM>/request-changes` and `/final/<ASM>/export`;
  - `/segments/<n>/accept-observation`.

  They use the same Host, Origin, CSRF, action-key and owner-session checks. A view-only session gets `VIEW_ONLY`
  (tested).
- **Final approval:** a browser confirmation of the exact package subject, bound to the draft bytes, the inputs
  fingerprint and the checks. Stale pages and replays are refused; the decision nonce is unique.
- **New media routes:** `/media/assembly/…`, `/media/join/…`, `/media/export/…` and `/media/export-report/…`. They
  serve only files registered in `assemblies` / `delivery_exports`, resolved inside the project's `delivery/` folder
  or `outputs/<project>/`. Exports download with `Content-Disposition: attachment`.
- **The dashboard still never calls Revana or a model.**
  - Production control only queues fixed task types.
  - The optional Claude Code CLI adapter is off by default. When enabled, it runs fixed prompts with restricted
    tools, never bypass/bare mode, and a sanitized environment (no API keys or tokens).
  - Browser input never becomes a command.
- **Leases:** a crashed worker's local tasks are re-queued; paid controller tasks become "uncertain" and are never
  re-run automatically.

## Residual risks (stated honestly)

- **A program running as the owner on the same computer** can read the terminal output or the browser profile, and
  can then act as the owner. This is the same trust boundary as the existing terminal confirmation. The guards are
  strong but **not impossible to bypass**.
- **Synthetic owner sessions** (`--synthetic-owner`) exist only for isolated demo and test studios. They are refused
  on the production root, and records are marked `synthetic-browser`.
- **A session started by the owner stays valid for 8 hours** in that browser profile. Use "Sign out of this dashboard"
  (Settings) or stop the dashboard (Ctrl+C) when you are done.
- **Owner-decision file fields** (SOP_ISSUES R-01) remain file fields that are not code-enforced. The dashboard never
  writes them directly; it uses the same service functions as the CLI.
