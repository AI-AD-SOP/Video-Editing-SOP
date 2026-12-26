"""Deterministic, frame-accurate timeline compiler (Phase 12 §3).

The order comes from the registered segment map (1..N); only VALIDLY APPROVED versions are used (accepted repairs
included, because a repair is a new approved version). For each segment it measures the exact decoded frame count and
presentation timestamps, the rational frame rate, variable-frame-rate behaviour and the exact audio sample count, then
maps source ranges to output frame / PTS / sample ranges with exact rational arithmetic. Nothing is encoded here: the
result is a dry-run preview and the input of the renderer. A final segment keeps its natural length; nothing is ever
padded, sped up or dropped to reach a nominal duration.
"""

import hashlib
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path

from ..inspection import dialogue, media
from . import DeliveryError, load_profile

BLOCKING = {"NO_SEGMENTS", "INDEX_GAP", "DUPLICATE_INDEX", "PLAN_MISMATCH", "NOT_APPROVED", "MEDIA_UNREADABLE",
            "NO_VIDEO", "WOULD_UPSCALE", "ASPECT_MISMATCH", "ORPHANED_DIALOGUE", "DUPLICATED_DIALOGUE",
            "DIALOGUE_ORDER", "AUDIO_OVERHANG", "ZERO_FRAMES"}


def _sha(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, default=str).encode()).hexdigest()


