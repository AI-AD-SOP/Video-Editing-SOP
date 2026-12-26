"""Precise local footage replacement and repair-boundary inspection (item 19). Local FFmpeg only.

splice()   original[0, a) + replacement[in, in + (b - a)) + original[b, end) -> a NEW file (originals untouched)
trim_edges() / gain() / av_shift() / conform()   non-generative technical edits (repair levels 1-2)
inspect_boundary()   measures one join: visual similarity across the cut vs. normal frame-to-frame change nearby,
                     audio level jump, and whether a spoken word is cut. A repair that fixes a defect but creates an
                     awkward join is not a success: the result says so and suggests widening the interval.

Cut points are snapped to the original's frame grid. The replacement is conformed to the original's resolution,
frame rate, pixel format, sample rate and channel layout (never upscaled from a smaller source: that is refused).
The whole output is re-encoded once at high quality (x264 CRF 16, AAC 192k) so joins are frame accurate; unaffected
footage is verified afterwards against the original (SSIM), and the measured value is recorded.
"""

import json
import math
import re
from pathlib import Path

from .. import db
from . import media

ENCODE = ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
          "-movflags", "+faststart"]


def _new(out):
    out = Path(out)
    if out.exists():
        raise media.InspectionError("EXISTS", f"{out} exists; outputs never overwrite anything")
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def _snap(t, fps):
    return round(round(t * fps) / fps, 6)


def _spec(info):
    v, a = info["video"], info["audio"]
    return {"w": v["width"], "h": v["height"], "fps": v["fps"], "pix": v["pix_fmt"] or "yuv420p",
            "sr": (a or {}).get("sample_rate"), "ch": (a or {}).get("channel_layout") or "stereo", "audio": bool(a)}


def splice(original, replacement, out, *, start, end, replacement_in=0.0, replacement_len=None, keep_sound=False):
    original, replacement = Path(original), Path(replacement)
    out = _new(out)
    oi, ri = media.probe(original), media.probe(replacement)
    s = _spec(oi)
    fps = s["fps"] or 24.0
    a, b = _snap(start, fps), _snap(end, fps)
    dur = oi["video"]["duration"] or oi["duration"]
    if not 0 <= a < b <= dur + 1e-3:
        raise media.InspectionError("BAD_INTERVAL", f"interval {a}-{b} is outside the footage (0-{dur})")
    need = b - a
    rv = ri["video"]
    if rv is None:
        raise media.InspectionError("NOT_A_VIDEO", "replacement has no video")
    if min(rv["width"], rv["height"]) < min(s["w"], s["h"]):
        raise media.InspectionError("WOULD_UPSCALE", "the replacement is smaller than the original; upscaling is refused")
    if abs(rv["width"] / rv["height"] - s["w"] / s["h"]) > 0.01:
        raise media.InspectionError("ASPECT_MISMATCH", "the replacement has a different aspect ratio")
    if b >= dur - 1e-3:
        # the repair reaches the END of the segment: nothing follows, so keep the whole generated tail instead of
        # trimming it (trimming cut off a final held look in Robert SEG01; the owner allows segments to end naturally)
        # The planner sizes an end-of-segment repair from the shots' planned length, which can be SHORTER than the old
        # interval (Robert SEG07 RP-000129: 14 s generated for a 14.42 s tail) - the segment then simply ends earlier;
        # nothing is padded or stretched.
        rem = min((rv.get("duration") or ri["duration"] or 0), (ri.get("audio") or {}).get("duration") or 1e9)
        need = rem - replacement_in
        if (keep_sound or not ri["audio"]) and s["audio"]:
            need = min(need, b - a)   # picture only: the original sound fixes the length (an edit clip runs on past it)
        if need <= 0:
            raise media.InspectionError("REPLACEMENT_TOO_SHORT", "the replacement has no footage after its in point")
    if replacement_len is not None and b < dur - 1e-3:
        # a wordless shot may run on in its own generated footage until its action ends (Reunion SEG01 RP-000421: the
        # swish fell 0.4 s past the slot); the segment grows, nothing is padded
        if replacement_len < need - 1e-3:
            raise media.InspectionError("BAD_LENGTH", "replacement_len may only lengthen the slot")
        need = replacement_len
    if (ri["duration"] or 0) + 1e-3 < replacement_in + need:
        raise media.InspectionError("REPLACEMENT_TOO_SHORT", f"replacement has {ri['duration']:.3f}s; need "
                                    f"{replacement_in + need:.3f}s from {replacement_in:.3f}s")
    conform_v = f"scale={s['w']}:{s['h']}:flags=lanczos,setsar=1,fps={fps},format={s['pix']}"
    conform_a = f"aresample={s['sr'] or 48000},aformat=channel_layouts={s['ch']}"
    parts, labels, ins = [], [], ["-i", str(original), "-i", str(replacement)]
    n_in = 2

    def audio_of(idx, has, t0, t1, tag):
        nonlocal n_in
        if has:
            return f"[{idx}:a]atrim={t0}:{t1},asetpts=PTS-STARTPTS,{conform_a}[{tag}]"
        ins.extend(["-f", "lavfi", "-t", f"{t1 - t0:.6f}", "-i", f"anullsrc=r={s['sr'] or 48000}:cl={s['ch']}"])
        n_in += 1
        return f"[{n_in - 1}:a]anull[{tag}]"

    if a > 0:
        parts.append(f"[0:v]trim=0:{a},setpts=PTS-STARTPTS,{conform_v}[v0]")
        parts.append(audio_of(0, s["audio"], 0, a, "a0"))
        labels.append("[v0][a0]")
    parts.append(f"[1:v]trim={replacement_in}:{replacement_in + need},setpts=PTS-STARTPTS,{conform_v}[v1]")
    if (keep_sound or not ri["audio"]) and s["audio"]:
        # a picture-only replacement (Revana edit mode returns no audio) keeps the original sound, never silence
        # (Reunion SEG01 RP-000416: a 1.8 s dropout at the crowd shot); keep_sound: Muse returns a sound track even then
        # (pool ad SEG12 v2 lost its narration)
        parts.append(audio_of(0, True, a, a + need, "a1"))
    else:
        parts.append(audio_of(1, bool(ri["audio"]), replacement_in, replacement_in + need, "a1"))
    labels.append("[v1][a1]")
    if b < dur - 1e-3:
        parts.append(f"[0:v]trim={b},setpts=PTS-STARTPTS,{conform_v}[v2]")
        parts.append(audio_of(0, s["audio"], b, oi["audio"]["duration"] if s["audio"] else dur, "a2"))
        labels.append("[v2][a2]")
    fc = ";".join(parts) + ";" + "".join(labels) + f"concat=n={len(labels)}:v=1:a=1[v][a]"
    args = [*ins, "-filter_complex", fc, "-map", "[v]", "-map", "[a]", *ENCODE, str(out)]
    before = (media.sha256(original), media.sha256(replacement))
    media.ffmpeg("-v", "error", *args)
    if (media.sha256(original), media.sha256(replacement)) != before:
        raise media.InspectionError("SOURCE_CHANGED", "a source changed during the edit")
    oo = media.probe(out)
    report = {"operation": "splice", "interval": [a, b], "replacement_in": replacement_in, "fps": fps,
              "original_duration": dur, "output_duration": oo["video"]["duration"] or oo["duration"],
              "duration_change": round((oo["video"]["duration"] or 0) - (oi["video"]["duration"] or 0), 4),
              "output": {"w": oo["video"]["width"], "h": oo["video"]["height"], "fps": oo["video"]["fps"],
                         "audio": oo["audio"]}, "ffmpeg_filter": fc}
    report["av_sync_gap"] = round(abs((oo["audio"] or {}).get("duration", 0) - (oo["video"]["duration"] or 0)), 4)
    report["preserved"] = preserved_similarity(original, out, [(0, a), (b, dur)])
    return out, report, args


