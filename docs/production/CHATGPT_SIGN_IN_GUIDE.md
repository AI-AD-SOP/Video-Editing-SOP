# Connecting your ChatGPT Plus account

This uses OpenAI's official **Sign in with ChatGPT**. You sign in on OpenAI's own page in your normal web browser.
- You don't need the ChatGPT desktop app, Codex, an API key or an extra subscription.
- GPT work then uses your Plus plan's allowance. It never charges an API account, and the studio never switches to
  paid billing on its own.

## 1. Sign in (about one minute)
1. Open a terminal in the project folder (the same one you use for `studio approve`).
2. Type:

   ```powershell
   .\studio.cmd reasoning chatgpt-login
   ```
3. Your normal web browser opens `auth.openai.com`. Check the address bar: it must be **auth.openai.com**.
   - Sign in to your ChatGPT account the way you usually do, then approve **"AI Ad Studio (local)"**.
   - Never type your password anywhere else.
4. The browser shows "Sign-in received. You can close this tab." The terminal says "Signed in".

What happens behind the scenes:
- The browser hands a one-time code to the studio on your own computer (`127.0.0.1`).
- The studio exchanges it for tokens and saves them in `secrets/chatgpt_plan.json`. That file is never shared,
  never committed to Git, and Claude is blocked from reading it.

## 2. Check which models your account offers

```powershell
.\studio.cmd reasoning chatgpt-models
```

- **If `gpt-6.2-sol` is listed:** it is used, with medium reasoning.
- **If it is not listed:** nothing is substituted, and the studio tells you.

## 3. Everyday use
Nothing for you to do. Claude decides when GPT adds value (risky shots, independent reviews, visual checks) and
consults it automatically. Each exchange is saved locally:

```powershell
.\studio.cmd reasoning conversations
```

## If something happens
| You see | Meaning | What to do |
|---|---|---|
| "usage limit reached … GPT paused" | Your plan's shared limit (ChatGPT + this studio) was hit | Nothing urgent: Claude continues alone. Later run `.\studio.cmd reasoning chatgpt-resume` |
| "sign-in expired or was revoked" | Not used for 30+ days, or you disconnected it | Run the sign-in again |
| "not available to this ChatGPT account" | Your plan doesn't offer the preferred model | Tell Claude which model to prefer; nothing is switched automatically |

## Disconnect at any time

```powershell
.\studio.cmd reasoning chatgpt-logout
```

This revokes the sign-in at OpenAI and deletes the local tokens. You can also disconnect the app in ChatGPT
Settings.

## Before real Everwell material is ever sent
Only fictional test material is allowed until you:
1. confirm that OpenAI's terms allow using your personal Plus plan for this commercial work, and that the brand
   permits sharing its material;
2. record each kind of material you allow, for example:

   ```powershell
   .\studio.cmd reasoning authorize-data <project> openai_plan commercial_use_confirmed --purpose "..." --retention "..."
   ```

   then `script`, `plan`, `footage_frames` and so on, one at a time.
