"""Default-deny data sharing (section 4).

Nothing leaves this computer for a model provider unless the OWNER has granted that exact combination:
project x provider x content category (CATEGORIES). Grants and revocations are append-only records made through the
owner's terminal confirmation; the latest record wins. Revana authorization never implies OpenAI authorization, and a
grant is never a substitute for the brand's rights or the employer's permission (the owner confirms both).
Providers: "openai" (API) and "openai_manual" (owner pastes an exported bundle into ChatGPT themselves).
"Simulated" (tests) never leaves the computer and needs no grant.
"""

from .. import db, human
from ..errors import StudioError
from .roles import CATEGORIES

PROVIDERS = ("openai", "openai_manual", "openai_plan")
# extra owner confirmations (not content categories) recorded through the same grant mechanism
CONFIRMATIONS = ("commercial_use_confirmed",)
LOCAL_PROVIDERS = ("simulated", "claude_local")


class DataPolicyError(StudioError):
    pass


def subject(project, provider, category, action):
    return f"data-share:{project}:{provider}:{category}:{action}"


def record(studio, project, provider, category, action, *, purpose, retention_note, confirmation):
    if provider not in PROVIDERS:
        raise DataPolicyError("UNKNOWN_PROVIDER", f"provider must be one of {PROVIDERS}")
    if category not in CATEGORIES + CONFIRMATIONS:
        raise DataPolicyError("UNKNOWN_CATEGORY", f"category must be one of {CATEGORIES + CONFIRMATIONS}")
    if action not in ("grant", "revoke"):
        raise DataPolicyError("BAD_ACTION", "grant or revoke")
    if action == "grant" and (not str(purpose).strip() or not str(retention_note).strip()):
        raise DataPolicyError("MISSING_FIELD", "a grant states its purpose and the retention behaviour explained")
    human.require(confirmation, subject(project, provider, category, action))
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM data_authorizations").fetchone()["n"]
        if studio.conn.execute("SELECT 1 FROM data_authorizations WHERE nonce=?", (confirmation.nonce,)).fetchone():
            raise DataPolicyError("REUSED", "this confirmation was already used")
        studio.conn.execute(
            "INSERT INTO data_authorizations(id, uid, created_at, project, provider, category, action, purpose, "
            "retention_note, channel, operator, nonce) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (n, f"DA-{n:06d}", studio.now_iso(), project, provider, category, action, purpose or "", retention_note or "",
             confirmation.channel, confirmation.operator, confirmation.nonce))
    return status(studio, project, provider)


def allowed(studio, project, provider, category):
    if provider in LOCAL_PROVIDERS:
        return True
    row = studio.conn.execute("SELECT action FROM data_authorizations WHERE project=? AND provider=? AND category=? "
                              "ORDER BY id DESC LIMIT 1", (project, provider, category)).fetchone()
    return bool(row and row["action"] == "grant")


def project_is_synthetic(studio, project):
    import json
    from pathlib import Path
    p = Path(studio.root) / "projects" / str(project) / "project.json"
    return bool(json.loads(p.read_text(encoding="utf-8")).get("synthetic")) if p.is_file() else False


def check(studio, project, provider, categories):
    if provider == "openai_plan" and not project_is_synthetic(studio, project) and \
            not allowed(studio, project, provider, "commercial_use_confirmed"):
        raise DataPolicyError("COMMERCIAL_USE_NOT_CONFIRMED", "real production material is not sent through the "
                              "personal ChatGPT plan until the owner confirms that OpenAI's terms allow this commercial "
                              "use and the brand permits it (`studio reasoning authorize-data <project> openai_plan "
                              "commercial_use_confirmed`). Nothing was sent.")
    missing = [c for c in categories if not allowed(studio, project, provider, c)]
    if missing:
        raise DataPolicyError("DATA_NOT_AUTHORIZED", f"the owner has not authorized sending {missing} of project "
                              f"'{project}' to {provider}. Nothing was sent. (Default deny; the owner grants with "
                              "`studio reasoning authorize-data`.)")


def status(studio, project, provider=None):
    out = {}
    for p in ([provider] if provider else PROVIDERS):
        out[p] = {c: allowed(studio, project, p, c) for c in CATEGORIES}
    return out


__all__ = ["record", "allowed", "check", "status", "subject", "DataPolicyError", "PROVIDERS"]