def preserved_similarity(original, edited, spans, max_span=6.0):
    """SSIM between original and edited footage over spans that should be unchanged (measured, not assumed)."""
    out = []
    for s, e in spans:
        if e - s < 0.1:
            continue
        e2 = min(e, s + max_span)
        log = media.ffmpeg("-v", "info", "-nostats", "-ss", f"{s}", "-t", f"{e2 - s}", "-i", str(original), "-ss", f"{s}",
                           "-t", f"{e2 - s}", "-i", str(edited), "-lavfi", "[0:v][1:v]ssim", "-f", "null", "-",
                           check=False).stderr or ""
        import re
        m = re.findall(r"All:([\d.]+)", log)
        out.append({"span": [round(s, 3), round(e2, 3)], "ssim": float(m[-1]) if m else None})
    return out


def match_duration(video, out, *, seconds, fps):
    """Stretch a picture-only clip evenly to `seconds` (Revana edit mode returns 89 frames for a 96-frame reference: the
    motion plays ~8% fast and its cuts land early; Reunion SEG01 RP-000415..419). Frames are repeated, never invented."""
    d = media.probe(video)["video"]["duration"]
    out = _new(out)
    media.ffmpeg("-v", "error", "-i", str(video), "-vf", f"setpts=PTS*{seconds / d:.6f},fps={fps}", "-t", f"{seconds:.3f}",
                 "-an", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(out))
    return out


def _frame_png(video, n, out):
    """Exact frame by index (time-based seeking can land on the neighbouring frame)."""
    media.ffmpeg("-v", "error", "-reinit_filter", "0", "-i", str(video), "-vf", "select='eq(n\\," + str(max(0, n)) + ")'", "-fps_mode", "passthrough",
                 "-frames:v", "1", "-update", "1", str(out))
    return out


def ssim_images(a, b):
    import re
    log = media.ffmpeg("-v", "info", "-nostats", "-i", str(a), "-i", str(b), "-lavfi", "[0:v][1:v]ssim", "-f", "null",
                       "-", check=False).stderr or ""
    m = re.findall(r"All:([\d.]+)", log)
    return float(m[-1]) if m else None


def inspect_boundary(video, t, work_dir, *, cut_expected=False, words=None, levels=None, window_ms=50):
    """Measure one join at time t. status: natural | suspicious | discontinuous."""
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    info = media.probe(video)
    fps = info["video"]["fps"] or 24.0
    tag = f"{t:08.3f}"
    pre2, pre, post, post2 = (work / f"b{tag}_{k}.png" for k in ("pre2", "pre", "post", "post2"))
    n = int(round(t * fps))
    for p, k in ((pre2, n - 2), (pre, n - 1), (post, n), (post2, n + 1)):
        if not p.exists():
            _frame_png(video, k, p)
    across = ssim_images(pre, post)
    base = [x for x in (ssim_images(pre2, pre), ssim_images(post, post2)) if x is not None]
    baseline = min(base) if base else None
    reasons, status = [], "natural"
    if across is not None and baseline is not None and not cut_expected:
        if across < baseline - 0.25 and across < 0.6:
            status = "discontinuous"
            reasons.append(f"visual jump across the join (SSIM {across:.2f} vs {baseline:.2f} nearby)")
        elif across < baseline - 0.12:
            status = "suspicious"
            reasons.append(f"visible change across the join (SSIM {across:.2f} vs {baseline:.2f} nearby)")
    if levels:
        from .audio import windows_db
        step = window_ms / 1000
        i = int(t / step)
        if 1 <= i < len(levels) - 1:
            jump = abs(levels[i + 1] - levels[i - 1])
            if jump >= 15 and max(levels[i - 1], levels[i + 1]) > -40:
                status = "suspicious" if status == "natural" else status
                reasons.append(f"audio level jumps {jump:.0f} dB at the join")
    quiet = None
    if levels:
        k = int(t / (window_ms / 1000))
        near = levels[max(0, k - 1):k + 2]
        quiet = bool(near) and max(near) < -40
    for w in words or []:
        if w["start"] + 0.03 < t < w["end"] - 0.03:
            if quiet:      # the measured audio at the join is near-silent: no word can be cut there
                reasons.append(f"word '{w['word'].strip()}' timestamp touches the join, but the audio at the join "
                               "measures near-silent (word timestamps are estimates); ignored")
                continue
            deep = (t - w["start"]) > 0.15 and (w["end"] - t) > 0.15
            status = "discontinuous" if deep else ("suspicious" if status == "natural" else status)
            reasons.append(f"the join {'cuts through' if deep else 'may touch'} the spoken word '{w['word'].strip()}'"
                           + ("" if deep else " (within timestamp uncertainty; listen)"))
    return {"t": round(t, 3), "status": status, "ssim_across": across, "ssim_nearby_min": baseline,
            "cut_expected": cut_expected, "reasons": reasons, "frames": [str(p.name) for p in (pre, post)],
            "method": "deterministic measurement of 4 frames around the join + audio levels; not continuous viewing"}


