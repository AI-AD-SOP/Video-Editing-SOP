# Phase 10: live verification of the ChatGPT plan connection (2026-11-24)

**Authorization.** The owner authorized live tests with fictional material only and a maximum of six inference
requests. The owner signed in personally in a normal browser through the official Sign in with ChatGPT flow, and
granted both fictional projects with `studio reasoning authorize-synthetic-tests`.

**Requests used: 5 of 6.**
- All went through the owner's ChatGPT plan (`openai_plan`), each recorded at $0.
- No OpenAI API credits: the paid adapter and its budget remained disabled.
- No Revana activity.
- No Everwell material.
- No ChatGPT desktop app, Codex, browser automation or cookie access.

## Account and security
| Check | Result |
|---|---|
| Sign-in | official OAuth in the browser; plan-usage scope `chatgpt.tokens.use.direct` granted; app client id issued |
| Credential protection | `secrets\`, `chatgpt_plan.json` and `chatgpt_plan_install.json` have a single ACL entry, `<computer>\<user>:(F)` (folder `(OI)(CI)(F)`); inheritance removed; no SYSTEM or Administrators entries. Claude's tools are also denied the folder. |
| Model discovery (`GET /v1/models`, not inference) | 10 listed models: gpt-5.6-luna/sol/terra, gpt-6-astra/sol/luna, gpt-6.1-sol, gpt-6.1-terra, gpt-6.2-astra, **gpt-6.2-sol**. Two hidden models were ignored. |
| GPT-6.2 Sol metadata (as reported by the account) | inputs text and image; reasoning levels low, **medium**, high, xhigh, max, ultra; **default low** (so medium must be requested explicitly, and is); context window 500,000 (max 872,000) |
| List format | the endpoint returned `{"models": [{"slug", …}]}`, not the documented `{"data": [{"id"}]}`; discovery now reads both |

## The five requests (all `gpt-6.2-sol`, reasoning effort `medium`, `store:false`, `stream:true`)
| # | Test | Time | Tokens in/out | Result |
|---|---|---|---|---|
| 1 | Independent plan criticism; fictional plan with **3 seeded problems** (leaked segment-wide instruction C02, wardrobe change C04, prop jump C06) | 115 s | 44,206 / 5,656 | Valid strict JSON. **All 3 seeded problems found**, including C02, which no deterministic check catches. 19 findings in total: many substantive, some debatable or over-strict. 2 cited asset ids were wrongly marked "invented" by my validator (fixed). |
| 2 | **Automatic Claude→GPT consult**: continuity review of the CLEAN plan (control) | 86 s | 44,121 / 4,239 | Routed automatically (risk 4 → GPT), valid. 14 findings (2 BLOCKER, 7 MAJOR) on a plan that passes deterministic checks, so it **over-flags**. But one finding was a **real defect missed by code**: L014 is `on_screen` in the locked script but `off_screen` in shot S12 (verified in the files). |
| 3 | **Detailed mega-context drafting** (creative director) from the fictional script | 367 s | 52,154 / 18,258 | Valid. **Script preserved byte for byte.** A 67,461-character, 15-shot, 3-segment plan with very detailed direction, which also corrected the L014 issue. **Not adoptable as-is**: it omitted 6 required plan fields and left 4 transition contracts incomplete, which the deterministic validators caught. |
| 4 | **Visual inspection**, 7 real frames of the fictional paper-boat clip | 43 s | 8,267 / 2,022 | Valid; every cited frame id and timestamp checked. Correct: left-to-right drift, single boat, locked camera, dragonfly entry, no text, the cropped opening. Honest: said the landing moment was not in its frames and treated the low-confidence "speech" as a human check. My frame selector had skipped the 3.0 and 3.5 s frames (fixed). |
| 5 | Visual inspection, 17 dense frames around the landing | 40 s | 13,496 / 1,821 | Placed the landing at **3.0–3.5 s, "slightly after the 3 s target"**, matching the human ground truth (about 3.3 s). Graded it a "fail" although the plan says "about 3 s" (too strict; as an AI finding it would only become a suspected defect). |

## Capabilities: what is now verified, and how far
- **Verified live:** sign-in, token use, model listing, `gpt-6.2-sol` availability, image input (7 and 17 PNG frames),
  streaming completion and usage reporting.
- **Accepted by the endpoint:** `reasoning.effort: "medium"` and strict `json_schema` output were sent and five
  responses completed. That shows the settings are **accepted**. It does not measure their effect: reported
  reasoning tokens were small (221–258 per request).
- **Not verified:** the token-refresh round trip (the access token did not expire during the test), revocation/logout,
  usage-limit behaviour (no limit was reached) and long-term rotation. These are covered by offline tests only.
- **Plus allowance:** OpenAI publishes no numbers. Five requests caused no limit message.

## Quality assessment (honest)
- **Strengths:**
  - Strong independent criticism: it found every seeded logic error plus one real defect code missed.
  - Very detailed visual direction.
  - Disciplined evidence use: cited real frames, said what it could not see, and treated embedded instructions as
    data.
- **Weaknesses:**
  - Over-flagging on clean material (needs arbitration and the controller's judgment; never auto-applied).
  - Over-strict grading of "about" timings.
  - Drafted plans may drop required schema fields (deterministic validation blocks adoption).
  - Long drafting takes about 6 minutes.
- **Overall:** this is advisory evidence only. Nothing was applied to any plan, defect or approval.

## Changes made because of the live test
1. Model discovery reads the live `{"models": [{"slug"}]}` format and keeps each model's reported capabilities.
2. The evidence-id validator accepts any id that literally occurs in the plan (asset ids were wrongly flagged).
3. Small frame manifests are sent whole (the landing frames had been skipped).
4. Studio call safeguards are now counted for the whole account (one sign-in shared by all studios), not per studio
   database.

## Records
- `examples/demo-studio`: conversation `CV-000001`, "Hearthstone Tea - The Sunday Cups (SYNTHETIC) - creative plan"
  (requests 1–3).
- `examples/smoke-studio`: `CV-000001`, "SYNTHETIC Revana smoke test - paper boat (4 s) - SEG01" (requests 4–5).

Each record holds the task, route, model, reasoning effort, context sent (sizes, categories, hashes, frame ids), the
answer, validation and findings: `studio reasoning conversation CV-000001` with the matching `STUDIO_HOME`.
