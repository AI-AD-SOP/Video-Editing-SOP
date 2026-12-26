# OpenAI API research

Researched 2026-11-24 from official OpenAI documentation (public pages only; no API calls).

**Method note.** Pages were read with a fetch tool that turns each page into text and then summarizes it. Short quotes
below are as reported by that tool. Re-check any number that will drive a cost or limit before you rely on it in code.
Nothing here was tested against the live API.

## 1. Sources

| Requested URL | Final URL fetched | Status | Date |
|---|---|---|---|
| platform.openai.com/docs/overview | developers.openai.com/api/docs/overview | ok (the platform.* docs paths redirect to developers.openai.com; this one was fetched directly) | 2026-11-24 |
| platform.openai.com/docs/models | developers.openai.com/api/docs/models | redirected (301), ok | 2026-11-24 |
| model page gpt-6.2-astra | developers.openai.com/api/docs/models/gpt-6.2-astra | ok | 2026-11-24 |
| model page gpt-6.2-sol | developers.openai.com/api/docs/models/gpt-6.2-sol | ok | 2026-11-24 |
| model page gpt-6.1-terra | developers.openai.com/api/docs/models/gpt-6.1-terra | ok | 2026-11-24 |
| model page gpt-6-luna | developers.openai.com/api/docs/models/gpt-6-luna | ok | 2026-11-24 |
| model page gpt-audio-1.5 | developers.openai.com/api/docs/models/gpt-audio-1.5 | ok | 2026-11-24 |
| guides/images-vision | developers.openai.com/api/docs/guides/images-vision | ok | 2026-11-24 |
| guides/structured-outputs | developers.openai.com/api/docs/guides/structured-outputs | ok (read in 2 parts) | 2026-11-24 |
| guides/your-data | developers.openai.com/api/docs/guides/your-data | ok | 2026-11-24 |
| guides/reasoning | developers.openai.com/api/docs/guides/reasoning | ok | 2026-11-24 |
| guides/file-inputs | developers.openai.com/api/docs/guides/file-inputs | ok | 2026-11-24 |
| guides/audio | developers.openai.com/api/docs/guides/audio | ok | 2026-11-24 |
| api-reference/responses | developers.openai.com/api/reference/resources/responses (301); the create method was read at .../responses/methods/create.md | redirected, ok (561K chars, read in 6 chunks) | 2026-11-24 |
| platform.openai.com/pricing | developers.openai.com/api/docs/pricing | ok | 2026-11-24 |
| guides/rate-limits | developers.openai.com/api/docs/guides/rate-limits | ok | 2026-11-24 |
| api-reference/models | developers.openai.com/api/reference/resources/models/methods/list | ok | 2026-11-24 |
| help.openai.com/en/articles/9039756 | same | ok | 2026-11-24 |
| developers.openai.com/codex/auth | learn.chatgpt.com/docs/auth | redirected (308), ok | 2026-11-24 |
| developers.openai.com/codex/pricing | learn.chatgpt.com/docs/pricing | redirected (308), ok | 2026-11-24 |
| web search: video input (restricted to OpenAI domains) | results only, mostly older cookbook and community pages | ok, older material | 2026-11-24 |

## 2. Models (current flagship text and vision models)

The models page shows four flagship models. It lists **no "mini" or "nano" variants** for this generation; the cheaper
tiers are named Sol, Terra and Luna. Older models such as `gpt-5.4-mini` and `gpt-5.4-nano` still appear on the pricing page.

