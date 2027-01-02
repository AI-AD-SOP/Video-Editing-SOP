"""Human confirmations: the only way to approve footage or loosen spending limits.

A confirmation is produced by `confirm_in_terminal`, which:
  1. refuses to run unless stdin is an interactive terminal (TTY), and
  2. shows a random one-time code that the owner must type back.

Claude Code's command tool runs with no interactive terminal, so it cannot complete this step
through normal commands. Each confirmation names one exact subject (e.g. one segment version's
content hash) and can be used only once (its nonce is stored with a UNIQUE constraint).

ENFORCEMENT BOUNDARY (honest): this is a strong guard against accidents and automation, not
a cryptographic lock. Any program with full access to this folder can, in principle, call this
code with fake input or edit the database. See docs/ARCHITECTURE.md -> "Limitations".
"""

import getpass
import json
import os
import re
import secrets
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .errors import HumanConfirmationError

_ISSUER = object()  # only this module can construct a HumanConfirmation


@dataclass(frozen=True)
class HumanConfirmation:
    subject: str
    channel: str
    operator: str
    nonce: str
    confirmed_at: str
    _issuer: object = None

    def __post_init__(self):
        if self._issuer is not _ISSUER:
            raise HumanConfirmationError(
                "NOT_ISSUED", "HumanConfirmation can only be created by studio.human.confirm_in_terminal"
            )


def _operator() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return "unknown"


def _windows_console(fd: int) -> bool:
    """True only for a real Windows console. (On Windows the NUL device claims isatty() == True.)"""
    import ctypes
    import msvcrt

    try:
        handle = msvcrt.get_osfhandle(fd)
    except OSError:
        return False
    mode = ctypes.c_uint32()
    return bool(ctypes.windll.kernel32.GetConsoleMode(ctypes.c_void_p(handle), ctypes.byref(mode)))


def is_interactive(stdin) -> bool:
    if stdin is None:
        return False
    try:
        fd = stdin.fileno()
    except (AttributeError, OSError, ValueError):
        fd = None
    try:
        if fd is not None:
            if not os.isatty(fd):
                return False
            return _windows_console(fd) if sys.platform == "win32" else True
        return bool(stdin.isatty())  # test doubles without a real file descriptor
    except Exception:
        return False


def confirm_in_terminal(subject: str, description: str, *, stdin=None, input_fn=input, output_fn=print):
    """Ask the owner, in their own terminal, to confirm `subject`. Returns a HumanConfirmation."""
    stdin = stdin if stdin is not None else sys.stdin
    if not is_interactive(stdin):
        raise HumanConfirmationError(
            "NOT_INTERACTIVE",
            "This action needs the owner. Run this command yourself in an interactive terminal window.",
        )
    code = secrets.token_hex(3).upper()
    output_fn("")
    output_fn(description)
    output_fn("")
    output_fn(f"To confirm, type this code exactly: {code}   (anything else cancels)")
    try:
        typed = (input_fn("> ") or "").strip().upper()
    except (EOFError, KeyboardInterrupt):
        raise HumanConfirmationError("CANCELLED", "No confirmation was typed. Nothing was changed.")
    if typed != code:
        raise HumanConfirmationError("CODE_MISMATCH", "Confirmation code did not match. Nothing was changed.")
    return HumanConfirmation(
        subject=subject,
        channel="owner-terminal",
        operator=_operator(),
        nonce=secrets.token_hex(16),
        confirmed_at=datetime.now(timezone.utc).isoformat(),
        _issuer=_ISSUER,
    )


# ---------------------------------------------------------------- Phase 11: owner confirmation in the local browser
# Browser owner sessions exist ONLY inside the running dashboard process: they are registered by the dashboard's
# trusted launch (the owner started `studio dashboard` in their own interactive terminal and the one-time launch link
# opened in their browser). Another process cannot see or create them. A browser confirmation is a HumanConfirmation
# like the terminal one, with channel "owner-browser", for EXACTLY the subject the page displayed (stale pages fail).
# Threat model: any program running as the same Windows user could drive the browser or read local files; this is
# local protection, not cryptographic proof of identity (docs/production/DASHBOARD_SECURITY.md).
_BROWSER_SESSIONS = {}


