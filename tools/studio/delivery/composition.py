"""Provider-independent composition manifests + OPTIONAL composition adapters (Phase 12 §7-§8).

A composition is never added to an ad by default. A manifest only references:
  * a REVIEWED local template from templates/compositions/ (template file hash pinned in the registry),
  * registered, owner-APPROVED assets of the project (by asset id; hashes re-checked),
  * visible text ONLY from an explicit authorized list (owner-authorized strings or exact ledger lines),
  * typed scalar parameters with bounded durations.
No HTML/JS/shell from model output, no remote URLs, no credentials. Diagnostic templates are refused for production
exports. Adapters:
  HyperFramesAdapter       NOT INSTALLED (installation needs the owner's approval of the pinned proposal):
                           available() is False with the reason; render() raises. No fabricated results.
  SimulatedCompositionAdapter  TESTS ONLY: renders a plain local FFmpeg colour clip so the interface (preview, check,
                           render, cancel, technical QC) can be exercised; marked synthetic.
The FFmpeg-only delivery path never depends on any of this.
"""

import hashlib
import json
import re
from pathlib import Path

from ..inspection import media
from . import DeliveryError

TEMPLATE_DIR = Path("templates") / "compositions"
MAX_SECONDS = 6.0
URL = re.compile(r"(https?:|ftp:|file:|data:|//)", re.I)


def _sha_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def load_registry(root):
    from .. import DEFAULT_ROOT
    for base in (Path(root), Path(DEFAULT_ROOT)):
        f = base / TEMPLATE_DIR / "registry.json"
        if f.is_file():
            return base, json.loads(f.read_text(encoding="utf-8"))
    raise DeliveryError("NO_TEMPLATES", "templates/compositions/registry.json is missing")


def validate(studio, project, manifest, *, production=True):
    """Return a list of problems (empty = valid). Never raises for content problems."""
    p = []
    base, reg = load_registry(studio.root)
    tid = manifest.get("template")
    t = reg["templates"].get(tid)
    if t is None:
        return [f"template {tid!r} is not a reviewed template"]
    tfile = base / TEMPLATE_DIR / t["file"]
    if not tfile.is_file() or _sha_file(tfile) != t["sha256"]:
        p.append(f"template {tid} file is missing or changed since review")
    if production and t.get("diagnostic_only"):
        p.append(f"template {tid} is diagnostic-only and can never be part of a production export")
    dur = manifest.get("duration_seconds")
    if not isinstance(dur, (int, float)) or not 0 < dur <= min(MAX_SECONDS, t.get("max_seconds", MAX_SECONDS)):
        p.append(f"duration must be > 0 and <= {min(MAX_SECONDS, t.get('max_seconds', MAX_SECONDS))} s")
    pdir = Path(studio.root) / "projects" / project
    man = json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
    assets = {a["asset_id"]: a for a in man["assets"]}
    for slot in t.get("asset_slots", []):
        aid = (manifest.get("assets") or {}).get(slot)
        a = assets.get(aid)
        if a is None:
            p.append(f"asset slot {slot}: asset {aid!r} is not registered")
            continue
        if a.get("approval_status") != "approved":
            p.append(f"asset {aid} is not owner-approved")
        f = pdir / a["path"]
        if not f.is_file() or media.sha256(f) != a["sha256"]:
            p.append(f"asset {aid} is missing or changed since registration (stale source)")
    allowed_text = set((manifest.get("authorized_text") or []))
    for slot in t.get("text_slots", []):
        s = (manifest.get("text") or {}).get(slot["name"])
        if s is None:
            continue
        if s not in allowed_text:
            p.append(f"text slot {slot['name']}: text is not in the owner-authorized list (no captions or new claims)")
        if len(s) > slot["max_chars"]:
            p.append(f"text slot {slot['name']}: {len(s)} characters overflows the {slot['max_chars']}-character box")
    for k, v in (manifest.get("params") or {}).items():
        if k not in t.get("params", {}):
            p.append(f"parameter {k} is not defined by the template")
        elif not isinstance(v, (int, float, bool)) and not (isinstance(v, str) and len(v) <= 40 and not URL.search(v)
                                                           and "<" not in v):
            p.append(f"parameter {k} must be a short plain value (no markup, scripts or URLs)")
    if URL.search(json.dumps(manifest)):
        p.append("manifests may not reference remote or inline resources")
    return p


class CompositionAdapter:
    name = "base"
    synthetic = False

    def available(self):
        return False, "not implemented"

    def check(self, studio, project, manifest, *, production=True):
        return validate(studio, project, manifest, production=production)

    def render(self, studio, project, manifest, out, *, cancel=None):  # pragma: no cover - interface
        raise NotImplementedError


class HyperFramesAdapter(CompositionAdapter):
    """Deferred: HyperFrames is NOT installed (owner approval of docs/production/HYPERFRAMES_INSTALL_PROPOSAL.md
    required). This adapter never shells out while uninstalled and never fabricates a render."""
    name = "hyperframes"

    def available(self):
        return False, ("HyperFrames is not installed: installation awaits the owner's approval of the pinned proposal "
                       "(docs/production/HYPERFRAMES_INSTALL_PROPOSAL.md)")

    def render(self, studio, project, manifest, out, *, cancel=None):
        raise DeliveryError("NOT_INSTALLED", self.available()[1])


class SimulatedCompositionAdapter(CompositionAdapter):
    """TESTS ONLY. Produces a plain colour clip with silent audio (no text is drawn)."""
    name = "simulated-composition"
    synthetic = True

    def __init__(self, *, fail=False, wrong_duration=False):
        self.fail, self.wrong = fail, wrong_duration

    def available(self):
        return True, "synthetic test adapter"

    def render(self, studio, project, manifest, out, *, cancel=None):
        probs = self.check(studio, project, manifest, production=manifest.get("production", True))
        if probs:
            raise DeliveryError("INVALID_COMPOSITION", "; ".join(probs))
        if cancel is not None and cancel():
            raise DeliveryError("CANCELLED", "render cancelled before it started")
        if self.fail:
            raise DeliveryError("RENDER_FAILED", "simulated render failure")
        out = Path(out)
        if out.exists():
            raise DeliveryError("EXISTS", f"{out} exists")
        d = manifest["duration_seconds"] + (0.5 if self.wrong else 0.0)
        media.ffmpeg("-v", "error", "-f", "lavfi", "-i", f"color=c=0x203040:s=480x854:r=24:d={d}", "-f", "lavfi",
                     "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{d}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                     "-c:a", "aac", str(out))
        info = media.probe(out)
        qc = {"duration_ok": abs(info["duration"] - manifest["duration_seconds"]) <= 1 / 24 + 0.03,
              "geometry_ok": (info["video"]["width"], info["video"]["height"]) == (480, 854)}
        if not all(qc.values()):
            raise DeliveryError("COMPOSITION_QC_FAILED", f"technical QC of the composition failed: {qc}")
        return {"file": str(out), "sha256": media.sha256(out), "qc": qc, "synthetic": True}


def adapters():
    return {"hyperframes": HyperFramesAdapter()}


__all__ = ["validate", "HyperFramesAdapter", "SimulatedCompositionAdapter", "adapters", "load_registry"]