| Field | gpt-6.2-astra | gpt-6.2-sol | gpt-6.1-terra | gpt-6-luna |
|---|---|---|---|---|
| Description | "most capable model for your hardest projects" | "go-to model for everyday work" | "fast, efficient model for visual reasoning" | "most efficient model for focused, high-volume tasks" |
| Snapshot IDs | none listed | none listed | `gpt-6.1-terra` (only) | `gpt-6-luna` (only) |
| Input | text, image | text, image | text, image | text, image |
| Output | text | text | text | text |
| Audio / video | not supported | not supported | not supported | not listed |
| Context window | 1,050,000 | 1,050,000 | 1,050,000 | 1,050,000 |
| Max input tokens | 922,000 | 922,000 | 922,000 | 922,000 |
| Max output tokens | 128,000 | 128,000 | 128,000 | 128,000 |
| Reasoning | yes; rejects `none`. Models list shows low, medium, high, xhigh, max | yes; rejects `none`. Models list shows low, medium, high, xhigh, max | yes; none, low, medium (default), high, xhigh, max | yes; none, low, medium (default), high, xhigh, max |
| Structured outputs | yes | yes | yes | yes |
| Responses API | yes (`v1/responses`); also Chat Completions and Batch | yes; also Chat Completions and Batch | yes; also Chat Completions and Batch | yes; also Chat Completions and Batch |
| Knowledge cutoff | May 18, 2026 | Jun 1, 2026 | Jun 1, 2026 | May 18, 2026 |
| Input / cached input / output per 1M (Standard, ≤272K input) | $8 / $0.40 / $40 | $2 / $0.10 / $10 | $1 / $0.05 / $5 | $0.10 / $0.01 / $0.50 |
| Long context (>272K input) | $16 / $0.80 / $60 | $4 / $0.20 / $15 | $2 / $0.10 / $7.50 | $0.20 / $0.02 / $0.75 |
| Cache writes per 1M | $10 (30 min); $20 (12 h) | $2.50 (30 min); $5 (12 h) | $1.25 (30 min); $2.50 (12 h) | $0.125 |
| Rate limits RPM / TPM (Build tier) | 5,000 / 1,000,000 | 5,000 / 1,000,000 | 5,000 / 1,000,000 | 5,000 / 2,000,000 |

Price modifiers listed on the model and pricing pages:
- **Batch:** 50% of Standard.
- **Flex:** 50% of Standard for Terra and Luna, but the docs say Flex is "being wound down".
- **Fast mode:** 2× Standard.
- **Background requests:** 30% off with the `2h` window and 40% off with the `8h` window, for these four models.
- **Regional processing:** +10% where available (Terra and Luna pages).
- **Long context:** applies to the whole request.

Older models still listed on the pricing page (input / cached / output per 1M):

| Model | Input | Cached | Output |
|---|---|---|---|
| gpt-6-astra | $10 | $1 | $50 |
| gpt-6-sol | $2 | $0.20 | $10 |
| gpt-6.1-sol | $2 | $0.10 | $10 |
| gpt-5.6-sol | $4 | $0.40 | $20 |
| gpt-5.6-terra | $2 | $0.20 | $12 |
| gpt-5.6-luna | $0.20 | $0.02 | $1.20 |
| gpt-5.5 | $5 | $0.50 | $30 |
| gpt-5.4 | $2.50 | $0.25 | $15 |
| gpt-5.4-mini | $0.75 | $0.075 | $4.50 |
| gpt-5.4-nano | $0.20 | $0.02 | $1.25 |
| gpt-5-mini | $0.25 | $0.025 | $2.00 |
| gpt-5-nano | $0.05 | $0.005 | $0.40 |
| gpt-4.1 | $2 | $0.50 | $8 |
| gpt-4.1-mini | $0.40 | $0.10 | $1.60 |
| gpt-4o | $2.50 | $1.25 | $10 |
| gpt-4o-mini | $0.15 | $0.075 | $0.60 |

**Inconsistencies found in the docs:**
- The overview index still calls GPT-5.6 "the latest model family", but the models page lists GPT-6.x as the flagships.
- The vision guide's sizing table names `gpt-6-astra` and `gpt-5.6-*`, not `gpt-6.2-astra`, `gpt-6.2-sol`,
  `gpt-6.1-terra` or `gpt-6-luna`.

## 3. Image input rules (guides/images-vision)

**Limits:**
- File types: PNG, JPEG (.jpeg or .jpg), WEBP, and non-animated GIF.
- Size: "Up to 512 MB total payload per request".
- Count: "Up to 1,500 images per request".
- Up to 30,000 patches per image after resizing. Images over that are **rejected, not resized**.

**Detail levels:**
- Values: `low`, `high`, `original`, `auto`. Support varies by model.
- Default: `auto`.
- `low` does not always use fewer tokens than `high`.
- `original` is meant for OCR, small objects and spatially sensitive work.

**Sizing by model family:**

