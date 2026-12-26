# Sign in with ChatGPT (SIWC) "plan usage": research and recommendation (2026-11-24)

**Status:** researched, then implemented OFFLINE on 2026-11-24 with the owner's authorization (see docs/production/MULTI_MODEL_ENGINE.md §0). No sign-in, no API calls, no data sent. Requested by the owner before
Phase 10 Stage B. Read from official public pages (developers.openai.com/siwc, /siwc/token-sharing-open-source and its
sub-pages: sign-in, models-and-inference, token-reference, errors-and-recovery, profiles-and-sessions,
preview-limitations, quickstart; developers.openai.com/cookbook/articles/sign-in-with-chatgpt), all HTTP 200 on
2026-11-24, no dates shown on the pages. Part of the sign-in page was read as a summary, not verbatim.

## What it is
- An optional "ChatGPT plan usage" capability of Sign in with ChatGPT.
- A locally run app signs the user in with their ChatGPT account and sends model requests that draw on the user's
  ChatGPT plan, not on API credits.
- **Eligibility:**
  - Apps: "open-source projects, personal projects that run locally, and selected private apps". Paid or remotely
    hosted apps need an interest form and waitlist.
  - Plans: "eligible ChatGPT Plus and Pro users". Other plans are not stated.
  - Status: preview ("At launch").

## How it works (documented)
| Item | Documented behaviour |
|---|---|
| Sign-in | OAuth authorization code + PKCE (S256) in the system browser; loopback redirect `http://127.0.0.1:<port>/...` (not `localhost`) |
| Client registration | dynamic: `client_id=dynamic_agent_client` + `agent_name_hint` + stable per-install `ext_agent_host_id`; issued client id saved and reused; **no client secret, no API key** |
| Scopes | `openid profile email offline_access resource.invoke chatgpt.tokens.use.direct`, resource `https://api.openai.com/v1`; the app must check `chatgpt.tokens.use.direct` was granted |
| Tokens | access token 1 hour; refresh token 30 days, rotating on every refresh (serialize refreshes); revocation endpoint from OpenID configuration; user can disconnect in ChatGPT Settings |
| Storage | protected local storage (owner-only file, atomic writes); never in logs, URLs, browser storage, source control |
| Inference | `POST https://api.openai.com/v1/responses` with the bearer token; **`store:false` and `stream:true` required**; complete only on `response.completed` |
| Models | account-specific list via `GET /v1/models` (visibility "list"); examples name `gpt-6.1-sol` and `gpt-6.2-sol` |
| Inputs | text, images and files when the model accepts them; **no audio, no video**, no Files upload |
| Rejected fields | `max_output_tokens`, `temperature`, `metadata`, `background`, `conversation`, `truncation`, `user`, … (we cannot cap output length per request) |
| Tools | function/custom tools only (we use none); no file search, code interpreter, hosted MCP |
| Limits | Plus: a five-hour usage limit **shared across all apps** using the plan (ChatGPT, Codex, this studio). Numbers not stated. Pro: no five-hour limit |
| Exhausted | HTTP 429 `subscription_sharing_usage_limit_exceeded`; OpenAI **never silently switches to API billing** |
| ChatGPT history | "Neither capability grants access to their ChatGPT conversations"; requests are `store:false`; **it cannot create or read ChatGPT projects or chats** |

## Not stated (must be verified with a real signed-in test)
- Whether `reasoning.effort` (e.g. "medium") is accepted.
- Whether strict JSON-schema output (`text.format`) is accepted. Our design needs it; if it is not accepted, every
  answer is still validated locally, and a malformed one is rejected.
- Exact Plus allowance numbers.
- Training/data-use terms for plan-funded traffic.
- Policy on unattended or automatic calls.
- Whether using a personal Plus plan for business/brand work is permitted (see OpenAI's terms; owner to check).

## Does the studio qualify?
**Probably yes, technically.** It is a personal project that runs locally, is not sold and is not hosted, and the
owner has Plus. Commercial use of a personal plan and data terms for Everwell material are **not settled by these
pages**: the owner must check OpenAI's terms and the brand's permission before real Everwell content is sent.
Synthetic tests are unaffected.

## Owner's other requests (2026-11-24)
- **"Access ChatGPT through my browser and create a ChatGPT project per video": not recommended, and not built.**
  - Driving the chatgpt.com website by automation is exactly what the Phase 10 spec (section 1) excludes. It is
    fragile and not an official integration.
  - The official route (SIWC) cannot create ChatGPT projects or conversations at all.
  - **Equivalent offered instead:** the studio keeps a named local "GPT workspace" per video/project, titled
    `<project> - <segment/task>`. It records every exchange (task, evidence ids, answer, decision), browsable locally
    and on the future dashboard.
- **"Medium thinking effort and GPT 6.2":** recorded as the owner's preference for the SIWC route: model
  `gpt-6.2-sol` (the 6.2 model named in OpenAI's SIWC example and our registry default), reasoning effort `medium`.
  - Both must first be confirmed available on the owner's account in the first signed-in test.
  - If `reasoning.effort` is rejected, the studio reports it and uses the model's default; it never silently switches
    models.
  - `gpt-6.2-astra` remains an explicit escalation option only if the owner asks.

## Recommended approach
1. **Add a second provider, "ChatGPT plan (SIWC)", behind the existing Phase 10 interface.**
   - Same bundles, schemas, validation, arbitration and data grants (new provider name `openai_plan`, default deny).
   - The paid API adapter stays as an optional fallback; the manual export also stays.
2. **Sign-in:** the owner runs `studio reasoning chatgpt-login`, which opens the system browser on auth.openai.com and
   catches the callback on 127.0.0.1. Tokens go to a git-ignored, owner-only credentials file (never logged, never
   shown to any model).
   - `studio reasoning chatgpt-logout` revokes the tokens.
   - Network stays in the single reviewed transport module (adds `auth.openai.com`; exact paths only).
3. **Requests:**
   - `store:false`, `stream:true`, no rejected fields, no tools, images inline;
   - cost recorded as "$0 API, plan allowance used";
   - a per-day/per-video call cap (a plan allowance is not unlimited and is shared with the owner's own ChatGPT use);
   - a 429 pauses GPT work and continues on the Claude path, never switching to paid API without the owner.
4. **Routing unchanged:** GPT only where risk justifies it, so the allowance is not wasted.
5. **Stage B (owner present):**
   - one sign-in;
   - one tiny synthetic request to confirm the model list, `gpt-6.2-sol`, reasoning effort, JSON schema and images;
   - then the synthetic plan-review test.

   No Everwell material until the owner grants it and confirms terms/rights.

**What needs the owner:** approval to implement this offline (code + tests, no sign-in), then a separate approval and
the owner's own browser sign-in for the live check.
