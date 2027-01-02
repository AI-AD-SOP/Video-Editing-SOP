"""FFmpeg / ffprobe helpers shared by every inspection layer (local only; no network)."""

import hashlib
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path

from ..errors import StudioError
from ..research.media import _tool


class InspectionError(StudioError):
    pass


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(args, timeout=900, check=True):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise InspectionError("FFMPEG_FAILED", (r.stderr or "")[-800:])
    return r


def ffmpeg(*args, timeout=900, check=True):
    return run([_tool("ffmpeg"), "-hide_banner", "-nostdin", *args], timeout=timeout, check=check)


def probe(path) -> dict:
    """Full technical description of a media file. Raises InspectionError if ffprobe cannot read it."""
    path = Path(path)
    if not path.is_file():
        raise InspectionError("MEDIA_MISSING", f"not found: {path}")
    r = run([_tool("ffprobe"), "-v", "error", "-show_entries",
             "stream=index,codec_name,codec_type,width,height,r_frame_rate,avg_frame_rate,nb_frames,duration,"
             "sample_rate,channels,channel_layout,pix_fmt,sample_aspect_ratio,display_aspect_ratio,bit_rate:"
             "format=duration,format_name,bit_rate,size", "-of", "json", str(path)], check=False, timeout=120)
    if r.returncode != 0:
        raise InspectionError("PROBE_FAILED", (r.stderr or "ffprobe failed").strip()[:400])
    data = json.loads(r.stdout or "{}")
    fmt = data.get("format", {})
    vids = [s for s in data.get("streams", []) if s.get("codec_type") == "video"]
    auds = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    v = vids[0] if vids else {}
    a = auds[0] if auds else {}

    def fnum(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None

    def rate(x):
        try:
            fr = Fraction(x)
            return float(fr) if fr else None
        except (TypeError, ValueError, ZeroDivisionError):
            return None

    return {"file": str(path), "size_bytes": int(fmt.get("size") or path.stat().st_size),
            "container": fmt.get("format_name"), "duration": fnum(fmt.get("duration")),
            "has_video": bool(vids), "has_audio": bool(auds), "video_streams": len(vids), "audio_streams": len(auds),
            "video": {"codec": v.get("codec_name"), "width": v.get("width"), "height": v.get("height"),
                      "pix_fmt": v.get("pix_fmt"), "fps": rate(v.get("avg_frame_rate")) or rate(v.get("r_frame_rate")),
                      "r_frame_rate": v.get("r_frame_rate"), "avg_frame_rate": v.get("avg_frame_rate"),
                      "frames": int(v["nb_frames"]) if str(v.get("nb_frames", "")).isdigit() else None,
                      "duration": fnum(v.get("duration")), "sar": v.get("sample_aspect_ratio"),
                      "dar": v.get("display_aspect_ratio"), "bit_rate": fnum(v.get("bit_rate"))} if vids else None,
            "audio": {"codec": a.get("codec_name"), "sample_rate": int(a["sample_rate"]) if a.get("sample_rate") else None,
                      "channels": a.get("channels"), "channel_layout": a.get("channel_layout"),
                      "duration": fnum(a.get("duration")), "bit_rate": fnum(a.get("bit_rate"))} if auds else None}


def decode_check(path) -> dict:
    """Decode every frame and audio sample; any decoder error is a confirmed integrity problem."""
    r = run([_tool("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-f", "null", "-"],
            check=False, timeout=900)
    errors = [ln.strip() for ln in (r.stderr or "").splitlines() if ln.strip()]
    return {"ok": r.returncode == 0 and not errors, "returncode": r.returncode, "errors": errors[:20]}


def frame_table(path) -> list:
    """[(pts_seconds, md5)] for every decoded video frame (exact duplicate detection + timestamp regularity)."""
    out = Path(path).with_name(Path(path).name + ".framemd5.tmp")
    try:
        r = run([_tool("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:v:0",
                 "-f", "framemd5", str(out)], check=False, timeout=900)
        if r.returncode != 0 or not out.is_file():
            return []
        tb = Fraction(1, 1)
        rows = []
        for ln in out.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"#tb 0: (\d+)/(\d+)", ln)
            if m:
                tb = Fraction(int(m.group(1)), int(m.group(2)))
                continue
            if ln.startswith("#") or not ln.strip():
                continue
            parts = [x.strip() for x in ln.split(",")]
            if len(parts) >= 6:
                rows.append((float(int(parts[2]) * tb), parts[5]))
        return rows
    finally:
        if out.exists():
            out.unlink()


def filter_log(path, *, vf=None, af=None, timeout=900) -> str:
    """Run detection filters and return FFmpeg's log (stderr) for parsing."""
    args = ["-nostats", "-i", str(path)]
    if vf:
        args += ["-vf", vf]
    else:
        args += ["-vn"]
    if af:
        args += ["-af", af]
    else:
        args += ["-an"]
    return ffmpeg(*args, "-f", "null", "-", timeout=timeout, check=False).stderr or ""


def pcm_mono(path, rate=8000):
    """Decoded mono 16-bit samples (stdlib array) for level analysis. Empty if there is no audio."""
    from array import array
    r = subprocess.run([_tool("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1",
                        "-ar", str(rate), "-f", "s16le", "-"], capture_output=True, timeout=600)
    a = array("h")
    if r.returncode == 0 and r.stdout:
        a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    return a


def first_font(*paths):
    """The first of these font files on this computer (Windows and Mac keep different ones), else any plain font."""
    return next((f for f in paths if Path(f).is_file()), None) or font_file()


def font_file():
    for f in (r"C:/Windows/Fonts/arial.ttf", r"C:/Windows/Fonts/segoeui.ttf",
              "/System/Library/Fonts/Supplemental/Arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(f).is_file():
            return f
    return None


def drawtext(text, size=16):
    f = font_file()
    if not f:
        return None
    esc = f.replace(":", r"\:")
    t = text.replace("\\", "").replace("'", "").replace(":", r"\:")
    return (f"drawtext=fontfile='{esc}':text='{t}':x=4:y=4:fontsize={size}:fontcolor=white:box=1:"
            f"boxcolor=black@0.65:boxborderw=3")


__all__ = ["sha256", "probe", "decode_check", "frame_table", "filter_log", "pcm_mono", "ffmpeg", "InspectionError",
           "drawtext"]


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()