| Family | Rules |
|---|---|
| gpt-6-astra | **low:** fits within 512×512.<br>**high:** up to 2,500 patches, 65,535 px maximum side.<br>**original/auto:** keeps the original dimensions, scaled only if a side exceeds 65,535 px. |
| gpt-5.6-sol / terra / luna | **low:** fits within 512×512.<br>**high:** within 2048×2048 and 2,500 patches.<br>**original/auto:** keeps the original dimensions, scaled only above 65,535 px. |
| gpt-5.5 | **low:** 512×512.<br>**high:** 2,500 patches, 2048 px maximum.<br>**original/auto:** 10,000 patches, 6000 px maximum. |
| gpt-5.4 / -mini / -nano | **low:** 2048 px maximum, 6,144-patch budget.<br>**high:** 2,500 patches, 2048 px.<br>**original:** 10,000 patches, 6000 px.<br>**auto:** same as high. |
| gpt-5.2, gpt-4.1-mini | 2048 px maximum, 6,144-patch budget. No `original`. |
| gpt-5.1, gpt-4.1, gpt-4o, gpt-4o-mini | Tile-based sizing. `low` costs a fixed token count. |

Resizing keeps the aspect ratio and never enlarges small images.

**Patch-based token formula:**
1. Apply the model's pixel limit.
2. Count patches: `ceil(w/32) × ceil(h/32)`.
3. If the count exceeds the patch budget, scale the image down to fit.
4. Round the dimensions down and recount the patches.
5. Billable tokens = ceil(patches × multiplier).

Multipliers:
- 1.2 for gpt-6-astra, gpt-5.6-*, gpt-5.5, gpt-5.4*, gpt-5.2 and gpt-5-mini.
- 1.5 for gpt-5-nano.
- 1.62 for gpt-4.1-mini.
- 2.46 for gpt-4.1-nano.
- 1.72 for o4-mini.

Worked examples given for gpt-6-astra at `high`:
- 1024×1024 is 1,024 patches, which is 1229 tokens.
- 2048×2048 is reduced to 1600×1600 (2,500 patches), which is 3000 tokens.
- 4096×512 is 2,048 patches, which is 2458 tokens.

**Tile-based formula:**

Base and tile tokens by model:
- gpt-5.1 and gpt-5: 70 / 140.
- gpt-4o and gpt-4.1: 85 / 170.
- gpt-4o-mini: 2833 / 5667.
- o1 and o3: 75 / 150.

How it works:
- `low` costs the base tokens only.
- `high` and `auto`:
  1. Fit the image within 2048×2048.
  2. Scale the shortest side to 768 if it is larger.
  3. Count the 512 px tiles × tile tokens, then add the base tokens.

**The current flagship model IDs (gpt-6.2-astra, gpt-6.2-sol, gpt-6.1-terra, gpt-6-luna) are not named in the sizing or
multiplier tables.** Their exact image-token rules are NOT FOUND in fetched docs.

**How to send images (Responses API):** add an `input_image` item to the user message content. Use one of:
- `image_url` with a URL;
- `image_url` with a base64 data URL;
- `file_id` from a Files API upload with `purpose: "vision"`.

Each item can set `detail`.

## 4. Structured outputs

**Support:**
- Available "starting with GPT-4o". All four flagship model pages list structured outputs as supported.
- In the Responses API, use `text.format` with `{type: "json_schema", name, schema, strict: true}`.
- `strict` defaults to **false** (API reference), so set it explicitly.

**Supported types:** string, number, boolean, integer, object, array, enum, anyOf.

**Supported keywords:**
- Strings: `pattern`, and `format` (date-time, time, date, duration, email, hostname, ipv4, ipv6, uuid).
- Numbers: `multipleOf`, `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`.
- Arrays: `minItems`, `maxItems`.
- Definitions: `$defs` and `$ref`, including recursion (`$ref: "#"`).

**Strict requirements:**
- The root must be an object, and it cannot be `anyOf`.
- **All fields must be listed in `required`.** Emulate an optional field with a null union, such as `["string","null"]`.
- **Every object must set `additionalProperties: false`.**
- Output keys follow the order in the schema.
- Each branch of an `anyOf` must follow the same subset.

**Limits:**
- 5,000 total object properties.
- 10 nesting levels.
- 120,000 characters in total across names, enum values and const values.
- 1,000 enum values in total.
- For a single string enum with more than 250 values, 15,000 characters of enum strings.

**Unsupported keywords:**
- `allOf`, `not`, `dependentRequired`, `dependentSchemas`, `if`, `then`, `else`.
- Fine-tuned models additionally lack `minLength`, `maxLength`, `pattern`, `format`, `minimum`, `maximum`, `multipleOf`,
  `patternProperties`, `minItems` and `maxItems`.
- Whether `minLength`/`maxLength` work on base models is NOT FOUND in fetched docs.
- Sending an unsupported schema with strict mode returns an error.

