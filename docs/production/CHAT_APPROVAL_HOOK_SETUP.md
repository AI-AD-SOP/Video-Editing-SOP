# One-time setup: let your chat replies count as approvals

**Why this is your step:** chat approvals need Claude Code itself to record each message you send. That record must
not depend on anything Claude writes. It is done by a small hook that you register in this project's Claude Code
settings. Claude is (correctly) not allowed to change its own hooks or permissions, so you add it once.

## What to add
Open `.claude/settings.json` in this project folder and replace its contents with:

```json
{
  "permissions": {
    "deny": [
      "Read(./.env)",
      "Edit(./.env)",
      "Write(./.env)",
      "Read(./secrets/**)",
      "Edit(./secrets/**)",
      "Write(./secrets/**)",
      "Edit(./state/owner_chat_log.jsonl)",
      "Write(./state/owner_chat_log.jsonl)"
    ]
  },
  "hooks": {
    "UserPromptSubmit": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "\"$CLAUDE_PROJECT_DIR/.venv/Scripts/python.exe\" \"$CLAUDE_PROJECT_DIR/tools/owner_chat_hook.py\"",
            "timeout": 15
          }
        ]
      }
    ]
  }
}
```

The first six deny rules are the ones already there. The two new deny rules stop Claude's file tools from editing the
message log.

Then close Claude Code and open a **fresh** conversation in this folder. Claude Code may ask you to review or trust
the new hook; accept it.

## What it does
- Each time **you** send a message in this project, Claude Code runs `tools/owner_chat_hook.py`.
- It saves your exact text, with a timestamp, to `state/owner_chat_log.jsonl` **only** when the message is an approval,
  a reply while something is waiting for your review (up to 3 days), names a file, or starts with "for the record".
  API keys are removed. Everything else you type is not saved.
- `studio chat clean` (you run it) permanently deletes older saved messages that prove no decision.
- Each entry is sealed with a key in `secrets/` (HMAC chain), so edits and removals are detectable.
- It prints nothing and never blocks your message.
- Claude's own text, tool results, files and web pages never go through it.

## How approval then works
1. Claude shows you the character sheet or a segment (file path, version, cost, what your approval covers).
2. You reply in chat:
   - **"approve"** / **"approved"** / **"looks good, continue"** to approve;
   - or describe what to change.
3. Claude runs `studio review approve <project>`. The studio verifies that your recorded message came **after** the
   presentation, is an unambiguous approval, names no other segment, and has not been used before. Only then is the
   owner confirmation issued (channel `owner-chat`).

   Anything else (a question, "approve but…", "not yet") is not an approval. Feedback is saved word for word.

## Check that it works
After adding the hook and starting a fresh chat, send any message, then ask Claude to run `studio chat status`. It
should show `hook_configured: true` and at least one entry.

## Honest limits
- The record proves the message came through Claude Code's prompt submission, not from model output.
- It is tamper-evident, not tamper-proof: a program running as your Windows user that deliberately read the key could
  forge entries. That is the same trust boundary as the terminal confirmation.

## Until it is set up
Nothing breaks. Approvals still work through:

- the terminal: `.\studio.cmd approve <project> <N>` and `.\studio.cmd asset approve …`;
- the dashboard.

`studio chat status` reports `hook_configured: false`.

## Turning it off
Remove the `hooks` block from `.claude/settings.json`. The log stays as history.
