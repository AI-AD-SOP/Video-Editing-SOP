# Claude Code programmatic execution (`claude -p`) for the dashboard controller — research (Phase 12 §10)

Access date 2026-11-24. Documentation only: nothing was executed, and no live runner call was made. Sources:

- <https://code.claude.com/docs/en/headless>
- <https://code.claude.com/docs/en/legal-and-compliance>
- <https://code.claude.com/docs/en/authentication>
- <https://code.claude.com/docs/en/cli-reference>
- <https://code.claude.com/docs/en/permission-modes>
- <https://code.claude.com/docs/en/permissions>
- <https://code.claude.com/docs/en/hooks>
- <https://code.claude.com/docs/en/costs>
- <https://code.claude.com/docs/en/errors>

## Findings
1. **Supported mechanism.** Non-interactive mode `claude -p "<prompt>"` is the documented way to run Claude Code
   from scripts. Relevant flags:
   - `--output-format json`;
   - `--allowedTools` / `--disallowedTools` / `--tools`;
   - `--permission-mode` (`default`, `acceptEdits`, `plan`, `auto`, `dontAsk`, `bypassPermissions`);
   - `--max-turns` and `--max-budget-usd` (print mode only);
   - `--model`, `--append-system-prompt`, `--session-id`, `--setting-sources`, `--no-session-persistence`.
2. **`--bare` is NOT usable for us.** Bare mode skips CLAUDE.md, skills, hooks and plugins. The docs: "In bare mode,
   Claude Code never reads OAuth credentials or the system keychain". It therefore needs an API key, which means API
   billing. It would also skip the project rules. The docs say bare may become the default for `-p` in a future
   release: re-check before any live use.
3. **Authentication precedence.** Order:
   1. cloud provider variables;
   2. `ANTHROPIC_AUTH_TOKEN`;
   3. `ANTHROPIC_API_KEY`;
   4. `apiKeyHelper`;
   5. `CLAUDE_CODE_OAUTH_TOKEN`;
   6. profiles;
   7. the subscription login (`/login`).

   "In non-interactive mode (`-p`), the key is always used when present." The adapter therefore **removes**
   `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_USE_BEDROCK/VERTEX/FOUNDRY` and `CLAUDE_CODE_OAUTH_TOKEN`
   from the child environment. It refuses to run if an `apiKeyHelper` is configured, and it never creates
   `setup-token` credentials. The owner checks the active method with `claude auth status` / `/status`.
4. **Terms (legal-and-compliance).** Allowed: OAuth subscription use "is intended exclusively for purchasers of …
   subscription plans and is designed to support ordinary use of Claude Code"; the page also says it does not "prevent
   an end user from signing in to the unmodified Claude Code binary with their own Claude subscription". Not allowed:
   third-party products that route subscription credentials on behalf of other users. Product builders should use API
   keys. Advertised limits "assume ordinary, individual usage". The binary must not be modified.
   **Assessment:** our case is one owner, on their own PC, running the unmodified CLI with their own login and no other
   users. That is not the prohibited case. The docs do **not** explicitly say whether an automated local queue
   counts as "ordinary, individual usage". This remains the owner's decision; they may ask Anthropic. Not legal
   advice.
5. **Usage limits.** Subscription plans have rolling session and weekly allowances ("You've hit your session limit ·
   resets …"). Headless runs very likely share them (inferred, not stated). In `-p` mode the run ends with an
   execution error; in JSON output the message is in `result`.
6. **Permissions.** For scripts, `dontAsk` together with an explicit `--allowedTools` allow-list and `--max-turns`
   is the documented locked-down pattern. `bypassPermissions` / `--dangerously-skip-permissions` is "Isolated
   containers and VMs only"; never used here. Project `.claude/settings.json` rules apply in `-p`. Hooks and
   `.mcp.json` load without a trust dialog, so `--setting-sources` / `--strict-mcp-config` limit what loads.
7. **JSON result** (the SDK result message; the CLI is documented as the same):
   - fields: `type:"result"`, `subtype`, `is_error`, `result`, `session_id`, `num_turns`, `total_cost_usd` (a client
     estimate: not the subscription bill), `permission_denials`;
   - `subtype` values: `success | error_max_turns | error_during_execution | error_max_budget_usd`.

## Decision for Phase 12
- Build `tools/studio/controller/` with three adapters:
  - `ManualQueueController`: the default;
  - `MockController`: tests;
  - `ClaudeCLIController`: builds the exact command above, sanitizes the environment and parses the JSON.
- `ClaudeCLIController` is **disabled** until the owner authorizes live use in `config/controller.json` (owner
  decision). Tests use an injected fake process runner only.
- If eligibility or safe execution cannot be confirmed, the manual queue remains the mechanism
  (`studio tasks next` in a Claude Code session).