**Refusals:**
- A refusal appears as a content part with `type: "refusal"` instead of the schema output. Check the type before parsing.
- When streaming, refusals arrive as `response.refusal.delta` events.

**Incomplete output:**
- Check `status: "incomplete"`.
- `max_output_tokens` means the output was truncated.
- `content_filter` means the output may be partial.

**Latency:** the first request with a new schema is slower.

**JSON mode** (`json_object`) guarantees valid JSON only, not that it matches the schema.

## 5. Responses API (`POST /v1/responses`; the reference shows `post /responses`)

**Request fields:**
- `model`: for example `gpt-6.2-astra`.
- `input`: a string or an array of items.
- `instructions`: "A system (or developer) message inserted into the model's context". It is not carried over through
  `previous_response_id`.
- `max_output_tokens`: an integer, minimum 16, with no default stated. It is an upper bound "including visible output
  tokens and reasoning tokens".
- `reasoning.effort`: none, minimal, low, medium, high, xhigh, max. The default is "medium", and support varies by model.
- `store`: a boolean, default **true**. It controls "Whether to store the generated model response for later retrieval
  via API."
- `truncation`: default `disabled`.
- `background`: default false.
- `previous_response_id`: cannot be combined with `conversation`.

**Response fields:**
- `status`: completed, failed, in_progress, cancelled, queued or incomplete.
- `incomplete_details.reason`: max_output_tokens, max_messages, content_filter or steered.
- `usage`:
  - `input_tokens`;
  - `input_tokens_details.cached_tokens`;
  - `output_tokens`;
  - `output_tokens_details.reasoning_tokens`;
  - `total_tokens`.

**Reasoning tokens (guides/reasoning):**
- They are billed as output tokens and they occupy the context window. They are not visible through the API.
- If `max_output_tokens` is reached, the response is `incomplete` with reason `max_output_tokens`. This can happen
  before any visible output, so you "could incur costs for input and reasoning tokens without receiving a visible response".
- OpenAI recommends reserving at least 25,000 tokens for reasoning and output when starting out.
- With `store:false` or ZDR, reasoning items carry `encrypted_content` by default.

## 6. Data retention (guides/your-data)

**Training:** API data is not used for training unless you opt in (in effect since March 1, 2023).

**Abuse monitoring:**
- Logs are kept "for up to 30 days" for all API features.
- They can be kept longer if the law requires it or to prevent harm.

**Retention by endpoint:**
- `/v1/responses` and `/v1/chat/completions`: no training, 30-day abuse monitoring, and ZDR eligible with limitations.
- With `store` true or left at its default, Responses keeps application state "for at least 30 days".

**What `store:false` does:**
- No application state is stored.
- Under ZDR, `store` is always treated as false.
- Background-mode responses are deleted after about 10 minutes.

**What `store:false` does not do:**
- It does not remove abuse-monitoring logs.
- Prompt-cache tensors may still exist, for at most 24 hours.
- Data sent to third-party MCP servers follows their policies.

**Images:** image and file inputs are scanned for CSAM. Flagged items are retained even under ZDR.

**Files:** `/v1/files` are kept until deleted and are not ZDR eligible.

**Zero Data Retention (ZDR) and Modified Abuse Monitoring:**
- Both need prior approval from OpenAI. Contact sales to ask about eligibility.
- After approval, configure them under Settings → Organization → Data controls → Data Retention.

## 7. Rate limits (guides/rate-limits)

**Metrics and scope:**
- Limits are measured as RPM, RPD, TPM, TPD and IPM. Whichever metric is reached first applies.
- They are set per organization and per project, not per user, and vary by model.

**Tiers** (upgraded automatically by total credit purchases):

| Tier | Qualification | Monthly usage limit |
|---|---|---|
| Free | allowed geography only | $100/month |
| Build | $5 in credit purchases | $500/month |
| Launch | $100 in credit purchases | $5,000/month |
| Grow | $500 in credit purchases | $200,000/month |

**What counts:**
- Failed requests count toward the limits.
- The token estimate uses the larger of the max-tokens value and an estimate from the request's characters, so set the
  maximum close to the expected size.

**Handling errors:**
- Headers: `Retry-After` and the `x-ratelimit-*` family.
- For `429`, use exponential backoff with jitter.
- Do not retry quota or billing errors.

## 8. Billing