# ---------------------------------------------------------------- non-generative technical edits (levels 1-2)
def trim_edges(original, out, *, start=0.0, end=None):
    info = media.probe(original)
    end = end or info["duration"]
    out = _new(out)
    media.ffmpeg("-v", "error", "-i", str(original), "-ss", f"{start}", "-to", f"{end}", *ENCODE, str(out))
    return out, {"operation": "trim_edges", "kept": [start, end]}, ["trim", start, end]


def gain(original, out, *, db_change):
    if db_change > 0:
        raise media.InspectionError("NO_BOOST", "local gain only lowers levels (raising can clip); ask the owner")
    out = _new(out)
    media.ffmpeg("-v", "error", "-i", str(original), "-c:v", "copy", "-af", f"volume={db_change}dB", "-c:a", "aac",
                 "-b:a", "192k", str(out))
    return out, {"operation": "gain", "db": db_change}, ["volume", db_change]


def join_level_ramp(original, out, *, join, until, probe_s=0.5):
    """Smooth a background-level jump at a join: measure the bed just before and just after `join`, then LOWER the
    louder side's first stretch and ramp it back to its own level by `until` (a silent stretch: the caller verifies no
    words). Never boosts; video is copied untouched."""
    from . import audio
    rate = 8000
    levels = audio.windows_db(media.pcm_mono(original, rate), rate, 50)

    def bed(t0, t1, q=0.5):
        vals = sorted(db for i, db in enumerate(levels) if t0 <= i * 0.05 < t1)
        return vals[min(len(vals) - 1, int(len(vals) * q))] if vals else None

    # before: the bed level; after: the LOUD part right after the join (a level step or a short burst at the cut)
    before, after = bed(join - probe_s, join), bed(join, join + 0.3, q=0.9)
    if before is None or after is None or until <= join:
        raise media.InspectionError("NO_MEASUREMENT", "cannot measure the levels around the join")
    jump = after - before
    if jump <= 3:
        raise media.InspectionError("NOTHING_TO_FIX", f"the level rises only {jump:.1f} dB at the join")
    span = until - join
    start = max(0.0, join - 0.025)   # audio is filtered per ~21 ms frame: start one frame early so the join frame is covered
    expr = (f"if(between(t,{start:.3f},{until:.3f}),"
            f"pow(10,(-{jump:.2f}*min(1,({until:.3f}-t)/{span:.3f}))/20),1)")
    out = _new(out)
    media.ffmpeg("-v", "error", "-i", str(original), "-c:v", "copy", "-af", f"volume='{expr}':eval=frame",
                 "-c:a", "aac", "-b:a", "192k", str(out))
    return out, {"operation": "join_level_ramp", "join": join, "until": until, "jump_db": round(jump, 2)}, \
        ["join_level_ramp", join, until, round(jump, 2)]


def duck_interval(original, out, *, start, end, db=-22.0, fade=0.02, max_seconds=0.6, fill=False):
    """Lower a SHORT stretch of audio (an unscripted extra syllable) to the background level; video copied untouched.
    Only for a defect where the speaker's lips are not readable (decided with evidence before calling).
    `fill=True` removes the stretch completely and lays the take's own quietest stretch of the same length over it
    (room tone), for a syllable that a 22 dB duck still leaves hearable (Reunion SEG16: a repeated letter in 'S, A, C'
    was still transcribed after the duck); if the take has no stretch 15 dB under its loudest moment, it only ducks."""
    if end - start > max_seconds or end <= start:
        raise media.InspectionError("TOO_LONG", f"duck interval {start}-{end}s exceeds {max_seconds}s")
    donor = None
    if fill:
        from .audio import windows_db
        lv = windows_db(media.pcm_mono(original, 8000), 8000, 20)
        n, i0, i1 = int(round((end - start) / 0.02)) + 2, int(start / 0.02) - 2, int(end / 0.02) + 2
        peak = lambda i: max(lv[i:i + n])  # noqa: E731
        spots = [i for i in range(len(lv) - n) if i + n <= i0 or i >= i1]
        best = min(spots, key=peak, default=None)
        if best is not None and peak(best) <= max(lv) - 15:      # 15 dB under the take's loudest moment
            donor = best * 0.02 + 0.02
    g = 0.0 if donor is not None else 10 ** (db / 20)
    a0, a1, b1, b0 = start - fade, start, end, end + fade
    expr = (f"if(between(t,{a0:.3f},{a1:.3f}),1-(1-{g:.5f})*(t-{a0:.3f})/{fade:.3f},"
            f"if(between(t,{a1:.3f},{b1:.3f}),{g:.5f},"
            f"if(between(t,{b1:.3f},{b0:.3f}),{g:.5f}+(1-{g:.5f})*(t-{b1:.3f})/{fade:.3f},1)))")
    out = _new(out)
    if donor is None:
        af = ["-af", f"volume='{expr}':eval=frame"]
    else:
        d = b0 - a0
        af = ["-filter_complex", f"[0:a]asplit[m][x];[m]volume='{expr}':eval=frame[m2];[x]atrim={donor:.3f}:{donor + d:.3f},"
              f"asetpts=PTS-STARTPTS,afade=t=in:d={fade},afade=t=out:st={d - fade:.3f}:d={fade},"
              f"adelay={int(round(a0 * 1000))}:all=1[f];[m2][f]amix=inputs=2:duration=first:normalize=0[a]",
              "-map", "0:v", "-map", "[a]"]
    media.ffmpeg("-v", "error", "-i", str(original), "-c:v", "copy", *af, "-c:a", "aac", "-b:a", "192k", str(out))
    return out, {"operation": "duck_interval", "start": start, "end": end, "db": db,
                 "room_tone_from": donor}, ["duck", start, end, db, donor]


def _font_file():
    for f in ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"):
        if Path(f).is_file():
            return f
    raise media.InspectionError("NO_FONT", "no system font found for the on-screen card")


