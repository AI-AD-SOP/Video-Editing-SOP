"""Deterministic technical inspection of one media file (item 3).

Every finding is a measurement with a timestamp range. A finding is one of:
    pass               the measured property meets the expectation
    confirmed_defect   a measurement that is wrong whatever the creative intent (decode error, wrong resolution,
                       missing audio stream, whole clip black ...)
    suspicious         a measurement that MAY be a defect but may be intentional (a black interval, a hold, a
                       pause): it needs AI or human review before it is treated as a defect
    info               recorded for reference (codecs, loudness ...)
"""

import math
import re

from . import media

PASS, CONFIRMED, SUSPICIOUS, INFO = "pass", "confirmed_defect", "suspicious", "info"

DEFAULT_EXPECT = {"short_side": 480, "aspect": "9:16", "aspect_tolerance": 0.01, "duration": None,
                  "duration_tolerance": 0.25, "audio_expected": True, "video_codec": "h264", "audio_codec": "aac"}

SETTINGS = {"black_min_seconds": 0.04, "black_pixel_threshold": 0.10, "freeze_noise_db": -60, "freeze_min_seconds": 0.5,
            "duplicate_run_frames": 3, "timestamp_gap_factor": 1.5}


def _f(fid, check, status, *, severity=None, start=None, end=None, measured=None, expected=None, note=""):
    return {"id": fid, "check": check, "category": "technical_properties", "status": status, "severity": severity,
            "start": None if start is None else round(start, 3), "end": None if end is None else round(end, 3),
            "measured": measured, "expected": expected, "note": note}


def expectations_from_project(settings: dict, planned_seconds=None) -> dict:
    e = dict(DEFAULT_EXPECT)
    res = str(settings.get("resolution", "480p")).lower()
    if res.endswith("p") and res[:-1].isdigit():
        e["short_side"] = int(res[:-1])
    e["aspect"] = settings.get("aspect_ratio", "9:16")
    if planned_seconds:
        e["duration"] = float(math.ceil(float(planned_seconds) - 1e-9))   # provider takes whole seconds (rounded up)
    return e


def intervals(log, start_key, end_key):
    s = [float(x) for x in re.findall(start_key + r"[:=]\s*([\d.]+)", log)]
    e = [float(x) for x in re.findall(end_key + r"[:=]\s*([\d.]+)", log)]
    return list(zip(s, e + [None] * (len(s) - len(e))))


