"""Deterministic audio inspection (item 7): presence, levels, clipping, silence, abrupt changes, discontinuities.

What is NOT measured here (no verified local capability): voice identity, speaker identity, emotion, delivery
quality, lip-sync and music/SFX appropriateness. Those are returned as `requires_human` checks, never as passes.
"""

import math
import re

from . import media
from .technical import CONFIRMED, INFO, PASS, SUSPICIOUS

SETTINGS = {"silence_noise_db": -50, "silence_min_seconds": 0.3, "window_ms": 50, "jump_db": 18.0,
            "jump_floor_db": -40.0, "clip_level": 32600, "clip_run": 3, "click_delta": 0.6, "long_pause_seconds": 1.5}

UNVERIFIABLE = ("voice_identity", "speaker_identity", "emotion_and_delivery", "lip_sync", "music_and_sfx_fit")


def _f(fid, check, status, **k):
    return {"id": fid, "check": check, "category": k.pop("category", "audio_sync"), "status": status,
            "severity": k.get("severity"), "start": k.get("start"), "end": k.get("end"),
            "measured": k.get("measured"), "expected": k.get("expected"), "note": k.get("note", "")}


def windows_db(samples, rate, ms):
    n = max(1, int(rate * ms / 1000))
    out = []
    for i in range(0, len(samples) - n + 1, n):
        chunk = samples[i:i + n]
        rms = math.sqrt(sum(x * x for x in chunk) / n) if n else 0
        out.append(20 * math.log10(rms / 32768) if rms > 0 else -120.0)
    return out


def inspect(path, *, dialogue_expected=False, ambience_expected=True, settings=None, info=None) -> dict:
    st = {**SETTINGS, **(settings or {})}
    info = info or media.probe(path)
    out, n = [], [0]

    def add(*a, **k):
        n[0] += 1
        out.append(_f(f"A{n[0]:03d}", *a, **k))

    if not info["has_audio"]:
        add("audio_present", CONFIRMED, severity="critical", measured="no audio stream", expected="audio")
        return {"findings": out, "silences": [], "settings": st, "speech_free_ratio": None}
    dur = info["duration"] or 0.0
    add("audio_format", INFO, measured=info["audio"])
    log = media.filter_log(path, af=f"silencedetect=noise={st['silence_noise_db']}dB:d={st['silence_min_seconds']},"
                                   "volumedetect,ebur128=peak=true")
    s_starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
    s_ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    silences = [[max(0.0, round(s, 3)), round(e, 3)] for s, e in zip(s_starts, s_ends + [dur] * (len(s_starts) - len(s_ends)))]
    silent = sum(e - s for s, e in silences)
    ratio = silent / dur if dur else 1.0
    if ratio >= 0.98:
        add("audio_has_content", CONFIRMED if (dialogue_expected or ambience_expected) else INFO,
            severity="major" if dialogue_expected else ("minor" if ambience_expected else None),
            measured=f"{ratio:.0%} silent below {st['silence_noise_db']} dB", expected="audible sound",
            note="silent track")
    else:
        add("audio_has_content", PASS, measured=f"{ratio:.0%} below {st['silence_noise_db']} dB")
    for s, e in silences:
        if e - s >= st["long_pause_seconds"] and ratio < 0.98:
            add("long_silence", SUSPICIOUS, severity="minor", start=s, end=e, measured=round(e - s, 3),
                note="a pause may be intentional; check against the plan's pauses")
    mx = re.findall(r"max_volume: (-?[\d.]+) dB", log)
    mean = re.findall(r"mean_volume: (-?[\d.]+) dB", log)
    integ = re.findall(r"I:\s+(-?[\d.]+) LUFS", log)
    tpk = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", log)
    add("loudness", INFO, measured={"max_volume_db": float(mx[-1]) if mx else None,
                                    "mean_volume_db": float(mean[-1]) if mean else None,
                                    "integrated_lufs": float(integ[-1]) if integ else None,
                                    "true_peak_dbfs": float(tpk[-1]) if tpk else None},
        note="no loudness target has been set by the owner; recorded for comparison across segments")
    rate = 8000
    pcm = media.pcm_mono(path, rate)
    clip_runs, run = [], 0
    clicks = []
    for i, x in enumerate(pcm):
        if abs(x) >= st["clip_level"]:
            run += 1
        else:
            if run >= st["clip_run"]:
                clip_runs.append(i / rate)
            run = 0
        if i and abs(x - pcm[i - 1]) > st["click_delta"] * 65536 / 2 and len(clicks) < 50:
            clicks.append(i / rate)
    if clip_runs:
        add("clipping", CONFIRMED, severity="major" if len(clip_runs) > 10 else "minor", start=clip_runs[0],
            end=clip_runs[-1], measured=f"{len(clip_runs)} clipped runs (>= {st['clip_run']} samples at full scale)")
    else:
        add("clipping", PASS, measured="no clipped sample runs")
    for t in clicks[:10]:
        add("discontinuity", SUSPICIOUS, severity="minor", start=round(t, 3), end=round(t + 0.01, 3),
            measured="very large sample-to-sample jump", note="possible click or splice discontinuity")
    db = windows_db(pcm, rate, st["window_ms"])
    step = st["window_ms"] / 1000
    jumps = [i for i in range(1, len(db)) if abs(db[i] - db[i - 1]) >= st["jump_db"]
             and min(db[i], db[i - 1]) > st["jump_floor_db"]]
    for i in jumps[:10]:
        add("abrupt_level_change", SUSPICIOUS, severity="minor", start=round((i - 1) * step, 3),
            end=round((i + 1) * step, 3), measured=f"{db[i - 1]:.1f} -> {db[i]:.1f} dBFS",
            note="abrupt change between adjacent 50 ms windows; may be a cut or a natural sound")
    for chk in UNVERIFIABLE:
        add(chk, "requires_human", category="voice_consistency" if chk in ("voice_identity", "speaker_identity",
                                                                             "emotion_and_delivery") else "audio_sync",
            note="no verified local capability; a person must listen (sampled frames cannot verify lip-sync)")
    return {"findings": out, "silences": silences, "settings": st, "speech_free_ratio": round(ratio, 3),
            "levels_db_50ms": [round(x, 1) for x in db]}


def level_at(levels, t, window_ms=50, span=0.1):
    step = window_ms / 1000
    a, b = int(max(0, t - span) / step), int((t + span) / step) + 1
    seg = levels[a:b]
    return max(seg) if seg else None


__all__ = ["inspect", "windows_db", "level_at", "UNVERIFIABLE"]