def register_browser_session(session_id: str, *, operator: str, expires_at: float, synthetic: bool):
    _BROWSER_SESSIONS[session_id] = {"operator": operator, "expires_at": expires_at, "synthetic": synthetic}


def revoke_browser_session(session_id: str):
    _BROWSER_SESSIONS.pop(session_id, None)


def browser_session(session_id: str):
    import time
    s = _BROWSER_SESSIONS.get(session_id)
    if not s or s["expires_at"] < time.time():
        _BROWSER_SESSIONS.pop(session_id, None)
        return None
    return s


def confirm_in_browser(session_id: str, subject: str, *, displayed_subject: str) -> "HumanConfirmation":
    """The owner clicked a confirmation for `displayed_subject` in an authenticated dashboard session."""
    s = browser_session(session_id)
    if s is None:
        raise HumanConfirmationError("NO_OWNER_SESSION", "The dashboard owner session is missing or expired.")
    if displayed_subject != subject:
        raise HumanConfirmationError("STALE_PAGE", "What you reviewed changed after the page loaded; reload and "
                                     "review again. Nothing was recorded.")
    return HumanConfirmation(subject=subject, channel="synthetic-browser" if s["synthetic"] else "owner-browser",
                             operator=s["operator"], nonce=secrets.token_hex(16),
                             confirmed_at=datetime.now(timezone.utc).isoformat(), _issuer=_ISSUER)


def confirm_from_chat(root, entry_id: str, subject: str, *, kind: str, presented_at: str, segment_index=None,
                      must_mention=None) -> "HumanConfirmation":
    """OD-012: the owner's own chat message, recorded by the Claude Code UserPromptSubmit hook (harness-originated,
    HMAC-chained), confirms `subject`. Checked here, not by the caller:
      * the entry verifies and was recorded AFTER the item was presented (`presented_at`);
      * kind 'approve': the text passes the strict approval classifier and names no other segment;
      * kind 'changes': the text is non-empty and is NOT an approval;
      * kind 'supply': the text mentions the supplied file (`must_mention`).
    Assistant text, tool output, files and pages never reach the log, so they can never confirm anything."""
    import re as _re
    from pathlib import Path as _P
    from . import owner_chat
    e, problems = owner_chat.get_entry(root, entry_id)
    if e is None:
        raise HumanConfirmationError("NO_CHAT_ENTRY", "no verified owner chat message with that id"
                                     + (f" ({'; '.join(problems[:2])})" if problems else ""))
    if kind != "supply" and owner_chat._parse(e["ts"]) <= owner_chat._parse(presented_at):
        raise HumanConfirmationError("BEFORE_PRESENTATION", "that message was written before the item was presented")
    c = owner_chat.classify(e["text"])
    if kind == "approve":
        if c != "approve":
            raise HumanConfirmationError("NOT_AN_APPROVAL", "the owner's message is not an unambiguous approval")
        named = {int(x) for x in _re.findall(r"segment\s*(\d+)", e["text"].lower())}
        if named and segment_index not in named:
            raise HumanConfirmationError("WRONG_ITEM", f"the message approves segment(s) {sorted(named)}, not the "
                                         "item that was presented")
    elif kind == "changes":
        if c != "other":
            raise HumanConfirmationError("NOT_FEEDBACK", "the message is empty or is an approval")
    elif kind == "supply":
        names = [str(m).lower() for m in (must_mention or []) if m]
        if not names or not any(n in e["text"].lower() or _P(n).name in e["text"].lower() for n in names):
            raise HumanConfirmationError("NOT_SUPPLIED_HERE", "the message does not mention the supplied file")
    else:
        raise HumanConfirmationError("BAD_KIND", kind)
    return HumanConfirmation(subject=subject, channel="owner-chat", operator=f"owner (chat {entry_id[:12]})",
                             nonce=f"chat:{entry_id}:{kind}:{secrets.token_hex(4)}", confirmed_at=e["ts"],
                             _issuer=_ISSUER)


