"""Capability registry (config/providers/revana.json): loading, freshness, request validation and cost estimation.

The registry records what the OFFICIAL documentation says (status documented / not_documented / conflicting) and
whether a live test confirmed it (`live_verified`). Validation is strict: anything outside the documented values is
refused; unknown or stale pricing makes the cost unknown, which the budget guard blocks.
"""

import json
import math
from datetime import date
from pathlib import Path

from ..errors import StudioError

PREFERRED_VIDEO_MODEL = "seedance-2.5"
PREFERRED_IMAGE_MODEL = "nano-banana-pro"


class RegistryError(StudioError):
    pass


def load(root, provider="revana"):
    p = Path(root) / "config" / "providers" / f"{provider}.json"
    if not p.is_file():
        raise RegistryError("NO_REGISTRY", f"config/providers/{provider}.json not found")
    return json.loads(p.read_text(encoding="utf-8"))


def model(reg, name):
    m = reg["models"].get(name)
    if m is None:
        raise RegistryError("UNSUPPORTED_MODEL", f"model '{name}' is not in the verified capability registry")
    return m


def pricing_fresh(reg, today=None, pricing=None):
    verified = (pricing or {}).get("verified_on") or reg.get("verified_on")
    try:
        age = ((today or date.today()) - date.fromisoformat(verified)).days
    except (TypeError, ValueError):
        return False, "pricing verification date unknown"
    if age > int(reg.get("pricing_max_age_days", 30)):
        return False, f"pricing was verified {age} days ago (max {reg.get('pricing_max_age_days')}); re-verify first"
    return True, f"verified {verified}"


def profile(reg, name, today=None):
    """Capability profile for the continuity gate and reference selection."""
    m = model(reg, name)
    f = m.get("fields", {})
    ok, why = pricing_fresh(reg, today, m.get("pricing"))
    return {"name": f"{reg.get('provider', 'revana')}:{name}", "verified": bool(m.get("authorized_for_production")) and ok,
            "verification": ("documented + partially live-verified" if str(m.get("live_verified")).startswith("partial")
                             else "live" if m.get("live_verified") is True else "documented"),
            "pricing_status": why, "synthetic": False,
            "max_prompt_chars": f.get("prompt", {}).get("max_chars"),
            "max_segment_seconds": f.get("duration", {}).get("max"),
            "min_segment_seconds": f.get("duration", {}).get("min"),
            "supported_reference_types": ["character_sheet", "character_image", "product_image", "environment_image",
                                          "wardrobe_image", "ending_frame", "preceding_excerpt", "preceding_segment",
                                          "voice_sample"] if "reference_image_urls" in f else ["character_sheet"],
            "max_reference_images": f.get("reference_image_urls", {}).get("max"),
            "max_reference_videos": f.get("reference_video_urls", {}).get("max"),
            "max_reference_audios": f.get("reference_audio_urls", {}).get("max"),
            "min_reference_video_seconds": f.get("reference_video_urls", {}).get("each_seconds", [0])[0],
            "max_total_reference_video_seconds": f.get("reference_video_urls", {}).get("total_seconds_max"),
            "max_total_reference_audio_seconds": f.get("reference_audio_urls", {}).get("total_seconds_max"),
            "max_reference_assets": None}


def validate_video_input(reg, name, inp):
    """Problems with a Seedance input object (documented rules only). Empty list = valid."""
    m = model(reg, name)
    f = m["fields"]
    p = []
    allowed = set(f)
    for k in inp:
        if k not in allowed:
            p.append(f"unknown parameter '{k}' (not in the documented schema)")
    prompt = inp.get("prompt") or ""
    if not prompt.strip():
        p.append("prompt is required")
    if len(prompt) > f["prompt"]["max_chars"]:
        p.append(f"prompt is {len(prompt)} characters; the documented maximum is {f['prompt']['max_chars']} "
                 "(never truncated: restructure the brief or the plan)")
    if inp.get("resolution") not in f["resolution"]["values"]:
        p.append(f"resolution '{inp.get('resolution')}' unsupported")
    if inp.get("aspect_ratio") not in f["aspect_ratio"]["values"]:
        p.append(f"aspect ratio '{inp.get('aspect_ratio')}' unsupported")
    d = inp.get("duration")
    if not isinstance(d, int) or (d != f["duration"]["auto"] and not f["duration"]["min"] <= d <= f["duration"]["max"]):
        p.append(f"duration {d!r} unsupported (integer {f['duration']['min']}-{f['duration']['max']} s or "
                 f"{f['duration']['auto']} for automatic)")
    frames = bool(inp.get("first_frame_url")) or bool(inp.get("last_frame_url"))
    refs = any(inp.get(k) for k in ("reference_image_urls", "reference_video_urls", "reference_audio_urls"))
    if inp.get("last_frame_url") and not inp.get("first_frame_url"):
        p.append("last_frame_url requires first_frame_url")
    if frames and refs:
        p.append("first/last-frame mode and multimodal references are mutually exclusive")
    if inp.get("omni_reference_task_type") and not refs:
        p.append("omni_reference_task_type is only allowed with reference arrays")
    for key in ("reference_image_urls", "reference_video_urls", "reference_audio_urls"):
        if len(inp.get(key) or []) > f[key]["max"]:
            p.append(f"{len(inp[key])} entries in {key}; maximum {f[key]['max']}")
    if inp.get("omni_reference_task_type") == "edit" and (inp.get("aspect_ratio") != "adaptive"
                                                         or inp.get("duration") != f["duration"]["auto"]
                                                         or not inp.get("reference_video_urls")):
        p.append("edit mode needs a reference video, adaptive aspect ratio and duration -1")
    if inp.get("draft") and inp.get("resolution") != "480p":
        p.append("draft mode allows only 480p")
    return p