**Subscriptions are separate (help article 9039756):**
- "ChatGPT and the API platform have separate billing systems."
- "API usage is billed separately from your ChatGPT subscription."
- API credits belong to an API organization. Some subscriptions "may offer promotional credits" for a linked API
  organization; the details are in another article that was not fetched.

**Prepaid credits:** prepaid billing and auto-recharge are mentioned but not explained (another article). Credit
expiration is NOT FOUND in fetched docs.

**Spending caps (rate-limits guide):**
- Spend limits can be set per organization or per project.
- A spend alert only notifies; traffic continues.
- A **hard spend limit** exists: "Affected API requests return a `429` error" once the limit is reached.
- The monthly usage limit of each tier is separate from spend limits.

**GET /v1/models:** the reference ("Lists the currently available models…") says nothing about billing. Whether it is
billed is NOT FOUND in fetched docs.

## 9. Video and audio input

**(a) Video:**
- The flagship model pages mark video as an unsupported modality: Astra, Sol and Terra say so explicitly, and Luna does
  not list video.
- The vision, file-inputs, audio and overview pages do not mention video input. File inputs list PDF, text and code,
  documents, presentations and spreadsheets only, with a 50 MB limit per request.
- Older official cookbook pages (found by search) say video must be sampled into frames sent as images.
- **No native continuous-video (mp4) input was found** on any current model or endpoint that was checked. Not every
  specialized model page was checked.

**(b) Audio:**
- The flagship text models do not accept audio.
- Native audio input exists through:
  - the Realtime API and GPT-Live (speech-to-speech): `gpt-realtime-2.1`, `gpt-realtime-2.1-mini`, `gpt-live-1.1`;
  - Audio in Chat Completions: `gpt-audio-1.5`, which takes text and audio in and gives text and audio out, **only on
    `v1/chat/completions`**. Its Responses and Realtime endpoints are marked "Not supported". Audio input costs $32 per
    1M tokens;
  - transcription: `gpt-transcribe` at $0.0045 per minute; `gpt-4o-transcribe`, `gpt-4o-mini-transcribe` and Whisper are
    also listed.
- **No Responses API audio input was found.** The audio guide does not mention the Responses API.

## 10. Official non-API subscription routes

**Codex sign-in (learn.chatgpt.com/docs/auth, redirected from developers.openai.com/codex/auth):**
- Codex offers "Sign in with ChatGPT for subscription access" or "Sign in with an API key for usage-based access".
- API-key use is billed at standard API rates and does not use the plan's included credits.
- For CI/CD and other programmatic Codex CLI work, the page recommends an API key.
- Enterprise admins can allow Codex access tokens for "trusted scripts, schedulers, and private CI runners". For
  general OpenAI API calls, the page says to keep using Platform API keys.
- `~/.codex/auth.json` holds access tokens and must be treated like a password.

**Codex pricing (learn.chatgpt.com/docs/pricing):**
- Codex is included in ChatGPT Free, Go, Plus, Pro, Business, Edu and Enterprise.
- Estimated local messages per 5 hours on Plus and Standard Business:
  - GPT-6.2 Sol: 17–180;
  - GPT-6.1 Terra: 35–285;
  - GPT-6 Luna: 350–3,000.
- Weekly limits may also apply. Pro "currently [has] no five-hour limit". These are estimates, not fixed limits.
- The plan allowance is shared with other agentic features, such as ChatGPT for Excel.

**Conclusion:** the only official subscription route found is the Codex products (CLI, IDE, cloud, SDK) signed in with
ChatGPT. **No official way was found to use a ChatGPT subscription as a general API from a custom program.** The docs
point general API calls to Platform API keys.

## 11. Facts NOT found or uncertain

- Image-token sizing and multipliers for the exact current IDs `gpt-6.2-astra`, `gpt-6.2-sol`, `gpt-6.1-terra` and
  `gpt-6-luna`. The vision guide uses `gpt-6-astra` and `gpt-5.6-*` names instead.
- The default reasoning effort for gpt-6.2-astra and gpt-6.2-sol, and their full list of levels. The model pages say
  only that `none` is rejected; the models list shows low to max.
- Snapshot IDs for gpt-6.2-astra and gpt-6.2-sol.
- Whether `minLength`/`maxLength` are supported in strict schemas on non-fine-tuned models.
- Whether `GET /v1/models` is billed.
- Credit expiration and the details of prepaid billing (separate article, not fetched).
- Whether the overview's "GPT-5.6 latest" wording is stale. It conflicts with the models page.
- The exact retention period for stored Responses beyond "at least 30 days".
