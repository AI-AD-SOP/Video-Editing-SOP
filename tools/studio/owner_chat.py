"""Owner chat record: the trusted origin of chat-based owner decisions (OD-012).

How a message gets here: Claude Code runs the project's UserPromptSubmit hook (`tools/owner_chat_hook.py`, configured
in `.claude/settings.json`) every time the OWNER submits a message in this project. Only messages that can decide
something are kept (`worth_keeping`); everything else is never written down. The harness passes the literal
submitted text on stdin; assistant text, tool results, files and web pages never trigger it. The hook appends the
message to `state/owner_chat_log.jsonl` as an HMAC-chained entry, keyed by `secrets/owner_chat.key` (created by the hook;
Claude is denied reading `secrets/` and editing the log).

What it is used for: `human.confirm_from_chat` issues a confirmation only for a VERIFIED entry recorded AFTER the
item was presented, whose text passes the strict approval classifier (or, for change requests, is not an approval).
Each entry decides at most one thing (`owner_chat_consumed`).

ENFORCEMENT BOUNDARY (honest): this is tamper-EVIDENT against edits and accidents, and its origin is the harness, not
model output. It is not cryptographic proof against a program running as the same Windows user that deliberately
reads the key; the same boundary as the terminal confirmation (see docs/production/CHAT_FIRST_WORKFLOW.md).
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .errors import StudioError

LOG = Path("state") / "owner_chat_log.jsonl"
KEY = Path("secrets") / "owner_chat.key"
MAX_APPROVAL_CHARS = 80
CLEAN_SUBJECT = "chat-log:clean"
REPLY_WINDOW = timedelta(days=3)     # shortcut: later feedback is not kept, present the item again if that happens
FOR_THE_RECORD = re.compile(r"\s*for the record\b", re.I)
SUPPLIED_FILE = re.compile(r"\.(png|jpe?g|webp|gif|mp4|mov|wav|mp3|m4a|pdf|docx?|txt)\b", re.I)
KEYLIKE = re.compile(r"\b[0-9a-fA-F]{32,}\b|\bsk-[\w-]{16,}|(?<=API_KEY=)\S+")
# Harness-injected prompts also fire the hook. The raw text stays in the chain (rewriting would break it); readers get
# the owner's own words: leading <system-reminder> blocks the app prepends are dropped, and prompts that are wholly a
# harness notice (background-task notices, subagent/session messages) are never owner messages.
LEADING_REMINDERS = re.compile(r"^(?:\s*<system-reminder>.*?</system-reminder>)+\s*", re.S)
SYSTEM_NOTICE = re.compile(r"^\s*<(task-notification|agent-message|system-reminder|cross-session-message|"
                           r"side-sessions-event|ci-monitor-event)[\s>]")

APPROVE = re.compile(
    r"^(yes[, ]+)?(i )?(approve|approved|i approve( it| this)?|approve (it|this|segment \d+|the (character )?sheet)"
    r"|looks good[, ]*(continue|approved?|go ahead|proceed)?|lgtm|approved[, ]*(continue|go ahead|proceed)"
    r"|approve[d]?[, ]*(and )?(continue|proceed|go ahead)|good[, ]*continue|perfect[, ]*(approve[d]?|continue))$")
NEGATION = re.compile(r"\b(not|don'?t|do not|no|never|but|except|however|change|fix|wrong|redo|reject|wait|instead|"
                      r"although|though|issue|problem|bad|almost)\b")


def _norm(text):
    t = (text or "").strip().lower()
    t = re.sub(r"[\U0001F300-\U0001FAFF☀-➿]", " ", t)          # emoji
    t = re.sub(r"[.!]+$", "", t).strip()
    return re.sub(r"\s+", " ", t)


def classify(text):
    """'approve' only for a short, unambiguous approval with no negation or condition; 'empty' for nothing;
    otherwise 'other' (feedback, a question, or anything ambiguous). Silence is never approval."""
    raw = (text or "").strip()
    if not raw:
        return "empty"
    if len(raw) > MAX_APPROVAL_CHARS:
        return "other"
    t = _norm(raw)
    if NEGATION.search(t):
        return "other"
    return "approve" if APPROVE.match(t) else "other"


def _key(root, create=False):
    p = Path(root) / KEY
    if not p.is_file():
        if not create:
            return None
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(secrets.token_bytes(32))
        try:
            from .multimodel.chatgpt_plan import harden
            harden(p)
        except Exception:  # noqa: BLE001 - best effort; the secrets/ folder is already owner-only
            pass
    return p.read_bytes()


def _mac(key, body):
    return hmac.new(key, json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8"), hashlib.sha256).hexdigest()


def _entries_raw(root):
    p = Path(root) / LOG
    if not p.is_file():
        return []
    out = []
    for ln in p.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            try:
                out.append(json.loads(ln))
            except ValueError:
                out.append({"_corrupt": ln[:80]})
    return out


def append_entry(root, text, *, session_id=None, source="hook"):
    """Called by the UserPromptSubmit hook (and by isolated tests). Appends one HMAC-chained owner message."""
    key = _key(root, create=True)
    prev = _entries_raw(root)
    prev_mac = prev[-1].get("mac") if prev else ""
    body = {"id": uuid.uuid4().hex, "ts": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            "session": session_id, "source": source, "text": text,
            "text_sha256": hashlib.sha256((text or "").encode("utf-8")).hexdigest(), "prev": prev_mac}
    body["mac"] = _mac(key, body)
    p = Path(root) / LOG
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(body, ensure_ascii=False) + "\n")
    return body


def redact_keys(text):
    return KEYLIKE.sub("[key removed]", text)


def _awaiting_reply(root):
    """True when an item was presented recently and the owner has not decided it yet."""
    p = Path(root) / "state" / "studio.db"
    if not p.is_file():
        return False
    try:
        conn = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            row = conn.execute("SELECT MAX(created_at) FROM owner_presentations p WHERE NOT EXISTS (SELECT 1 FROM "
                               "owner_presentation_outcomes o WHERE o.presentation_uid=p.uid)").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return True                                     # cannot tell: losing an owner's feedback is worse
    return bool(row[0]) and datetime.now(timezone.utc) - _parse(row[0]) < REPLY_WINDOW


def worth_keeping(root, text):
    """Privacy: keep only approvals, replies while an item awaits the owner, messages naming a supplied file, and
    messages the owner starts with 'for the record'. `text` is the owner's own words (owner_text)."""
    if is_system_notice({"text": text}):
        return False
    return (classify(text) == "approve" or bool(FOR_THE_RECORD.match(text) or SUPPLIED_FILE.search(text))
            or _awaiting_reply(root))


