"""Nondestructive, OPT-IN audio mix plan (Phase 12 §6).

analyze() measures each approved segment (integrated loudness, true peak, loudness range, levels at the joins).
propose() suggests ONLY: a per-segment gain to bring segments closer to each other (bounded, never above the true-peak
ceiling) and a very short fade at a join that is already near-silent (click protection). It never replaces voices,
pitch-shifts, speeds up, synthesizes speech, adds music or ambience, or touches dialogue words. Nothing is applied
unless someone explicitly assembles a variant with the plan; that variant is a separate draft with before/after
measurements and still needs the owner's final approval. Separate audio layers do not exist in generated footage (one
mixed track), so no voice isolation is claimed.
"""

from pathlib import Path

from ..inspection import audio as audio_mod, media
from . import DeliveryError, load_profile
from .assemble import loudness
from .timeline import compile_timeline


def analyze(studio, project, *, profile=None):
    prof = profile or load_profile(studio.root)
    tl = compile_timeline(studio, project, profile=prof)
    if not tl["ready"]:
        raise DeliveryError("TIMELINE_NOT_READY", "approve every segment first")
    segs = []
    for it in tl["items"]:
        f = Path(studio.root) / it["file"]
        lo = loudness(f) if it["media"]["has_audio"] else {"integrated_lufs": None, "true_peak_dbtp": None,
                                                           "lra_lu": None}
        lv = audio_mod.windows_db(media.pcm_mono(f, 8000), 8000, 50) if it["media"]["has_audio"] else []
        segs.append({"segment": it["index"], **lo, "head_dbfs": max(lv[:2]) if lv else None,
                     "tail_dbfs": max(lv[-2:]) if lv else None})
    return {"project": project, "inputs_sha256": tl["inputs_sha256"], "segments": segs,
            "target": prof["review_loudness"], "method": "FFmpeg ebur128 (BS.1770) + 50 ms RMS windows; measured"}


def propose(analysis, *, profile):
    cfg = profile["audio_mix_plan"]
    ceiling = profile["review_loudness"]["true_peak_dbtp"]
    vals = [s["integrated_lufs"] for s in analysis["segments"] if s["integrated_lufs"] is not None]
    if not vals:
        return {"gains": [], "join_fades": [], "note": "no measurable audio"}
    ref = sorted(vals)[len(vals) // 2]                     # match to the median segment (not to a platform target)
    gains = []
    for s in analysis["segments"]:
        if s["integrated_lufs"] is None:
            continue
        dev = ref - s["integrated_lufs"]
        if abs(dev) <= cfg["match_tolerance_lu"]:
            continue
        g = max(-cfg["max_gain_down_db"], min(cfg["max_gain_up_db"], dev))
        if s["true_peak_dbtp"] is not None and g > 0:
            g = min(g, ceiling - s["true_peak_dbtp"])     # never push peaks past the ceiling
        if abs(g) >= 0.5:
            gains.append({"segment": s["segment"], "gain_db": round(g, 2),
                          "why": f"segment measures {s['integrated_lufs']} LUFS vs median {ref} LUFS"})
    fades = []
    segs = analysis["segments"]
    for a, b in zip(segs, segs[1:]):
        if a["tail_dbfs"] is not None and b["head_dbfs"] is not None and \
                max(a["tail_dbfs"], b["head_dbfs"]) < cfg["join_fade_only_below_dbfs"]:
            fades.append({"join_after": a["segment"], "ms": cfg["join_fade_ms"],
                          "why": "both sides of the join are near-silent: a 10 ms fade removes a possible click "
                                 "without touching any word"})
    return {"reference_lufs": ref, "gains": gains, "join_fades": fades, "opt_in": True,
            "never": ["voice replacement", "pitch shift", "speed change", "speech synthesis", "music",
                      "added ambience", "dialogue edits"]}


__all__ = ["analyze", "propose"]