def text_card(original, out, *, text, start, end, fade=0.3, y_frac=0.16):
    """Overlay the script's ON-SCREEN TEXT card (e.g. 'WEEK 4') exactly, white on the picture with a soft shadow,
    fading in and out between `start` and `end`; nothing else in the frame or the sound changes. The text comes from
    the locked ledger (never typed); only plain letters, digits and simple punctuation are accepted."""
    if not re.fullmatch(r"[A-Za-z0-9 ,.'-]{1,40}", text or "") or end <= start or not 0.02 <= float(y_frac) <= 0.85:
        raise media.InspectionError("BAD_CARD", f"card text {text!r}, interval {start}-{end}s or position {y_frac} not allowed")
    font = _font_file().replace(":", "\\:")
    alpha = (f"if(lt(t,{start:.3f}),0,if(lt(t,{start + fade:.3f}),(t-{start:.3f})/{fade:.3f},"
             f"if(lt(t,{end - fade:.3f}),1,if(lt(t,{end:.3f}),({end:.3f}-t)/{fade:.3f},0))))")
    vf = (f"drawtext=fontfile='{font}':text='{text}':fontcolor=white:fontsize=h/13:x=(w-text_w)/2:y=h*{float(y_frac):.3f}:"
          f"shadowcolor=black@0.6:shadowx=2:shadowy=2:alpha='{alpha}':enable='between(t,{start:.3f},{end:.3f})'")
    out = _new(out)
    media.ffmpeg("-v", "error", "-i", str(original), "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "16",
                 "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(out))
    return out, {"operation": "text_card", "text": text, "interval": [start, end], "y_frac": float(y_frac)}, \
        ["text_card", text, start, end, float(y_frac)]


def phone_text(original, out, *, sender, message, start, end, center, angle_deg, box):
    """Set the script's phone message (sender on top, message below, dark on white) on a generated BLANK banner, rotated
    to the phone, between `start` and `end`; nothing else changes. Text comes from the locked ledger (checked by the
    repair plan); only letters, digits, spaces and simple punctuation."""
    ok = re.compile(r"[A-Za-z0-9 ,.'?!-]{1,48}")
    w, h = (int(v) for v in box)
    if not (ok.fullmatch(sender or "") and ok.fullmatch(message or "")) or end <= start or not (40 <= w <= 600 and 16 <= h <= 200):
        raise media.InspectionError("BAD_PHONE_TEXT", f"phone text {sender!r}/{message!r}, interval or box {box} not allowed")
    font = _font_file().replace(":", "\\:")
    esc = lambda t: t.replace("'", "’")   # drawtext quoting
    fs1, fs2 = max(9, round(h * 0.34)), max(8, round(h * 0.27))
    card = (f"color=c=white@0.0:s={w}x{h},format=rgba,drawbox=x=0:y=0:w={w}:h={h}:color=white@1:t=fill,"
            f"drawtext=fontfile='{font}':text='{esc(sender)}':fontcolor=0x111111:fontsize={fs1}:x={round(h * 0.25)}:y={round(h * 0.14)},"
            f"drawtext=fontfile='{font}':text='{esc(message)}':fontcolor=0x333333:fontsize={fs2}:x={round(h * 0.25)}:y={round(h * 0.56)},"
            f"rotate={float(angle_deg)}*PI/180:c=none:ow=rotw({float(angle_deg)}*PI/180):oh=roth({float(angle_deg)}*PI/180)[c]")
    cx, cy = (int(v) for v in center)
    fc = f"{card};[0:v][c]overlay=x={cx}-w/2:y={cy}-h/2:shortest=1:enable='between(t,{start:.3f},{end:.3f})'[v]"
    out = _new(out)
    media.ffmpeg("-v", "error", "-i", str(original), "-filter_complex", fc, "-map", "[v]", "-map", "0:a?",
                 "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "copy",
                 "-movflags", "+faststart", str(out))
    return out, {"operation": "phone_text", "sender": sender, "message": message, "interval": [start, end],
                 "center": [cx, cy], "angle": float(angle_deg), "box": [w, h]}, \
        ["phone_text", sender, message, start, end, cx, cy, float(angle_deg), w, h]


def cover_static_mark(original, out, *, region, start, end, max_area_fraction=0.02):
    """Cover a small STATIC mark (a logo on a prop that does not move) with its surroundings (ffmpeg delogo) between
    `start` and `end` only; the rest of the frame and the sound are untouched. Refuses large regions: this hides a mark,
    it never repaints the picture. Used only under an owner decision naming the defect."""
    info = media.probe(original)
    x, y, w, h = (int(v) for v in region)
    W, H = info["video"]["width"], info["video"]["height"]
    if w * h > max_area_fraction * W * H or x < 1 or y < 1 or x + w >= W - 1 or y + h >= H - 1:
        raise media.InspectionError("BAD_REGION", f"cover region {region} is too large or touches the frame edge")
    out = _new(out)
    media.ffmpeg("-v", "error", "-i", str(original), "-vf",
                 f"delogo=x={x}:y={y}:w={w}:h={h}:enable='between(t,{start:.3f},{end:.3f})'",
                 "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "copy",
                 "-movflags", "+faststart", str(out))
    return out, {"operation": "cover_static_mark", "region": [x, y, w, h], "interval": [start, end]}, \
        ["cover_static_mark", x, y, w, h, start, end]


def mirror_interval(original, out, *, start=None, end=None, windows=None):
    """Mirror the picture left-to-right between `start` and `end` only (whole shots: pass the shots' cut times), for a
    shot filmed from the far side of two seated people so their screen sides swap (Reunion SEG15 v4, GPT MR visual QC).
    Sound, timing and lip movements are untouched. `windows` = [(start, end, [[x, y, w, h], ...]), ...] mirrors several
    stretches in ONE re-encode; each box (in the ORIGINAL frame) is a small still patch of readable text, e.g. a jersey
    number in a wide shot, flipped back in place with a 5 px soft edge so it still reads (Reunion SEG16 v1; a hard
    edge left a faint box on the cloth). Never use it on a shot where
    text, a logo or the product is large or moving: a mirror reverses them."""
    windows = [(a, b, list(k or [])) for a, b, *k in (windows or [(start, end)]) for k in [k[0] if k else []]]
    if not windows or any(a is None or b is None or not 0 <= a < b for a, b, _ in windows):
        raise media.InspectionError("BAD_INTERVAL", f"bad mirror window(s) {windows}")
    out = _new(out)
    W = media.probe(original)["video"]["width"]
    # frame-exact window: only frames whose start time is in [start, end); 5 ms slack absorbs rounded cut times
    on = lambda a, b: f"gte(t,{a - 0.005:.4f})*lt(t,{b - 0.005:.4f})"  # noqa: E731
    chain, last, n = [f"[0:v]hflip=enable='{'+'.join(on(a, b) for a, b, _ in windows)}'[m0]"], "m0", 0
    for a, b, boxes in windows:
        for x, y, w, h in boxes:
            x, n = W - int(x) - int(w), n + 1          # where the box sits after the mirror
            chain.append(f"[{last}]split[a{n}][b{n}];[b{n}]crop={int(w)}:{int(h)}:{x}:{int(y)},hflip,format=yuva444p,"
                         f"geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='255*min(1,min(min(X,W-1-X),min(Y,H-1-Y))/5)'[p{n}];"
                         f"[a{n}][p{n}]overlay={x}:{int(y)}:enable='{on(a, b)}'[m{n}]")
            last = f"m{n}"
    media.ffmpeg("-v", "error", "-i", str(original), "-filter_complex", ";".join(chain), "-map", f"[{last}]",
                 "-map", "0:a?", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
                 "-c:a", "copy", "-movflags", "+faststart", str(out))
    iv = [windows[0][0], windows[-1][1]]
    args = ["mirror_interval", *iv] if len(windows) == 1 and not windows[0][2] else ["mirror_interval", windows]
    return out, {"operation": "mirror_interval", "interval": iv, "windows": [list(w) for w in windows]}, args


def dim_region(original, out, *, region, start, end, knee=60, slope=0.15, max_area_fraction=0.02):
    """Dim a small STATIC light (a lamp left on) between `start` and `end`: inside `region` only, luma above `knee` is
    compressed (val -> knee + (val - knee) * slope) and only those pixels lose colour, so a lit shade reads as unlit;
    darker pixels in the region are unchanged (no visible box). The rest of the frame and the sound are untouched.
    Refuses large regions. Used only under an owner decision naming the segment (Robert SEG11 S053, FB owner choice)."""
    info = media.probe(original)
    x, y, w, h = (int(v) for v in region)
    W, H = info["video"]["width"], info["video"]["height"]
    if w * h > max_area_fraction * W * H or x < 1 or y < 1 or x + w >= W - 1 or y + h >= H - 1 or w < 2 or h < 2:
        raise media.InspectionError("BAD_REGION", f"dim region {region} is too large or touches the frame edge")
    if not 0 <= start < end:
        raise media.InspectionError("BAD_INTERVAL", f"bad interval {start}-{end}")
    out = _new(out)
    # frame-exact window: frames whose start time is in [start, end) only. A rounded end (3.042) must never catch
    # the first frame of the next shot (3.0417 s) - Robert SEG11 v4 darkened her forehead in S054's first frame.
    fps = (_spec(info)["fps"] or 24.0)
    a = round(start * fps) / fps
    b = round(end * fps) / fps
    lo, hi = a - 0.5 / fps, b - 0.5 / fps
    # per pixel: luma above the knee is compressed; colour is pulled toward neutral only in proportion to how far the
    # pixel was above the knee (a smooth weight), so dark background keeps its exact colour (a box-wide chroma change
    # showed a faint rectangle, Robert SEG11 v5) and the shade loses its glow colour (luma-only left it amber, v6)
    wgt = f"clip((lum(2*X\\,2*Y)-{knee})/40\\,0\\,1)"
    yexpr = f"if(lt(lum(X\\,Y)\\,{knee})\\,lum(X\\,Y)\\,{knee}+(lum(X\\,Y)-{knee})*{slope})"
    cb = f"cb(X\\,Y)-(cb(X\\,Y)-128)*0.7*{wgt}"
    cr = f"cr(X\\,Y)-(cr(X\\,Y)-128)*0.7*{wgt}"
    fc = (f"[0:v]split[a][b];[b]crop={w}:{h}:{x}:{y},format=yuv420p,geq=lum='{yexpr}':cb='{cb}':cr='{cr}'[c];"
          f"[a][c]overlay={x}:{y}:enable='between(t,{lo:.5f},{hi:.5f})'[v]")
    media.ffmpeg("-v", "error", "-i", str(original), "-filter_complex", fc, "-map", "[v]", "-map", "0:a?",
                 "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "copy",
                 "-movflags", "+faststart", str(out))
    return out, {"operation": "dim_region", "region": [x, y, w, h], "interval": [round(a, 5), round(b, 5)], "knee": knee,
                 "slope": slope}, ["dim_region", x, y, w, h, start, end, knee, slope]


def _text_mask(text, font, W, H):
    """Anti-aliased coverage (0..1) of `text` drawn by ffmpeg, cropped to the ink."""
    import subprocess
    import numpy as np
    from ..research.media import _tool
    esc = str(font).replace("\\", "/").replace(":", r"\:")
    t = text.replace("\\", "").replace("'", "").replace(":", r"\:")
    r = subprocess.run([_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"color=black:s={W * 2}x{H // 2}",
                        "-vf", f"drawtext=fontfile='{esc}':text='{t}':fontsize={W // 4}:fontcolor=white:"
                               "x=(w-tw)/2:y=(h-th)/2", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                       capture_output=True, timeout=60)
    if r.returncode != 0:
        raise media.InspectionError("FFMPEG_FAILED", r.stderr.decode("utf-8", "replace")[-400:])
    m = np.frombuffer(r.stdout, np.uint8).reshape(H // 2, W * 2).astype(np.float32) / 255.0
    ys, xs = np.nonzero(m > 0.05)
    if not len(xs):
        raise media.InspectionError("NO_TEXT", f"font {font} drew nothing")
    return m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def _tile_box(f, paper):
    """Bounding box (x0, y0, x1, y1) of the single object on a plain paper frame, or None when the frame is not a
    plain-paper shot. The object is the topmost blob of non-paper pixels; a separate shadow below it is ignored."""
    import numpy as np
    d = np.abs(f.astype(np.int16) - paper).max(axis=2) > 28
    if d.mean() > 0.12:          # another shot (people, props): not the tile on paper
        return None
    rows = np.nonzero(d.sum(axis=1) > 3)[0]
    if not len(rows):
        return None
    y0 = y1 = rows[0]
    for y in rows[1:]:
        if y - y1 > 3:           # a gap: what follows is the shadow on the paper
            break
        y1 = y
    cols = np.nonzero(d[y0:y1 + 1].sum(axis=0) > 1)[0]
    if y1 - y0 < 12 or len(cols) < 20:
        return None
    return int(cols[0]), int(y0), int(cols[-1]), int(y1)


def paint_tracked_text(original, out, *, text, start, end, font, color=(74, 48, 28), opacity=0.9, more=()):
    """Hand-letter `text` onto the top face of a plain tile (a lone object on blank paper) between `start` and `end`.
    The tile is found in every frame and the lettering moves with it (it drops in, then rests); frames in the
    interval that are not a plain-paper shot are left untouched. The ink is multiplied into the picture so the paper
    grain shows through, like watercolour lettering. The sound is copied. Used only under an owner decision (Everwell
    ELI5 FB-000091: step numbers on the step tiles)."""
    import subprocess
    import numpy as np
    from ..research.media import _tool
    spans = [(text, float(start), float(end))] + [(t, float(a), float(b)) for t, a, b in more]   # more: other tiles
    if any(not 0 <= a < b for _, a, b in spans):
        raise media.InspectionError("BAD_INTERVAL", f"bad interval in {spans}")
    info = media.probe(original)
    s = _spec(info)
    W, H, fps = s["w"], s["h"], s["fps"] or 24.0
    glyphs = {t: _text_mask(t, font, W, H) for t, _, _ in spans}
    ink = np.array(color, np.float32) / 255.0
    out = _new(out)
    dec = subprocess.Popen([_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", str(original), "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    enc = subprocess.Popen([_tool("ffmpeg"), "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-i", str(original), "-map", "0:v",
                            "-map", "1:a?", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt",
                            "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(out)],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    n, painted, box, size = 0, [], None, W * H * 3
    try:
        while True:
            buf = dec.stdout.read(size)
            if len(buf) < size:
                break
            t = n / fps
            n += 1
            span = next((x for x in spans if x[1] - 0.5 / fps <= t < x[2] - 0.5 / fps), None)
            if span:
                glyph = glyphs[span[0]]
                f = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
                paper = np.median(np.concatenate([f[:24].reshape(-1, 3), f[-24:].reshape(-1, 3)]), axis=0)
                b = _tile_box(f, paper.astype(np.int16))
                if b:
                    # a resting tile: keep the previous box unless it really moved (no 1-px jitter in the lettering)
                    if box and max(abs(p - q) for p, q in zip(b, box)) <= 2:
                        b = box
                    box = b
                    x0, y0, x1, y1 = b
                    tw = max(8, int((x1 - x0) * 0.6))
                    th = max(4, int(tw * glyph.shape[0] / glyph.shape[1] * 0.85))   # a little foreshortened
                    iy = (np.arange(th) * glyph.shape[0] / th).astype(int)
                    ix = (np.arange(tw) * glyph.shape[1] / tw).astype(int)
                    a = glyph[iy][:, ix][..., None] * opacity
                    cx, cy = (x0 + x1) // 2, y0 + int((y1 - y0) * 0.38)   # the centre of the top face
                    ax, ay = cx - tw // 2, cy - th // 2
                    if ax >= 0 and ay >= 0 and ax + tw <= W and ay + th <= H:
                        f = f.copy()
                        reg = f[ay:ay + th, ax:ax + tw].astype(np.float32)
                        f[ay:ay + th, ax:ax + tw] = (reg * (1 - a) + reg * ink * a).clip(0, 255).astype(np.uint8)
                        painted.append(round(t, 3))
                        buf = f.tobytes()
            enc.stdin.write(buf)
    finally:
        enc.stdin.close()
        dec.stdout.close()
        dec.wait()
        err = enc.stderr.read().decode("utf-8", "replace")
        enc.wait()
    if dec.returncode != 0 or enc.returncode != 0:
        raise media.InspectionError("FFMPEG_FAILED", err[-400:])
    if not painted:
        Path(out).unlink(missing_ok=True)
        raise media.InspectionError("NO_TILE", f"no plain tile found in {spans}")
    return out, {"operation": "paint_tracked_text", "text": text, "interval": [start, end], "more": [list(x) for x in more],
                 "font": Path(font).name,
                 "color": list(color), "painted_frames": len(painted), "painted_span": [painted[0], painted[-1]]}, \
        ["paint_tracked_text", text, start, end, Path(font).name, list(color), opacity, [list(x) for x in more]]


def grade_interval(original, out, *, start, end, contrast=1.0, brightness=0.0, saturation=1.0):
    """Colour-match one shot to the rest of the segment (owner 2026-12-09: a washed-out shot among golden-hour ones). Only frames in [start, end) change; sound is
    copied; timing never changes. One controlled encode (ENCODE)."""
    info = media.probe(original)
    if not (0 <= start < end <= info["duration"] + 0.05):
        raise media.InspectionError("BAD_INTERVAL", "the graded stretch must lie inside the footage")
    if not (0.5 <= contrast <= 2.0 and -0.3 <= brightness <= 0.3 and 0.0 <= saturation <= 2.0):
        raise media.InspectionError("BAD_GRADE", "grade values outside the safe range")
    out = _new(out)
    vf = f"eq=contrast={contrast}:brightness={brightness}:saturation={saturation}:enable='between(t,{start},{end - 0.001})'"
    media.ffmpeg("-v", "error", "-i", str(original), "-vf", vf, "-map", "0:v", "-map", "0:a?", *ENCODE[:8],
                 "-c:a", "copy", "-movflags", "+faststart", str(out))
    rep = {"operation": "grade_interval", "start": start, "end": end, "contrast": contrast, "brightness": brightness,
           "saturation": saturation}
    return out, rep, ["grade_interval", start, end, contrast, brightness, saturation]


def clean_audio(original, out, *, noise_floor_db=-50.0, reduction_db=20.0, fill=None):
    """Remove broadband hiss from the soundtrack (FFT denoiser tracking the noise floor; owner FB-000117 , static noise); the picture is copied bit for bit. `fill` = (start, end, donor_start), or a list of them, replaces a dead-silent
    stretch with the same scene's own ambience from donor_start (Reunion SEG01: an edit-mode piece came back silent),
    6 dB down with short fades. Never changes timing: the output keeps the original length."""
    info = media.probe(original)
    if not info["audio"]:
        raise media.InspectionError("NO_AUDIO", "the footage has no soundtrack to clean")
    dn = f"afftdn=nf={noise_floor_db}:nr={reduction_db}:tn=1"
    out = _new(out)
    fills = [tuple(float(x) for x in f) for f in ([fill] if fill and not isinstance(fill[0], (list, tuple)) else fill or [])]
    if fills:
        mute, mix = "", ""
        for k, (a, b, d) in enumerate(fills):
            if not (0 <= a < b and d >= 0 and (d + b - a) <= info["audio"]["duration"] and (d >= b or d + b - a <= a)):
                raise media.InspectionError("BAD_FILL", "the donor stretch must lie outside the filled stretch")
            mute += f",volume=enable='between(t,{a},{b})':volume=0"
            mix += (f"[x{k}]atrim={d}:{d + b - a},asetpts=PTS-STARTPTS,volume=-6dB,afade=t=in:d=0.05,"
                    f"afade=t=out:st={b - a - 0.05:.3f}:d=0.05,adelay={int(a * 1000)}:all=1[f{k}];")
        n = len(fills)
        fc = (f"[0:a]asplit={n + 1}[m]" + "".join(f"[x{k}]" for k in range(n)) + ";" + mix + f"[m]anull{mute}[m2];[m2]"
              + "".join(f"[f{k}]" for k in range(n)) + f"amix=inputs={n + 1}:duration=first:normalize=0,{dn}[a]")
    else:
        fc = f"[0:a]{dn}[a]"
    media.ffmpeg("-v", "error", "-i", str(original), "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                 "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out))
    return out, {"operation": "clean_audio", "noise_floor_db": noise_floor_db, "reduction_db": reduction_db,
                 "fill": [list(f) for f in fills] or None}, ["clean_audio", noise_floor_db, reduction_db, fills or None]


def carry_sound(current, earlier, out, *, until, fade=0.03):
    """Keep `earlier`'s soundtrack up to `until` seconds, then `current`'s; the picture of `current` is copied bit for
    bit. For a repair join that sits on a picture cut while the last word before it rings past the cut (Reunion SEG26
    v2: 'Daddy' became 'Dad' at the 20.375 s join). Never changes timing."""
    ci, ei = media.probe(current), media.probe(earlier)
    if not (ci["audio"] and ei["audio"]):
        raise media.InspectionError("NO_AUDIO", "both versions need a soundtrack")
    u = float(until)
    if not fade < u < min(ci["audio"]["duration"], ei["audio"]["duration"]) - fade:
        raise media.InspectionError("BAD_INTERVAL", "the switch point must lie inside both soundtracks")
    out = _new(out)
    fc = (f"[1:a]atrim=0:{u + fade},asetpts=PTS-STARTPTS[e];[0:a]atrim={u},asetpts=PTS-STARTPTS[c];"
          f"[e][c]acrossfade=d={fade}:c1=tri:c2=tri[a]")
    media.ffmpeg("-v", "error", "-i", str(current), "-i", str(earlier), "-filter_complex", fc, "-map", "0:v", "-map", "[a]",
                 "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out))
    return out, {"operation": "carry_sound", "until": u, "fade": fade}, ["carry_sound", u, fade]


def _ff_path(p):
    return str(p).replace("\\", "/").replace(":", r"\:")


def time_card(original, out, *, text, start=0.3, end=3.0, rewind=1.0, font=None):
    """Script on-screen text (e.g. 'TEN MINUTES EARLIER...') over the opening, plus a flashback transition: full
    colour, fading in from white while a soft blur clears over the first `rewind` seconds (owner 2026-12-09; the grey
    tape-rewind look was rejected). Timing unchanged: one controlled encode of the picture, sound copied."""
    font = font or media.first_font("C:/Windows/Fonts/bahnschrift.ttf", "/System/Library/Fonts/Supplemental/DIN Alternate Bold.ttf")
    info = media.probe(original)
    if not (0 <= start < end <= info["duration"]) or not 0 <= rewind <= end:
        raise media.InspectionError("BAD_TIMES", f"text {start}-{end}s / rewind {rewind}s do not fit the clip")
    out = _new(out)
    tf = out.with_suffix(".card.txt")
    tf.write_text(text, encoding="utf-8")
    a = (f"if(lt(t,{start}),0,if(lt(t,{start + 0.3}),(t-{start})/0.3,"
         f"if(lt(t,{end - 0.4}),1,if(lt(t,{end}),({end}-t)/0.4,0))))")
    k = f"min(T/{max(rewind, 0.01)},1)"  # 0 -> 1 over the transition: blurred -> sharp
    fc = (f"[0:v]split[s][b];[b]gblur=sigma=14[g];[s][g]blend=all_expr='A*{k}+B*(1-{k})',"
          f"fade=t=in:st=0:d={max(rewind * 0.6, 0.01):.3f}:color=white,"
          f"drawtext=fontfile='{_ff_path(font)}':textfile='{_ff_path(tf)}':fontsize=w*0.075:fontcolor=white:"
          f"borderw=3:bordercolor=black@0.6:x=(w-tw)/2:y=h*0.24:alpha='{a}'[v]")
    media.ffmpeg("-v", "error", "-i", str(original), "-filter_complex", fc, "-map", "[v]", "-map", "0:a?", "-c:v", "libx264",
                 "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart",
                 str(out))
    tf.unlink()
    return out, {"operation": "time_card", "text": text, "start": start, "end": end, "rewind": rewind},         ["time_card", text, start, end, rewind]


def trim_tail(original, out, *, end, fade=0.3):
    """End the clip at `end` (a complete earlier moment), fading the sound out over the last `fade` seconds so the cut
    does not click. Content is only removed from the end; nothing is padded or retimed."""
    info = media.probe(original)
    if not 1.0 < end < info["duration"]:
        raise media.InspectionError("BAD_TRIM", f"cannot end the clip at {end}s")
    out = _new(out)
    media.ffmpeg("-v", "error", "-i", str(original), "-t", f"{end:.3f}", "-af",
                 f"afade=t=out:st={max(0.0, end - fade):.3f}:d={fade}", *ENCODE, str(out))
    return out, {"operation": "trim_tail", "end": end, "fade": fade}, ["trim_tail", end, fade]


def cut_interval(original, out, *, start, end, fade=0.015):
    """Remove the unusable stretch [start, end] from inside a shot (a winded pose, a dead empty frame after a cut) and
    join the two sides with short audio fades. Nothing is padded or retimed; the caller verifies no words lie inside."""
    info = media.probe(original)
    if not 0 < start < end < info["duration"] or end - start > 0.5 * info["duration"]:
        raise media.InspectionError("BAD_CUT", f"cannot cut {start}-{end}s from a {info['duration']:.2f}s clip")
    out = _new(out)
    # whole frames: a time equal to a frame's own timestamp kept that frame (Reunion SEG01 v8: a stray grill frame)
    fps = info["video"]["fps"] or 24.0
    fa, fb = round(start * fps), round(end * fps)
    start, end = fa / fps, fb / fps
    rest = info["duration"] - end
    fc = (f"[0:v]trim=end_frame={fa},setpts=PTS-STARTPTS[v0];[0:v]trim=start_frame={fb},setpts=PTS-STARTPTS[v1];"
          f"[0:a]atrim=0:{start:.3f},asetpts=PTS-STARTPTS,afade=t=out:st={start - fade:.3f}:d={fade}[a0];"
          f"[0:a]atrim={end:.3f},asetpts=PTS-STARTPTS,afade=t=in:d={fade}[a1];"
          f"[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]")
    media.ffmpeg("-v", "error", "-i", str(original), "-filter_complex", fc, "-map", "[v]", "-map", "[a]", *ENCODE,
                 str(out))
    return out, {"operation": "cut_interval", "removed": [start, end], "kept_after": round(rest, 3)}, \
        ["cut_interval", start, end, fade]


def move_sound_cue(original, out, *, start, end, to, fade=0.03):
    """Move a sound cue that plays BEFORE the action that causes it (a ring before the call is placed) to start at `to`:
    the cue's own audio [start, end] is placed at [to, to+len], and its old place is filled with the background from
    [to, to+len] (the two stretches swap). Video is copied untouched; nothing is boosted or synthesised. The caller
    verifies that neither stretch holds spoken words (Robert SEG03 v5, owner FB-000017)."""
    info = media.probe(original)
    n = end - start
    if n <= 0 or to < end or to + n > info["duration"] + 1e-3:
        raise media.InspectionError("BAD_MOVE", f"cannot move {start}-{end}s to {to}s (needs a later, non-overlapping "
                                    f"stretch inside the clip)")
    b0, b1 = to, to + n

    def mute(x0, x1):   # 0 inside, linear fades just outside
        return (f"if(between(t,{x0:.3f},{x1:.3f}),0,if(between(t,{x0 - fade:.3f},{x0:.3f}),({x0:.3f}-t)/{fade:.3f},"
                f"if(between(t,{x1:.3f},{x1 + fade:.3f}),(t-{x1:.3f})/{fade:.3f},1)))")
    ms = lambda s: int(round(s * 1000))  # noqa: E731
    fc = (f"[0:a]asplit=3[base][c][g];"
          f"[base]volume='({mute(start, end)})*({mute(b0, b1)})':eval=frame[b];"
          f"[c]atrim={start:.3f}:{end:.3f},asetpts=PTS-STARTPTS,afade=t=in:d={fade},afade=t=out:st={n - fade:.3f}:d={fade},"
          f"adelay={ms(b0)}:all=1[cue];"
          f"[g]atrim={b0:.3f}:{b1:.3f},asetpts=PTS-STARTPTS,afade=t=in:d={fade},afade=t=out:st={n - fade:.3f}:d={fade},"
          f"adelay={ms(start)}:all=1[bed];"
          f"[b][cue][bed]amix=inputs=3:duration=first:normalize=0[a]")
    out = _new(out)
    media.ffmpeg("-v", "error", "-i", str(original), "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                 "-c:a", "aac", "-b:a", "192k", str(out))
    return out, {"operation": "move_sound_cue", "from": [start, end], "to": [b0, round(b1, 3)]}, \
        ["move_sound_cue", start, end, to]


def av_shift(original, out, *, seconds):
    """Shift audio relative to video by `seconds` (positive delays audio). Duration is kept (no padding of content)."""
    out = _new(out)
    info = media.probe(original)
    if seconds >= 0:
        af = f"adelay={int(seconds * 1000)}:all=1,atrim=0:{info['duration']}"
    else:
        af = f"atrim=start={-seconds},asetpts=PTS-STARTPTS,apad,atrim=0:{info['duration']}"
    media.ffmpeg("-v", "error", "-i", str(original), "-c:v", "copy", "-af", af, "-c:a", "aac", "-b:a", "192k", str(out))
    return out, {"operation": "av_shift", "seconds": seconds}, ["av_shift", seconds]


def conform(original, out, *, short_side=480, aspect=(9, 16)):
    """Re-encode to the project format. Refuses to upscale (never increase resolution to hide problems)."""
    info = media.probe(original)
    w, h = info["video"]["width"], info["video"]["height"]
    if min(w, h) < short_side:
        raise media.InspectionError("WOULD_UPSCALE", "conforming would increase resolution; refused")
    if abs(w / h - aspect[0] / aspect[1]) > 0.01:
        raise media.InspectionError("ASPECT_MISMATCH", "conforming would crop or distort; needs a decision")
    tw = short_side if w < h else int(round(short_side * w / h / 2) * 2)
    th = int(round(short_side * h / w / 2) * 2) if w < h else short_side
    out = _new(out)
    media.ffmpeg("-v", "error", "-i", str(original), "-vf", f"scale={tw}:{th}:flags=lanczos,setsar=1", *ENCODE, str(out))
    return out, {"operation": "conform", "to": [tw, th]}, ["conform", tw, th]


def record_edit(studio, *, project, segment_index, operation, source, inputs, output, args, report):
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM media_edits").fetchone()["n"]
        uid = f"ED-{n:06d}"

        def rel(p):
            try:
                return str(Path(p).resolve().relative_to(studio.root.resolve()))
            except ValueError:
                return str(p)
        studio.conn.execute(
            "INSERT INTO media_edits(id, uid, created_at, project, segment_index, operation, source_ref, source_sha256, "
            "inputs_json, output_ref, output_sha256, args_json, report_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n, uid, studio.now_iso(), project, segment_index, operation, rel(source), media.sha256(source),
             json.dumps([{"ref": rel(i), "sha256": media.sha256(i)} for i in inputs]), rel(output),
             media.sha256(output), json.dumps([str(x) for x in args]), json.dumps(report, default=str)))
    return uid


def boundary_report(video, interval, work_dir, *, planned_cut_times=(), words=None):
    """Inspect both joins of a replacement interval."""
    from . import audio
    levels = audio.windows_db(media.pcm_mono(video, 8000), 8000, 50)
    a, b = interval
    dur = media.probe(video)["duration"]
    out = []
    for t in (a, b):
        if t <= 0.001 or t >= dur - 0.001:
            continue
        cut_expected = any(abs(t - c) <= 0.1 for c in planned_cut_times)
        out.append(inspect_boundary(video, t, work_dir, cut_expected=cut_expected, words=words, levels=levels))
    return out


__all__ = ["splice", "inspect_boundary", "boundary_report", "trim_edges", "gain", "av_shift", "conform",
           "record_edit", "preserved_similarity", "math"]
