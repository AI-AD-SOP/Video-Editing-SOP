"""Project intake: project creation, script ingestion (deterministic), asset registration with fingerprints.

Script format understood by the parser (documented in docs/production/PLANNING_ENGINE.md):
    [Stage direction or scene description]            -> stage_direction (scene_cue if it starts with SCENE/INT./EXT.)
    SPEAKER: spoken words                            -> spoken, on-screen
    SPEAKER (V.O.): words  /  NARRATOR: words        -> narration
    SPEAKER (O.S.): words                            -> spoken, off-screen
    SPEAKER: (softly) words                          -> leading parenthetical stored as delivery note, not as speech
    ALT HOOK A - SPEAKER: words  /  ALTERNATE OPENING B - ...  -> variant line; BLOCKS until the owner selects one
The original file is copied unchanged into inputs/, made read-only and fingerprinted. The ledger keeps the exact
spoken words and punctuation; nothing is rewritten.
"""

import hashlib
import json
import os
import re
import shutil
import stat
from pathlib import Path

from ..errors import StudioError

LINE_RE = re.compile(r"^(?:(?P<alt>ALT(?:ERNATE)?\s+(?:HOOK|OPENING)\s+(?P<variant>[A-Z0-9]+))\s*[-–:]\s*)?"
                     r"(?P<speaker>[A-Z][A-Z0-9 .'\-]{0,40}?)\s*(?:\((?P<ext>V\.O\.|O\.S\.|VO|OS)\))?\s*:\s*(?P<text>.+)$")


