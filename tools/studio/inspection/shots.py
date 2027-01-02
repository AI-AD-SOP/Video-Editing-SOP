"""Shot-boundary detection compared with the shot plan (item 5).

Detection is deterministic (FFmpeg `scdet` scene scores). Comparison with the plan finds missing or extra cuts, very
short shots and cuts inside a spoken word. A detected cut is a MEASUREMENT of a large visual change: it can also be a
fast camera move or a flash. Whether an unplanned cut, an order change or a transition is creatively acceptable is
judged by an AI or human reviewer from frames around the cut (review records), never assumed here.
Multi-shot 30-second generations are legitimate: one request may contain several planned shots.
"""

import re

from . import media
from .technical import INFO, PASS, SUSPICIOUS

SETTINGS = {"threshold": 8.0, "match_tolerance": 0.75, "min_shot_seconds": 0.4}


def detect(path, threshold=None):
    thr = threshold or SETTINGS["threshold"]
    log = media.filter_log(path, vf=f"scdet=threshold={thr}")
    cuts = [{"t": round(float(t), 3), "score": float(s)}
            for s, t in re.findall(r"lavfi\.scd\.score: ([\d.]+), lavfi\.scd\.time: ([\d.]+)", log)]
    return cuts


def planned_windows(plan, segment_index):
    seg = next(g for g in plan["segments"] if g["index"] == segment_index)
    shots = {s["shot_id"]: s for s in plan["shots"]}
    t, out = 0.0, []
    for sid in seg["shot_ids"]:
        s = shots[sid]
        d = float(s.get("timing", {}).get("estimated_seconds") or 0)
        rel = str(s.get("boundary", {}).get("camera_relationship", "")).lower()
        out.append({"shot_id": sid, "start": round(t, 3), "end": round(t + d, 3),
                    "cut_expected_before": bool(out) and "continuous" not in rel,
                    "lines": [ln.get("line_id") for ln in s.get("audio", {}).get("lines", [])]})
        t += d
    return out


def compare(cuts, windows, duration, *, words=None, settings=None):
    st = {**SETTINGS, **(settings or {})}
    tol = st["match_tolerance"]
    out, n = [], [0]

    def add(check, status, **k):
        n[0] += 1
        out.append({"id": f"S{n[0]:03d}", "check": check, "category": "shot_pacing", "status": status,
                    "severity": k.get("severity"), "start": k.get("start"), "end": k.get("end"),
                    "measured": k.get("measured"), "expected": k.get("expected"), "note": k.get("note", "")})

    planned = [{"t": w["start"], "to": w["shot_id"], "required": w["cut_expected_before"]} for w in windows[1:]]
    used = set()
    for p in planned:
        best = min((c for i, c in enumerate(cuts) if i not in used), key=lambda c: abs(c["t"] - p["t"]), default=None)
        if best is not None and abs(best["t"] - p["t"]) <= tol:
            used.add(cuts.index(best))
            add("planned_cut", PASS, start=best["t"], measured=f"cut at {best['t']} s (score {best['score']:.1f})",
                expected=f"cut into {p['to']} near {p['t']} s")
        elif p["required"]:
            add("missing_cut", SUSPICIOUS, severity="minor", start=p["t"], expected=f"cut into {p['to']} near {p['t']} s",
                measured="no scene change detected within tolerance",
                note="the planned shot may be missing, merged, or joined by a camera move; review frames")
    for i, c in enumerate(cuts):
        if i in used:
            continue
        add("unplanned_cut", SUSPICIOUS, severity="minor", start=c["t"], measured=f"score {c['score']:.1f}",
            note="unplanned camera change, flash or fast motion; an AI or human reviewer judges if it is motivated")
    edges = [0.0] + [c["t"] for c in cuts] + [duration]
    for a, b in zip(edges, edges[1:]):
        if 0 < b - a < st["min_shot_seconds"]:
            add("very_short_shot", SUSPICIOUS, severity="minor", start=a, end=b, measured=round(b - a, 3),
                note="flash frame or accidental cut")
    for c in cuts:
        for w in words or []:
            if w["start"] + 0.03 < c["t"] < w["end"] - 0.03:
                add("cut_inside_word", SUSPICIOUS, severity="minor", start=c["t"], measured=f"word '{w['word'].strip()}' "
                    f"{w['start']}-{w['end']} s", note="a cut in the middle of a spoken word can sound abrupt")
    add("detected_shots", INFO, measured=[{"start": round(a, 3), "end": round(b, 3)} for a, b in zip(edges, edges[1:])],
        note=f"{len(cuts)} cut(s) detected; planned {len(windows)} shot(s)")
    add("shot_order_and_motivation", "requires_ai_review", note="order, motivation and creative appropriateness of cuts "
        "are judged from frames around each cut (review record), not measured")
    return out


__all__ = ["detect", "planned_windows", "compare"]
