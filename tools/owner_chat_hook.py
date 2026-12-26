"""Claude Code UserPromptSubmit hook: record the owner's submitted chat message (OD-012).

Configured in .claude/settings.json. The harness runs this on every message the OWNER submits in this project and passes
JSON on stdin ({"prompt": ..., "session_id": ..., ...}). Approvals, replies to a presented item and similar
(owner_chat.worth_keeping) are appended to state/owner_chat_log.jsonl (HMAC-chained), without API keys; all other
messages are not saved. It prints NOTHING (stdout would be added to the conversation) and never blocks the message: any error is
written to state/owner_chat_hook_errors.log and the hook exits 0.
"""

import json
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(os.environ.get("STUDIO_CHAT_TEST_ROOT") or Path(__file__).resolve().parents[1])   # override: tests only


def main():
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        from studio.owner_chat import append_entry, owner_text, redact_keys, worth_keeping
        data = json.loads(sys.stdin.read() or "{}")
        text = data.get("prompt")
        text = owner_text(text) if isinstance(text, str) else ""
        if worth_keeping(ROOT, text):
            append_entry(ROOT, redact_keys(text), session_id=data.get("session_id"), source="hook")
    except Exception:  # noqa: BLE001 - never block the owner's message
        try:
            (ROOT / "state").mkdir(exist_ok=True)
            with open(ROOT / "state" / "owner_chat_hook_errors.log", "a", encoding="utf-8") as f:
                f.write(traceback.format_exc()[-2000:] + "\n")
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