class IntakeError(StudioError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def init_project(root, project_id, *, brand, title, sop, settings=None, synthetic=False):
    pdir = Path(root) / "projects" / project_id
    if (pdir / "project.json").exists():
        raise IntakeError("PROJECT_EXISTS", f"{project_id} already exists")
    for sub in ("inputs", "derived", "assets", "script", "claims", "plan", "plan/briefs", "continuity/observed",
                "lessons", "reviews"):
        (pdir / sub).mkdir(parents=True, exist_ok=True)
    base = {"platform": "unknown", "aspect_ratio": "9:16", "resolution": "480p", "language": "unknown",
            "target_audience": "unknown", "cta": "unknown"}
    base.update(settings or {})
    _write_json(pdir / "project.json", {
        "schema_version": 1, "project_id": project_id, "brand": brand, "title": title, "synthetic": synthetic,
        "sop_id": sop["sop_id"], "sop_version": sop["version"], "sop_sha256": sop["sha256"], "settings": base,
        "unknowns": [k for k, v in base.items() if v == "unknown"]})
    _write_json(pdir / "assets" / "manifest.json", {"schema_version": 1, "project_id": project_id, "assets": []})
    _write_json(pdir / "claims" / "register.json", {"schema_version": 1, "project_id": project_id, "claims": []})
    return pdir


def register_asset(pdir, src, *, asset_id, asset_type, purpose, source="owner", permission="unknown",
                   role=None, derived_from=None):
    """Copy an original into inputs/ (read-only), fingerprint it and add it to the manifest as 'pending'."""
    pdir, src = Path(pdir), Path(src)
    if not src.is_file():
        raise IntakeError("ASSET_MISSING", f"file not found: {src}")
    dest = pdir / "inputs" / src.name
    if src.resolve() != dest.resolve():
        if dest.exists():
            raise IntakeError("INPUT_EXISTS", f"inputs/{src.name} already exists; originals are never overwritten")
        shutil.copy2(src, dest)
    os.chmod(dest, stat.S_IREAD)
    man_path = pdir / "assets" / "manifest.json"
    man = json.loads(man_path.read_text(encoding="utf-8"))
    if any(a["asset_id"] == asset_id for a in man["assets"]):
        raise IntakeError("DUPLICATE_ASSET_ID", f"{asset_id} already registered")
    versions = [a["version"] for a in man["assets"] if a["type"] == asset_type and a.get("role") == role]
    entry = {"asset_id": asset_id, "type": asset_type, "path": f"inputs/{src.name}", "sha256": sha256_file(dest),
             "version": (max(versions) + 1) if versions else 1, "source": source, "permission_to_use": permission,
             "approval_status": "pending", "purpose": purpose, "derived_from": derived_from, "role": role}
    if asset_type == "style_reference_video":
        entry["role"] = role or "style_only"
        entry["purpose"] = purpose + " [STYLE ONLY: do not copy story, product, characters, dialogue, branding or shots]"
    man["assets"].append(entry)
    _write_json(man_path, man)
    return entry


def parse_script(text: str, *, selected_variant=None):
    """Parse script text into ledger lines (exact words). Returns (lines, speakers)."""
    lines, speakers, order = [], set(), 0
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        order += 1
        lid = f"L{order:03d}"
        if s.startswith("[") and s.endswith("]"):
            inner = s[1:-1].strip()
            kind = "scene_cue" if re.match(r"^(SCENE|INT\.|EXT\.)", inner, re.I) else "stage_direction"
            lines.append({"line_id": lid, "order": order, "kind": kind, "text": inner, "speaker": None,
                          "presence": None, "contains_claim": False, "claim_ids": [], "is_cta": False,
                          "ambiguity": None, "variant": None, "delivery_note": None})
            continue
        m = LINE_RE.match(s)
        if not m:
            lines.append({"line_id": lid, "order": order, "kind": "stage_direction", "text": s, "speaker": None,
                          "presence": None, "contains_claim": False, "claim_ids": [], "is_cta": False,
                          "ambiguity": "unrecognised line format: is this speech or direction?", "variant": None,
                          "delivery_note": None})
            continue
        speaker = m.group("speaker").strip()
        text_ = m.group("text").strip()
        note = None
        pm = re.match(r"^\(([^)]*)\)\s*(.+)$", text_)
        if pm:
            note, text_ = pm.group(1), pm.group(2)
        # mid-line directions ("Earl. (a long pause) How?") are not spoken either
        inner_notes = re.findall(r"\(([^)]*)\)", text_)
        if inner_notes:
            text_ = re.sub(r"\s*\([^)]*\)\s*", " ", text_).strip()
            note = "; ".join(([note] if note else []) + inner_notes)
        ext = (m.group("ext") or "").replace(".", "").upper()
        narration = ext == "VO" or speaker.upper().startswith("NARRATOR")
        char_id = "CHAR_" + re.sub(r"[^A-Z0-9]+", "_", speaker.upper()).strip("_")
        speakers.add(char_id)
        variant = m.group("variant")
        ambiguity = None
        if variant and variant != selected_variant:
            ambiguity = (f"alternate opening {variant}: the intended version must be selected by the owner "
                         "before production (do not include every alternate)")
        lines.append({"line_id": lid, "order": order, "kind": "narration" if narration else "spoken",
                      "text": text_, "speaker": char_id,
                      "presence": "narration" if narration else ("off_screen" if ext == "OS" else "on_screen"),
                      "contains_claim": False, "claim_ids": [], "is_cta": False, "ambiguity": ambiguity,
                      "variant": variant, "delivery_note": note})
    return lines, speakers


def ingest_script(pdir, src, *, asset_id="AST_SCRIPT_V1", selected_variant=None, cta_line_ids=(), source="owner"):
    """Register the original script and build script/ledger.json from it. Never edits the source."""
    pdir = Path(pdir)
    entry = register_asset(pdir, src, asset_id=asset_id, asset_type="script", purpose="final locked script",
                           source=source, permission="granted")
    text = (pdir / entry["path"]).read_text(encoding="utf-8")
    lines, speakers = parse_script(text, selected_variant=selected_variant)
    for l in lines:
        l["is_cta"] = l["line_id"] in set(cta_line_ids)
    project = json.loads((pdir / "project.json").read_text(encoding="utf-8"))
    ledger = {"schema_version": 1, "project_id": project["project_id"], "source_asset_id": asset_id,
              "source_sha256": entry["sha256"], "locked": True, "selected_variant": selected_variant, "lines": lines}
    _write_json(pdir / "script" / "ledger.json", ledger)
    return ledger, sorted(speakers)