def _load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def sample_count(path, rate):
    """Exact number of decoded audio samples per channel at the stream's native rate (0 if no audio)."""
    from ..research.media import _tool
    import subprocess
    r = subprocess.run([_tool("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1",
                        "-ar", str(rate), "-f", "s16le", "-"], capture_output=True, timeout=600)
    return len(r.stdout) // 2 if r.returncode == 0 else 0


_CACHE = {}


def measure(path):
    """Exact media facts of one source file (memoized per process by path + size + modification time; approved files
    are read-only and their full SHA-256 is re-checked by the approval gate on every timeline compile)."""
    st = Path(path).stat()
    key = (str(Path(path).resolve()), st.st_size, st.st_mtime_ns)
    if key not in _CACHE:
        if len(_CACHE) > 256:
            _CACHE.clear()
        _CACHE[key] = _measure(path)
    return json.loads(json.dumps(_CACHE[key]))


def _measure(path):
    info = media.probe(path)
    if not info["has_video"]:
        raise DeliveryError("NO_VIDEO", f"{path} has no video stream")
    ft = media.frame_table(path)
    pts = [t for t, _ in ft]
    deltas = [b - a for a, b in zip(pts, pts[1:])]
    med = sorted(deltas)[len(deltas) // 2] if deltas else None
    irregular = [d for d in deltas if med and abs(d - med) > med * 0.5]
    rate = Fraction(info["video"]["r_frame_rate"] or "0/1")
    avg = Fraction(info["video"]["avg_frame_rate"] or "0/1") if info["video"]["avg_frame_rate"] not in (None, "0/0") \
        else Fraction(0)
    a = info["audio"]
    sr = (a or {}).get("sample_rate")
    samples = sample_count(path, sr) if sr else 0
    frames = len(ft)
    vdur = Fraction(frames) / rate if rate and frames else Fraction(0)
    return {"frames": frames, "r_frame_rate": str(rate), "avg_frame_rate": str(avg),
            "vfr": bool(irregular) or (avg and rate and abs(float(avg - rate)) / float(rate) > 0.02),
            "irregular_frame_intervals": len(irregular), "first_pts": pts[0] if pts else None,
            "video_seconds": float(vdur), "video_seconds_exact": str(vdur),
            "width": info["video"]["width"], "height": info["video"]["height"], "pix_fmt": info["video"]["pix_fmt"],
            "sar": info["video"]["sar"], "vcodec": info["video"]["codec"],
            "has_audio": info["has_audio"], "acodec": (a or {}).get("codec"), "sample_rate": sr,
            "channels": (a or {}).get("channels"), "audio_samples": samples,
            "audio_seconds": samples / sr if sr else 0.0,
            "frame_md5": [h for _, h in ft], "container_duration": info["duration"], "size_bytes": info["size_bytes"]}


def _geometry(items, prof):
    g = prof["geometry"]
    want = g["aspect"][0] / g["aspect"][1]
    sizes = Counter((m["width"], m["height"]) for m in items)
    problems = []
    cands = [(wh, n) for wh, n in sizes.items() if min(wh) == g["short_side"]]
    if not cands:
        small = min(min(wh) for wh in sizes)
        if small < g["short_side"]:
            problems.append({"code": "WOULD_UPSCALE", "detail": f"a segment is smaller than {g['short_side']}p; "
                             "upscaling is refused"})
        target = None
    else:
        target = max(cands, key=lambda x: x[1])[0]
    for (w, h) in sizes:
        if abs(w / h - want) / want > g["aspect_tolerance"]:
            problems.append({"code": "ASPECT_MISMATCH", "detail": f"{w}x{h} is not {g['aspect'][0]}:{g['aspect'][1]} "
                             "within tolerance; cropping/stretching needs an owner decision"})
        if min(w, h) < g["short_side"]:
            problems.append({"code": "WOULD_UPSCALE", "detail": f"{w}x{h} would have to be upscaled"})
    if target is None and not problems:
        w, h = max(sizes, key=lambda wh: sizes[wh])
        s = g["short_side"] / min(w, h)
        target = (int(round(w * s / 2) * 2), int(round(h * s / 2) * 2))
    return target, problems, len(sizes) > 1 or (target is not None and target not in sizes)


def compile_timeline(studio, project, *, profile=None):
    """Return the timeline (dict). Raises nothing for content problems: they are listed in `problems`."""
    prof = profile or load_profile(studio.root)
    pdir = Path(studio.root) / "projects" / project
    plan = _load(pdir / "plan" / "shot-plan.json")
    ledger = _load(pdir / "script" / "ledger.json") or {"lines": []}
    segs = studio.segments.list(project)
    problems, warnings, items = [], [], []
    if not segs:
        problems.append({"code": "NO_SEGMENTS", "detail": "no segments registered"})
    idx = [s.index for s in segs]
    if len(set(idx)) != len(idx):
        problems.append({"code": "DUPLICATE_INDEX", "detail": f"segment indices repeat: {idx}"})
    if sorted(set(idx)) != list(range(1, len(set(idx)) + 1)):
        problems.append({"code": "INDEX_GAP", "detail": f"segments must be 1..N without gaps: {idx}"})
    if plan and sorted(g["index"] for g in plan["segments"]) != sorted(idx):
        problems.append({"code": "PLAN_MISMATCH", "detail": "the approved plan's segment map differs from the "
                         "registered segments"})
    for s in sorted(segs, key=lambda x: x.index):
        ok, why = studio.segments.approval_status(project, s.index)
        if not ok:
            problems.append({"code": "NOT_APPROVED", "segment": s.index, "detail": why})
            continue
        ver = studio.segments.version(s, s.approved_version)
        path = studio.segments.abs_path(ver["file_path"])
        try:
            m = measure(path)
        except (media.InspectionError, DeliveryError) as e:
            problems.append({"code": "MEDIA_UNREADABLE" if e.code != "NO_VIDEO" else "NO_VIDEO", "segment": s.index,
                             "detail": str(e)})
            continue
        if not m["frames"]:
            problems.append({"code": "ZERO_FRAMES", "segment": s.index, "detail": "no decodable frames"})
            continue
        edit = studio.conn.execute("SELECT uid, operation FROM media_edits WHERE output_sha256=? ORDER BY id DESC "
                                   "LIMIT 1", (s.approved_hash,)).fetchone()
        lines = []
        if plan:
            try:
                lines, conf = dialogue.expected_lines(plan, ledger, s.index)
                warnings += [{"code": "PLAN_TEXT_CONFLICT", "segment": s.index, "detail": c} for c in conf]
            except StopIteration:
                problems.append({"code": "PLAN_MISMATCH", "segment": s.index, "detail": "segment missing from plan"})
        items.append({"index": s.index, "version": s.approved_version, "sha256": s.approved_hash,
                      "file": str(Path(ver["file_path"])), "provenance": {"edit": dict(edit) if edit else None,
                                                                         "kind": "repaired" if edit else "generated"},
                      "lines": [{"line_id": ln["line_id"], "speaker": ln["speaker"]} for ln in lines],
                      "line_texts": [ln["text"] for ln in lines], "media": m})
    # ---- dialogue accounting: every spoken ledger line exactly once, in script order
    spoken = [ln["line_id"] for ln in sorted(ledger["lines"], key=lambda x: x.get("order", 0))
              if ln.get("kind") in ("spoken", "narration", "dialogue", "voiceover")]
    placed = [ln["line_id"] for it in items for ln in it["lines"]]
    if not problems:
        missing = [x for x in spoken if x not in placed]
        dup = [x for x, n in Counter(placed).items() if n > 1]
        if missing:
            problems.append({"code": "ORPHANED_DIALOGUE", "detail": f"scripted lines in no segment: {missing}"})
        if dup:
            problems.append({"code": "DUPLICATED_DIALOGUE", "detail": f"lines placed twice: {dup}"})
        if [x for x in placed if x in spoken] != [x for x in spoken if x in placed]:
            problems.append({"code": "DIALOGUE_ORDER", "detail": "segment order would change the script order"})
    # ---- delivery format decisions
    target_fps = None
    geometry, geo_problems, scale = (None, [], False)
    if items:
        geometry, geo_problems, scale = _geometry([it["media"] for it in items], prof)
        problems += geo_problems
        rates = {it["media"]["r_frame_rate"] for it in items}
        vfr = [it["index"] for it in items if it["media"]["vfr"]]
        if len(rates) == 1 and not vfr:
            target_fps = Fraction(next(iter(rates)))
            fps_note = "kept the shared constant source rate"
        else:
            target_fps = Fraction(prof["frame_rate"]["fallback_fps"])
            fps_note = (f"NORMALIZED to {target_fps} fps (mixed rates {sorted(rates)}"
                        + (f", variable-rate segments {vfr}" if vfr else "") + "): frames are duplicated or dropped by "
                        "the fps filter; counts are reported per segment")
            warnings.append({"code": "FPS_NORMALIZED", "detail": fps_note})
    else:
        fps_note = None
    # ---- output ranges (exact rational)
    sr_out = prof["audio"]["sample_rate"]
    t, f_out, s_out = Fraction(0), 0, 0
    for it in items:
        m = it["media"]
        src_rate = Fraction(m["r_frame_rate"])
        vdur = Fraction(m["frames"]) / src_rate
        out_frames = m["frames"] if target_fps == src_rate else int(round(vdur * target_fps))
        odur = Fraction(out_frames) / target_fps
        osamples = int(round(odur * sr_out))
        av = (m["audio_seconds"] - float(vdur)) if m["has_audio"] else None
        it["out"] = {"start_frame": f_out, "end_frame": f_out + out_frames, "frames": out_frames,
                     "start_pts": str(t), "end_pts": str(t + odur), "start_seconds": float(t),
                     "end_seconds": float(t + odur), "start_sample": s_out, "end_sample": s_out + osamples}
        it["av_length_delta_seconds"] = None if av is None else round(av, 4)
        if av is not None and av > prof["max_av_length_delta_seconds"]:
            problems.append({"code": "AUDIO_OVERHANG", "segment": it["index"],
                             "detail": f"audio runs {av:.3f} s past the last video frame; trimming could cut words"})
        elif av is not None and abs(av) > 2 / float(src_rate):
            warnings.append({"code": "AV_LENGTH_DELTA", "segment": it["index"],
                             "detail": f"audio/video lengths differ by {av:+.3f} s; audio is padded with silence or "
                                       "trimmed at the end of the segment (listen at this join)"})
        if not m["has_audio"]:
            warnings.append({"code": "NO_AUDIO", "segment": it["index"],
                             "detail": "segment has no audio: silence is used (no sound is invented)"})
        t, f_out, s_out = t + odur, f_out + out_frames, s_out + osamples
    joins = []
    for a, b in zip(items, items[1:]):
        joins.append({"after_segment": a["index"], "before_segment": b["index"], "t": a["out"]["end_seconds"],
                      "frame": a["out"]["end_frame"], "intended": _intended_cut(plan, a["index"], b["index"])})
    tl = {"schema_version": 1, "project": project, "profile_id": prof["profile_id"], "items": items, "joins": joins,
          "problems": problems, "warnings": warnings, "ready": not problems and bool(items),
          "delivery": {"fps": str(target_fps) if target_fps else None, "fps_note": fps_note,
                       "geometry": list(geometry) if geometry else None, "scaling": scale,
                       "sample_rate": sr_out, "total_frames": f_out, "duration_seconds": float(t),
                       "duration_exact": str(t)},
          "script": {"ledger_sha256": _sha(ledger), "spoken_lines": spoken},
          "plan_sha256": _sha(plan) if plan else None}
    tl["inputs_sha256"] = inputs_fingerprint(tl, prof)
    return tl


def _intended_cut(plan, a, b):
    if not plan:
        return {"kind": None, "continuous": None}
    sa = next((g for g in plan["segments"] if g["index"] == a), None)
    sb = next((g for g in plan["segments"] if g["index"] == b), None)
    if not sa or not sb:
        return {"kind": None, "continuous": None}
    tr = next((x for x in plan.get("transitions", []) if x.get("from_shot") == sa["shot_ids"][-1]
               and x.get("to_shot") == sb["shot_ids"][0]), None)
    if not tr:
        return {"kind": None, "continuous": None}
    cont = not tr.get("story_time_advances") and not tr.get("location_changes")
    return {"kind": tr.get("kind"), "continuous": cont, "must_match": tr.get("must_match", []),
            "contract": f"{tr.get('from_shot')}->{tr.get('to_shot')}"}


def inputs_fingerprint(tl, prof):
    """Everything an export depends on. Any change (approval, version, bytes, script, plan, profile) changes it."""
    return _sha({"project": tl["project"], "profile": prof, "ledger": tl["script"]["ledger_sha256"],
                 "plan": tl["plan_sha256"], "segments": [(it["index"], it["version"], it["sha256"]) for it in tl["items"]],
                 "problems": [p["code"] for p in tl["problems"]]})


def preview_text(tl):
    """Human-readable dry run (no encoding)."""
    d = tl["delivery"]
    out = [f"Timeline for {tl['project']} — {'READY' if tl['ready'] else 'NOT READY'}",
           f"Delivery: {d['geometry'] and 'x'.join(map(str, d['geometry']))} @ {d['fps']} fps, "
           f"{d['total_frames']} frames, {d['duration_seconds']:.3f} s ({d['duration_exact']} s exact)"]
    for it in tl["items"]:
        o, m = it["out"], it["media"]
        out.append(f"  SEG{it['index']:02d} v{it['version']} ({it['provenance']['kind']}) {m['width']}x{m['height']} "
                   f"{m['r_frame_rate']} fps {m['frames']} frames -> out frames {o['start_frame']}-{o['end_frame']} "
                   f"[{o['start_seconds']:.3f}-{o['end_seconds']:.3f} s], audio delta "
                   f"{it['av_length_delta_seconds']}, lines {[x['line_id'] for x in it['lines']]}")
    for j in tl["joins"]:
        out.append(f"  join SEG{j['after_segment']:02d}|SEG{j['before_segment']:02d} at {j['t']:.3f} s: intended "
                   f"{j['intended'].get('kind')} (continuous action expected: {j['intended'].get('continuous')})")
    out += [f"  PROBLEM {p['code']}: {p['detail']}" for p in tl["problems"]]
    out += [f"  note {w['code']}: {w['detail']}" for w in tl["warnings"]]
    return "\n".join(out)


__all__ = ["compile_timeline", "preview_text", "measure", "inputs_fingerprint", "BLOCKING"]
