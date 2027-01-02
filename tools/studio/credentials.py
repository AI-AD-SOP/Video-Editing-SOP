"""Provider credentials: loaded only by the integration process at runtime, never shown to Claude or written to logs.

Where the key lives: the REVANA_API_KEY environment variable, or the git-ignored `.env` file in the studio root.
Claude Code is denied direct reads of `.env` (.claude/settings.json). The OWNER stores the key with
`studio provider set-key`, which asks for it with hidden input (no echo, nothing in command history) and writes it
to `.env` atomically. The key is never accepted as a command-line argument.

Everything that might be displayed goes through `redact()`, which removes the key and signed/temporary URL
query strings.
"""

import getpass
import os
import re
from pathlib import Path

from .errors import StudioError

KEY_NAME = "REVANA_API_KEY"
OPENAI_KEY_NAME = "OPENAI_API_KEY"   # Phase 10: separate from Revana (and from Claude Code's own credentials)
PLACEHOLDERS = ("your-revana-api-key-here", "your-openai-api-key-here")
SET_KEY_COMMAND = {KEY_NAME: "studio provider set-key", OPENAI_KEY_NAME: "studio reasoning set-key"}
PROVIDER_LABEL = {KEY_NAME: "Revana", OPENAI_KEY_NAME: "OpenAI"}
_URL_QUERY = re.compile(r"(https?://[^\s\"'?#]+)\?[^\s\"'#]*")
_BEARER = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.I)


class CredentialError(StudioError):
    pass


def _env_file(root) -> Path:
    return Path(root) / ".env"


def _read_env_file(root):
    p = _env_file(root)
    out = {}
    if p.is_file():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def load_key(root, environ=None, key_name=KEY_NAME):
    """The API key for the integration process. Raises CredentialError (without the value) when missing."""
    environ = os.environ if environ is None else environ
    key = (environ.get(key_name) or _read_env_file(root).get(key_name) or "").strip()
    if not key or key in PLACEHOLDERS:
        raise CredentialError("NO_CREDENTIAL", f"No {PROVIDER_LABEL.get(key_name, key_name)} API key is "
                              f"configured. The owner runs `{SET_KEY_COMMAND.get(key_name)}` (hidden input).")
    return key


def key_status(root, environ=None, key_name=KEY_NAME):
    """Safe to display: configured or not, where from, and a masked fingerprint (never the key)."""
    environ = os.environ if environ is None else environ
    src = "environment" if environ.get(key_name) else (".env" if _read_env_file(root).get(key_name) else None)
    try:
        key = load_key(root, environ, key_name)
    except CredentialError:
        return {"configured": False, "source": src}
    return {"configured": True, "source": src, "masked": mask(key)}


def mask(secret):
    s = str(secret or "")
    return "(empty)" if not s else ("*" * 4 + s[-4:] if len(s) >= 12 else "****")


def redact(text, secrets=()):
    t = str(text)
    for s in secrets:
        if s:
            t = t.replace(s, "[REDACTED]")
    t = _BEARER.sub(r"\1[REDACTED]", t)
    return _URL_QUERY.sub(r"\1?[REDACTED]", t)


def store_key(root, key, key_name=KEY_NAME):
    """Write/replace one key in .env atomically, keeping every other line. Used by the owner-only set-key."""
    key = (key or "").strip()
    if len(key) < 16 or any(c.isspace() for c in key) or "=" in key:
        raise CredentialError("BAD_KEY_FORMAT", "that does not look like an API key (nothing was saved)")
    p = _env_file(root)
    lines = p.read_text(encoding="utf-8").splitlines() if p.is_file() else []
    lines = [l for l in lines if not l.strip().startswith(key_name + "=")] + [f"{key_name}={key}"]
    tmp = p.with_name(".env.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def interactive_set_key(root, *, stdin=None, getpass_fn=getpass.getpass, output_fn=print, key_name=KEY_NAME):
    """OWNER ONLY. Hidden-input prompt (twice). Refuses to run without a real interactive terminal."""
    from .human import is_interactive
    import sys
    if not is_interactive(stdin if stdin is not None else sys.stdin):
        raise CredentialError("NOT_INTERACTIVE", f"Run `{SET_KEY_COMMAND.get(key_name)}` yourself in an interactive "
                              "terminal.")
    output_fn(f"Paste your {PROVIDER_LABEL.get(key_name, key_name)} API key. It will not be shown on screen.")
    a = getpass_fn("API key: ")
    b = getpass_fn("Paste it again to confirm: ")
    if a != b:
        raise CredentialError("MISMATCH", "The two entries differ. Nothing was saved.")
    store_key(root, a, key_name)
    output_fn(f"Saved to .env (git-ignored) as {key_name} ({mask(a)}). Spending is still controlled by the "
              "budget configuration for that provider.")


__all__ = ["OPENAI_KEY_NAME", "load_key", "key_status", "mask", "redact", "store_key", "interactive_set_key", "CredentialError"]
