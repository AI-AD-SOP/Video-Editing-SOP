"""Official SOP registry and integrity check.

config/sop.json names the single authoritative SOP file and its SHA-256 hash.
If the file is missing, changed, or not adopted, paid generation is blocked.
"""

import hashlib
import json
from pathlib import Path

from .errors import GateBlocked


class SopIntegrityError(GateBlocked):
    """The official SOP is missing, unregistered, not adopted, or does not match its recorded hash."""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_registry(root: Path) -> dict:
    path = Path(root) / "config" / "sop.json"
    try:
        reg = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SopIntegrityError("SOP_UNREGISTERED", "config/sop.json is missing.")
    except json.JSONDecodeError as e:
        raise SopIntegrityError("SOP_REGISTRY_INVALID", f"config/sop.json is not valid JSON: {e}")
    active = reg.get("active")
    if not isinstance(active, dict):
        raise SopIntegrityError("SOP_REGISTRY_INVALID", "config/sop.json has no 'active' entry.")
    for key in ("sop_id", "version", "path", "sha256", "adopted"):
        if key not in active:
            raise SopIntegrityError("SOP_REGISTRY_INVALID", f"config/sop.json 'active' lacks '{key}'.")
    return active


def verify_active(root: Path) -> dict:
    """Return the active SOP entry after verifying it. Raises SopIntegrityError otherwise."""
    root = Path(root)
    active = load_registry(root)
    if active["adopted"] is not True:
        raise SopIntegrityError("SOP_NOT_ADOPTED", "The registered SOP has not been adopted by the owner.")
    path = root / active["path"]
    if not path.is_file():
        raise SopIntegrityError("SOP_MISSING", f"Official SOP not found at {active['path']}.")
    actual = _sha256(path)
    if actual != active["sha256"].lower():
        raise SopIntegrityError(
            "SOP_CHANGED",
            f"{active['path']} does not match its registered hash. The SOP may have been edited or replaced. "
            "Paid generation is blocked until the owner confirms the new version.",
        )
    sups = []
    reg = json.loads((root / "config" / "sop.json").read_text(encoding="utf-8"))
    for sup in reg.get("supplements", []):
        sp = root / sup["path"]
        if not sp.is_file():
            raise SopIntegrityError("SOP_SUPPLEMENT_MISSING", f"SOP supplement not found at {sup['path']}.")
        if _sha256(sp) != sup["sha256"].lower():
            raise SopIntegrityError("SOP_SUPPLEMENT_CHANGED", f"{sup['path']} does not match its registered hash. "
                                    "Paid generation is blocked until the owner confirms the new version.")
        sups.append({"id": sup["id"], "title": sup.get("title"), "path": sup["path"], "verified_sha256": sup["sha256"]})
    return dict(active, verified_sha256=actual, supplements=sups)