def inspect(path, expect=None, settings=None) -> dict:
    expect = {**DEFAULT_EXPECT, **(expect or {})}
    st = {**SETTINGS, **(settings or {})}
    out, n = [], [0]

    def add(*a, **k):
        n[0] += 1
        out.append(_f(f"T{n[0]:03d}", *a, **k))

    try:
        info = media.probe(path)
    except media.InspectionError as e:
        add("readable", CONFIRMED, severity="critical", measured=str(e), expected="a readable media file",
            note="ffprobe cannot read the file")
        return {"info": None, "findings": out, "frames": 0, "settings": st, "expect": expect}
    dec = media.decode_check(path)
    add("decode_integrity", PASS if dec["ok"] else CONFIRMED, severity=None if dec["ok"] else "critical",
        measured=dec["errors"][:5] or "no decoder errors", expected="every frame and sample decodes")
    if not info["has_video"]:
        add("video_stream", CONFIRMED, severity="critical", measured="no video stream", expected="one video stream")
        return {"info": info, "findings": out, "frames": 0, "settings": st, "expect": expect}
    v, dur = info["video"], info["duration"] or 0.0
    w, h = v["width"] or 0, v["height"] or 0
    short = min(w, h)
    ratio = (w / h) if h else 0
    if not expect.get("short_side"):   # reference analysis: measure only, no project expectations
        add("resolution", INFO, measured=f"{w}x{h}")
        add("aspect_ratio", INFO, measured=f"{ratio:.4f}")
    else:
        add("resolution", PASS if short == expect["short_side"] else CONFIRMED,
            severity=None if short == expect["short_side"] else "major", measured=f"{w}x{h}",
            expected=f"{expect['short_side']}p (short side)", note="resolution is never upgraded to hide quality problems")
        aw, ah = (int(x) for x in str(expect["aspect"]).split(":"))
        ok = h and abs(ratio - aw / ah) <= expect["aspect_tolerance"] * (aw / ah)
        add("aspect_ratio", PASS if ok else CONFIRMED, severity=None if ok else "major", measured=f"{ratio:.4f}",
            expected=f"{expect['aspect']} ({aw / ah:.4f})")
    if expect.get("duration"):
        d_ok = abs(dur - expect["duration"]) <= expect["duration_tolerance"]
        add("duration", PASS if d_ok else CONFIRMED, severity=None if d_ok else "major", measured=round(dur, 3),
            expected=f"{expect['duration']} s (+/- {expect['duration_tolerance']})",
            note="never padded or cut to hit a duration")
    else:
        add("duration", INFO, measured=round(dur, 3), note="no planned duration supplied")
    add("frame_rate", INFO, measured=v["fps"], note=f"r_frame_rate {v['r_frame_rate']}, avg {v['avg_frame_rate']}")
    add("codecs", PASS if v["codec"] == expect["video_codec"] else SUSPICIOUS,
        severity=None if v["codec"] == expect["video_codec"] else "minor",
        measured={"video": v["codec"], "pix_fmt": v["pix_fmt"], "audio": (info["audio"] or {}).get("codec"),
                  "container": info["container"]}, expected={"video": expect["video_codec"], "audio": expect["audio_codec"]})
    if expect["audio_expected"]:
        add("audio_stream", PASS if info["has_audio"] else CONFIRMED, severity=None if info["has_audio"] else "critical",
            measured=info["audio"] or "no audio stream", expected="an audio stream (generate_audio is on)")
    if info["has_audio"] and info["audio"].get("duration") and v.get("duration"):
        gap = abs(info["audio"]["duration"] - v["duration"])
        add("av_duration_match", PASS if gap <= 0.1 else SUSPICIOUS, severity=None if gap <= 0.1 else "minor",
            measured=round(gap, 3), expected="audio and video stream durations within 0.1 s")

    # ---- frame-level measurements
    rows = media.frame_table(path)
    fps = v["fps"] or 24.0
    if rows:
        add("frame_count", INFO, measured=len(rows), note="decoded video frames (framemd5)")
        bad, gaps = [], []
        for (t0, _), (t1, _) in zip(rows, rows[1:]):
            if t1 <= t0:
                bad.append(t1)
            elif t1 - t0 > st["timestamp_gap_factor"] / fps:
                gaps.append((t0, t1))
        if bad:
            add("timestamps_monotonic", CONFIRMED, severity="major", start=bad[0], measured=f"{len(bad)} non-increasing")
        else:
            add("timestamps_monotonic", PASS, measured="strictly increasing")
        for t0, t1 in gaps[:20]:
            add("timestamp_gap", SUSPICIOUS, severity="minor", start=t0, end=t1, measured=round(t1 - t0, 3),
                expected=f"about {1 / fps:.3f} s per frame", note="possible dropped frames")
        run_start, run_len = 0, 1
        dup_runs = []
        for i in range(1, len(rows) + 1):
            if i < len(rows) and rows[i][1] == rows[i - 1][1]:
                run_len += 1
                continue
            if run_len >= st["duplicate_run_frames"]:
                dup_runs.append((rows[run_start][0], rows[i - 1][0], run_len))
            run_start, run_len = i, 1
        singles = sum(1 for a, b in zip(rows, rows[1:]) if a[1] == b[1])
        add("duplicate_frames", INFO, measured={"identical_consecutive_pairs": singles, "runs": len(dup_runs)})
        for s, e, k in dup_runs:
            add("duplicate_frame_run", SUSPICIOUS, severity="minor", start=s, end=e + 1 / fps, measured=f"{k} identical frames",
                note="stutter or a deliberate hold; review")
    vf = (f"blackdetect=d={st['black_min_seconds']}:pix_th={st['black_pixel_threshold']},"
          f"freezedetect=n={st['freeze_noise_db']}dB:d={st['freeze_min_seconds']}")
    log = media.filter_log(path, vf=vf)
    for s, e in intervals(log, "black_start", "black_end"):
        e = e if e is not None else dur
        whole = s <= 0.05 and e >= dur - 0.1
        edge = (s <= 0.05 or e >= dur - 0.05) and (e - s) <= 0.25
        add("black_frames", CONFIRMED if whole else (INFO if edge else SUSPICIOUS),
            severity="critical" if whole else (None if edge else ("major" if e - s > 0.5 else "minor")),
            start=s, end=e, measured=round(e - s, 3),
            note="whole clip black" if whole else ("short black at an edge (fade?)" if edge else
                                                   "black interval: a defect unless planned (fade, cut to black)"))
    for s, e in intervals(log, "freeze_start", "freeze_end"):
        e = e if e is not None else dur
        whole = s <= 0.1 and e >= dur - 0.1
        add("frozen_frames", CONFIRMED if whole else SUSPICIOUS, severity="critical" if whole else
            ("major" if e - s > 1.5 else "minor"), start=s, end=e, measured=round(e - s, 3),
            note="no motion for the whole clip" if whole else
            "near-identical frames: an intentional static hold is not a defect; review against the plan")
    return {"info": info, "findings": out, "frames": len(rows), "settings": st, "expect": expect}


__all__ = ["inspect", "expectations_from_project", "PASS", "CONFIRMED", "SUSPICIOUS", "INFO", "DEFAULT_EXPECT"]