ALL_CLIPS_FIRST = re.compile(r"\bmake all (?:of )?the clips first\b", re.I)


def _delegation(root, project):
    from . import owner_chat
    try:
        ds = json.loads((Path(root) / "config" / "owner_decisions.json").read_text(encoding="utf-8"))["decisions"]
    except (OSError, ValueError, KeyError):
        ds = []
    return next((x for x in ds if x.get("topic") == "segment_approval_delegation" and x.get("status") == "active"
                 and x.get("project") == project), None), owner_chat


def all_clips_first(root, project) -> bool:
    """OD-088: the owner's own verified message for exactly this project says to make all the clips first. Then first
    takes may be filmed before any clip is approved, and repairs of different clips may overlap. It approves nothing."""
    d, owner_chat = _delegation(root, project)
    e = owner_chat.get_entry(root, d.get("chat_entry_id") or "")[0] if d else None
    return bool(e and ALL_CLIPS_FIRST.search(e["text"]))


def confirm_from_delegation(root, subject: str, *, project: str, revalidation=False) -> "HumanConfirmation":
    """OD-066: the owner told Claude, in their own chat message, to approve the remaining segments of ONE project
    itself after analysing them. Valid only while config/owner_decisions.json holds an active decision with topic
    'segment_approval_delegation' for exactly this project whose `chat_entry_id` is a verified owner message in the
    hook log (HMAC chain; harness notices excluded). The channel records that Claude, not the owner, looked at it."""
    d, owner_chat = _delegation(root, project)
    if d is None:
        raise HumanConfirmationError("NO_DELEGATION", f"no active owner delegation of segment approval for {project}")
    # Re-approving unchanged later segments after an earlier one changed needs its own owner message in the decision.
    key = "revalidation_chat_entry_id" if revalidation else "chat_entry_id"
    e, _ = owner_chat.get_entry(root, d.get(key) or "")
    if e is None:
        raise HumanConfirmationError("NO_CHAT_ENTRY", f"the delegation's {key} is not a verified owner chat message")
    return HumanConfirmation(subject=subject, channel="owner-delegated",
                             operator=f"claude (owner-delegated, {d.get('id')}; chat {e['id'][:12]})",
                             nonce=f"delegated:{e['id']}:{secrets.token_hex(4)}",
                             confirmed_at=datetime.now(timezone.utc).isoformat(), _issuer=_ISSUER)


def derive(confirmation, parent_subject: str, subject: str) -> "HumanConfirmation":
    """One owner confirmation covering several exact sub-actions of ONE command (e.g. granting each content category
    of a fictional project). The parent must be a genuine terminal confirmation for `parent_subject`; each derived
    confirmation has its own nonce and cannot be reused."""
    require(confirmation, parent_subject)
    return HumanConfirmation(subject=subject, channel=confirmation.channel, operator=confirmation.operator,
                             nonce=f"{confirmation.nonce}:{secrets.token_hex(4)}",
                             confirmed_at=confirmation.confirmed_at, _issuer=_ISSUER)


def require(confirmation, expected_subject: str) -> "HumanConfirmation":
    """Validate that a confirmation exists, is genuine, and covers exactly `expected_subject`."""
    if confirmation is None:
        raise HumanConfirmationError("MISSING", "This action requires the owner's confirmation.")
    if not isinstance(confirmation, HumanConfirmation) or confirmation._issuer is not _ISSUER:
        raise HumanConfirmationError("NOT_ISSUED", "Confirmation object was not issued by the terminal flow.")
    if confirmation.subject != expected_subject:
        raise HumanConfirmationError(
            "WRONG_SUBJECT",
            f"Confirmation was for '{confirmation.subject}', not '{expected_subject}'.",
        )
    return confirmation
