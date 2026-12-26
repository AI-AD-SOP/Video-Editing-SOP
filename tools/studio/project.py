"""Project file layout and the deterministic preflight runner (SOP Sections 02, 03, 08, 15).

Layout of projects/<project-id>/ (see docs/production/DATA_SPEC.md):
    project.json                 brief, settings, SOP binding, unknowns
    inputs/                      immutable originals (never edited)
    derived/                     derived assets (crops, frames, previews)
    assets/manifest.json         asset registry (IDs, hashes, permissions, approvals)
    script/ledger.json           locked verbatim script lines
    claims/register.json         claims and compliance status
    plan/mega-context.md         human-readable master blueprint (versioned)
    plan/shot-plan.json          structured shots + segment map
    continuity/observed/         observed ending records (seg-NN-vK.json)
    lessons/                     project-specific lessons
Production state (segments, versions, approvals, QC, budget) lives in state/studio.db.
"""

import json
from pathlib import Path

from . import sop as sop_mod
from .validation import (BLOCKER, INFO, MAJOR, Enum, Issue, check_fields, file_sha256, validate_claims,
                         validate_ledger, validate_manifest, validate_mega_context, validate_plan)

LAYOUT = {
    "project": "project.json",
    "manifest": "assets/manifest.json",
    "ledger": "script/ledger.json",
    "claims": "claims/register.json",
    "mega_context": "plan/mega-context.md",
    "plan": "plan/shot-plan.json",
}
PROJECT_SPEC = {"schema_version": int, "project_id": str, "brand": str, "title": str, "sop_id": str,
                "sop_version": str, "sop_sha256": str,
                "settings": {"platform": str, "aspect_ratio": str, "resolution": str, "language": str,
                             "target_audience": str, "cta": str},
                "unknowns": list}
PRODUCTION_CRITICAL_SETTINGS = ("aspect_ratio", "resolution")


def load_json(path: Path, issues: list, key: str):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        issues.append(Issue(BLOCKER, "RECORD_MISSING", f"{key} not found ({path.name})", key))
    except json.JSONDecodeError as e:
        issues.append(Issue(BLOCKER, "RECORD_INVALID_JSON", f"{key} is not valid JSON: {e}", key))
    return None


def load_settings(root: Path) -> dict:
    try:
        return json.loads((Path(root) / "config" / "settings.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def run_preflight(root, project_id: str, settings: dict = None) -> list:
    """Run every deterministic check over a project's records. Returns a list of Issues."""
    root = Path(root)
    pdir = root / "projects" / project_id
    settings = settings if settings is not None else load_settings(root)
    # a project may carry its own MEASURED speaking rate (words_per_second); the global value is only an estimate
    try:
        rate = json.loads((pdir / "project.json").read_text(encoding="utf-8"))["settings"].get("words_per_second")
    except (OSError, ValueError, KeyError):
        rate = None
    if rate:
        settings = {**settings, "words_per_second": rate}
    issues = []
    try:
        active = sop_mod.verify_active(root)
    except sop_mod.SopIntegrityError as e:
        issues.append(Issue(BLOCKER, e.code, e.message, "sop"))
        active = None

    recs = {}
    for key, rel in LAYOUT.items():
        path = pdir / rel
        if key == "mega_context":
            recs[key] = path.read_text(encoding="utf-8") if path.is_file() else None
            if recs[key] is None:
                issues.append(Issue(BLOCKER, "RECORD_MISSING", f"{rel} not found", key))
        else:
            recs[key] = load_json(path, issues, key)

    proj = recs["project"]
    if proj is not None and check_fields(proj, PROJECT_SPEC, "project", issues):
        if proj["project_id"] != project_id:
            issues.append(Issue(BLOCKER, "PROJECT_ID_MISMATCH", "project.json project_id does not match folder", "project"))
        if active and (proj["sop_sha256"] != active["sha256"] or proj["sop_version"] != active["version"]):
            issues.append(Issue(MAJOR, "PROJECT_SOP_OUTDATED",
                                "project was planned against a different SOP version; review before production",
                                "project"))
        for k, v in proj["settings"].items():
            if str(v).strip().lower() == "unknown":
                sev = BLOCKER if k in PRODUCTION_CRITICAL_SETTINGS else INFO
                issues.append(Issue(sev, "SETTING_UNKNOWN", f"setting '{k}' is unknown; ask the owner, do not invent",
                                    "project.settings"))
        # Owner decisions OD-001 / OD-002: 9:16 and 480p unless an explicit owner-approved exception is recorded
        defaults = {"aspect_ratio": settings.get("default_aspect_ratio", "9:16"),
                    "resolution": settings.get("default_resolution", "480p")}
        exceptions = {e.get("setting"): e for e in proj.get("settings_exceptions", []) if isinstance(e, dict)}
        for k, default in defaults.items():
            v = str(proj["settings"].get(k, "")).strip()
            if v.lower() in ("", "unknown") or v == default:
                continue
            exc = exceptions.get(k)
            if not exc or exc.get("value") != v or not str(exc.get("owner_approval_ref", "")).strip():
                issues.append(Issue(BLOCKER, "SETTING_NOT_APPROVED",
                                    f"{k} '{v}' differs from the owner default '{default}' (OD-001/OD-002) without a "
                                    "recorded owner-approved exception", "project.settings"))

    if recs["manifest"] is not None:
        issues += validate_manifest(recs["manifest"], root=pdir)
    if recs["ledger"] is not None:
        issues += validate_ledger(recs["ledger"])
        if recs["manifest"] is not None:
            src = next((a for a in recs["manifest"].get("assets", [])
                        if isinstance(a, dict) and a.get("asset_id") == recs["ledger"].get("source_asset_id")), None)
            if src is None:
                issues.append(Issue(BLOCKER, "SCRIPT_SOURCE_UNREGISTERED", "ledger source script is not in the manifest",
                                    "ledger"))
            elif src.get("sha256") != recs["ledger"].get("source_sha256"):
                issues.append(Issue(BLOCKER, "SCRIPT_SOURCE_CHANGED",
                                    "the registered script file differs from the one the ledger was locked from",
                                    "ledger"))
    if recs["claims"] is not None and recs["ledger"] is not None:
        issues += validate_claims(recs["claims"], recs["ledger"])
    if recs["mega_context"] is not None:
        issues += validate_mega_context(recs["mega_context"])
    if all(recs[k] is not None for k in ("plan", "ledger", "manifest", "claims")):
        issues += validate_plan(recs["ledger"], recs["plan"], recs["manifest"], recs["claims"], settings)
    return issues


def preflight_summary(issues) -> dict:
    counts = {}
    for i in issues:
        counts[i.severity] = counts.get(i.severity, 0) + 1
    return {"passed": not any(i.severity in (BLOCKER, MAJOR) for i in issues), "counts": counts}


__all__ = ["run_preflight", "preflight_summary", "LAYOUT", "file_sha256", "Enum"]