def needed_ids(studio):
    """Entries that prove a past decision: used for an approval, feedback or supplied file, or cited by an owner
    decision."""
    ids = {r["entry_id"].split(":")[0] for r in studio.conn.execute("SELECT entry_id FROM owner_chat_consumed")}
    ids |= {r["chat_entry_id"] for r in studio.conn.execute(
        "SELECT chat_entry_id FROM owner_presentation_outcomes WHERE chat_entry_id IS NOT NULL")}
    f = Path(studio.root) / "config" / "owner_decisions.json"
    if f.is_file():
        ids |= set(re.findall(r'_entry_id"\s*:\s*"([0-9a-f]{32})"', f.read_text(encoding="utf-8")))
    return ids


def clean_plan(studio):
    """(entries to keep, number to delete). Refuses a log that does not verify: re-sealing would hide tampering."""
    ok, problems, good = verify_log(studio.root)
    if not ok:
        raise StudioError("LOG_NOT_VERIFIED", "; ".join(problems[:3]))
    ids = needed_ids(studio)
    keep = [e for e in good if e["id"] in ids]
    return keep, len(good) - len(keep)


def clean(studio, confirmation):
    """OWNER ONLY. Permanently delete every entry that proves no decision, then re-seal the chain. Ids and times stay."""
    from .human import require
    require(confirmation, CLEAN_SUBJECT)
    keep, removed = clean_plan(studio)
    key, prev, lines = _key(studio.root), "", []
    for e in keep:
        text = redact_keys(owner_text(e["text"]))
        body = {**{k: v for k, v in e.items() if k != "mac"}, "text": text,
                "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "prev": prev}
        prev = _mac(key, body)
        lines.append(json.dumps({**body, "mac": prev}, ensure_ascii=False) + "\n")
    p = Path(studio.root) / LOG
    tmp = p.with_suffix(".tmp")
    tmp.write_text("".join(lines), encoding="utf-8")
    os.replace(tmp, p)
    return {"kept": len(keep), "deleted": removed, "verified": verify_log(studio.root)[0]}


def verify_log(root):
    """(ok, problems, entries). Every entry's MAC and the chain must verify."""
    key = _key(root)
    ents = _entries_raw(root)
    if key is None:
        return (not ents), (["log exists but the key is missing"] if ents else []), []
    problems, prev, good = [], "", []
    for i, e in enumerate(ents):
        if "_corrupt" in e:
            problems.append(f"line {i + 1}: unreadable")
            continue
        body = {k: v for k, v in e.items() if k != "mac"}
        if not hmac.compare_digest(_mac(key, body), e.get("mac", "")):
            problems.append(f"line {i + 1}: MAC does not verify (edited or forged)")
            continue
        if e.get("prev") != prev:
            problems.append(f"line {i + 1}: chain broken (an entry was removed or inserted)")
        if hashlib.sha256((e.get("text") or "").encode("utf-8")).hexdigest() != e.get("text_sha256"):
            problems.append(f"line {i + 1}: text hash mismatch")
            continue
        prev = e["mac"]
        good.append(e)
    return not problems, problems, good


def owner_text(text):
    """The text the owner typed: the raw prompt minus the app's leading <system-reminder> blocks."""
    return LEADING_REMINDERS.sub("", text or "", count=1)


def is_system_notice(entry):
    t = owner_text(entry.get("text"))
    return not t.strip() or bool(SYSTEM_NOTICE.match(t))


def _owner_view(e):
    """Verified entry as an owner message: `text` = the owner's own words, `raw_text` = what the chain signs."""
    return {**e, "text": owner_text(e["text"]), "raw_text": e["text"]}


def get_entry(root, entry_id):
    ok, problems, good = verify_log(root)
    e = next((x for x in good if x["id"] == entry_id and not is_system_notice(x)), None)
    return (_owner_view(e) if e else None), problems


def entries_after(root, ts_iso):
    """Verified owner messages recorded strictly after `ts_iso` (oldest first); harness notices excluded. Inside a
    Claude Code session only that session's messages count: the owner replies to the chat that presented the item,
    and another chat's prompts (a side session's opening brief, say) are not replies to it."""
    _, _, good = verify_log(root)
    t0 = _parse(ts_iso)
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    return [_owner_view(e) for e in good if _parse(e["ts"]) > t0 and not is_system_notice(e)
            and not (sid and e.get("session") and e["session"] != sid)]


def _parse(ts):
    d = datetime.fromisoformat(ts)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def hook_configured(root):
    """True when the project's Claude Code settings register tools/owner_chat_hook.py for UserPromptSubmit.
    Registering it is the OWNER's step (docs/production/CHAT_APPROVAL_HOOK_SETUP.md)."""
    for name in ("settings.json", "settings.local.json"):
        f = Path(root) / ".claude" / name
        try:
            cfg = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for grp in (cfg.get("hooks") or {}).get("UserPromptSubmit", []):
            for h in grp.get("hooks", []):
                if "owner_chat_hook.py" in str(h.get("command", "")):
                    return True
    return False


def status(root):
    ok, problems, good = verify_log(root)
    configured = hook_configured(root)
    return {"log": str(LOG), "entries": len(good), "verified": ok, "problems": problems[:10],
            "key_present": _key(root) is not None, "last_message_at": good[-1]["ts"] if good else None,
            "hook_configured": configured,
            "hook": "UserPromptSubmit -> tools/owner_chat_hook.py" + ("" if configured else
                    " — NOT REGISTERED: chat approvals cannot work until the owner adds it "
                    "(docs/production/CHAT_APPROVAL_HOOK_SETUP.md); the terminal/dashboard confirmations still work")}


__all__ = ["classify", "append_entry", "verify_log", "get_entry", "entries_after", "status", "worth_keeping", "clean"]
