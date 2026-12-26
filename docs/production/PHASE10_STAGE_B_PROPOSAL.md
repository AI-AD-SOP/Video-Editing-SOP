# Phase 10 Stage B: proposed live verification (NOT authorized; nothing has been done)

Every step below needs the owner's explicit approval first. Real Everwell assets are never used in Stage B.

## Prerequisites (all done by the owner)
1. **Create an OpenAI API account** at platform.openai.com: a project with prepaid credit. A ChatGPT Plus/Pro
   subscription does not include API usage; API billing is separate.
2. **Set a hard project budget/spend limit** in the OpenAI dashboard, for example $5. The docs say requests beyond it
   return HTTP 429. Do not enable automatic top-ups.
3. **Create a project-scoped API key.** Store it yourself with `studio reasoning set-key` (hidden input). Never paste
   it in chat.
4. **Authorize the steps below in your own words**, including:
   - a standing reasoning limit decision (`reasoning_standing_limits`) or `studio reasoning budget-authorize`;
   - a data grant: `studio reasoning authorize-data synthetic-hearthstone-sunday openai synthetic_test` (and `plan`,
     `script` for the synthetic project only).

## Step B1: connection check (one minimal request)
| Item | Value |
|---|---|
| Endpoint | POST https://api.openai.com/v1/responses (no model listing call) |
| Model | `gpt-6.1-terra` (economical; documented text+image, structured outputs) |
| Content | a fixed synthetic sentence + a 3-field strict JSON schema; no project data |
| Settings | `store:false`, `max_output_tokens: 300`, reasoning effort `low`, no tools |
| Estimated cost | ~300 input + ≤300 output tokens: about $0.0003 + $0.0015, so **under $0.01** |
| Worst case | the same request billed fully at output cap: **under $0.01** (cap enforced locally + account limit) |
| Expected result | HTTP 200, `status: completed`, valid JSON matching the schema, `usage` reported; records `live_connectivity` |
| Retention | abuse-monitoring logs up to 30 days (documented); not used for training by default |

## Step B2: synthetic plan review (bounded)
- **Task:** `plan_reviewer` on the fictional Hearthstone demo plan with the **C02 seeded leak** (benchmark).
- **Model:** `gpt-6.2-sol`, `max_output_tokens` 8,000, effort `medium`.
- **Input:** about 60K characters, roughly 20K tokens or less.
- **Estimated maximum:** 20K × $2/1M + 8K × $10/1M ≈ **$0.12**.
- **Expected:** valid findings. Whether it finds the leak is unknown; that is what this step measures.

## Step B3: synthetic image review with a planted issue (bounded)
- **Task:** `visual_qc_reviewer` on test-pattern frames from the benchmark, with one planted visible defect
  (e.g. a black box over part of a frame).
- **Prerequisite:** the image-token rule must first be verified for the chosen model from actual `usage` (it is not
  documented for the current IDs, so the budget currently blocks image tasks). The proposal is to run B1 with one
  small image to measure it.
- **Estimated maximum after verification:** under $0.25 for 6 frames at 480×854 with an 8K output cap.

## What Stage B will NOT do
- Send real Everwell scripts, characters, products or footage.
- Make Revana requests.
- Enable automatic use.
- Change routing defaults.
- Treat one successful call as proof of quality.

Results are recorded in `config/providers/openai.json` (`live_connectivity`, `live_task_verified`) only from what
the calls actually return.
