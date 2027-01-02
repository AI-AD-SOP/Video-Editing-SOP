"""Phase 12: final assembly and delivery (timeline compiler, FFmpeg assembly, full-ad QC, owner final approval, export,
optional composition adapters). Reuses the Phase 9 inspection tools; never regenerates footage; never adds captions,
music, overlays, end cards or speech by default. See docs/production/DELIVERY_SPEC.md."""

import json
from pathlib import Path

from ..errors import StudioError


class DeliveryError(StudioError):
    pass


def load_profile(root):
    from .. import DEFAULT_ROOT
    for p in (Path(root) / "config" / "delivery_profile.json", Path(DEFAULT_ROOT) / "config" / "delivery_profile.json"):
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    raise DeliveryError("NO_PROFILE", "config/delivery_profile.json is missing")


__all__ = ["DeliveryError", "load_profile"]