def estimate_video_credits(reg, name, *, resolution, duration, ref_video_seconds=0.0, first_frame=False, today=None):
    """Conservative credit estimate, or (None, reason) when it cannot be established."""
    m = model(reg, name)
    pr = m.get("pricing")
    if not pr:
        return None, f"no documented pricing for {name}"
    ok, why = pricing_fresh(reg, today, pr)
    if not ok:
        return None, why
    f = m.get("fields", {}).get("duration", {})
    seconds = f.get("max", 30) if duration == f.get("auto", -1) else duration
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return None, "duration unknown"
    with_video = ref_video_seconds > 0
    table = pr["with_video_input" if with_video else "first_frame" if first_frame and "first_frame" in pr
               else "no_video_input"]
    if resolution not in table:
        return None, f"no documented price for {resolution}"
    billable = math.ceil(seconds) + (math.ceil(ref_video_seconds) if with_video else 0)
    credits = table[resolution] * billable
    usd = reg.get("credit_price", {})
    rate = usd.get("usd_per_credit_actual") or usd.get("usd_per_credit_approx")
    basis = (f"{table[resolution]} credits/s x {billable} billable s "
             f"({'with' if with_video else 'no'} reference video{' incl. ' + str(math.ceil(ref_video_seconds)) + ' s of reference' if with_video else ''}"
             f"{'; automatic duration reserved at the maximum ' + str(seconds) + ' s' if duration == f.get('auto') else ''})")
    return {"credits": round(float(credits), 6), "usd_estimate": round(credits * rate, 2) if rate else None,
            "usd_basis": "actual purchase price" if usd.get("usd_per_credit_actual") else "approximate list price",
            "basis": basis, "pricing_source": pr.get("source"), "pricing_verified_on": pr.get("verified_on")}, why


def estimate_music_credits(reg, name, *, today=None):
    m = model(reg, name)
    pr = m.get("pricing")
    if not pr or pr.get("per_request") is None:
        return None, f"no documented pricing for {name}"
    ok, why = pricing_fresh(reg, today, pr)
    if not ok:
        return None, why
    return {"credits": float(pr["per_request"]), "basis": f"{pr['per_request']} credits per request",
            "pricing_source": pr.get("source"), "pricing_verified_on": pr.get("verified_on")}, why


def estimate_image_credits(reg, name, *, resolution, count=1, today=None):
    m = model(reg, name)
    pr = m.get("pricing")
    if not pr:
        return None, f"no documented pricing for {name}"
    ok, why = pricing_fresh(reg, today, pr)
    if not ok:
        return None, why
    per = pr.get("per_image", {}).get(resolution)
    if per is None:
        return None, f"no documented price for {resolution}"
    return {"credits": float(per * count), "basis": f"{per} credits x {count} image(s) at {resolution}",
            "pricing_source": pr.get("source"), "pricing_verified_on": pr.get("verified_on")}, why


def estimate_upscale_credits(reg, name, *, seconds, resolution, today=None):
    m = model(reg, name)
    per = ((m.get("pricing") or {}).get("per_second") or {}).get(resolution)
    if per is None:
        return None, f"no documented price for {name} at {resolution}"
    ok, why = pricing_fresh(reg, today, m["pricing"])
    if not ok:
        return None, why
    billed = math.ceil(float(seconds))   # Revana's own quote rounds the clip up to a whole second (2026-12-22)
    return {"credits": float(per * billed), "basis": f"{per} credits/s x {billed} s at {resolution}",
            "pricing_source": m["pricing"].get("source"), "pricing_verified_on": m["pricing"].get("verified_on")}, why


__all__ = ["load", "model", "profile", "validate_video_input", "estimate_video_credits", "estimate_image_credits", "estimate_music_credits",
           "estimate_upscale_credits",
           "pricing_fresh", "PREFERRED_VIDEO_MODEL", "PREFERRED_IMAGE_MODEL", "RegistryError"]
