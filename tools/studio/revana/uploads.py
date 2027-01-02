"""Reference uploads to Revana (free; files are kept 14 days).

Only the references selected for the authorized task are uploaded: one file at a time, never a folder, the database
or anything outside the project's registered assets / accepted observations / approved footage. Each file is
validated against the documented limits BEFORE transmission. An upload is reused while its retention has at
least REUSE_MARGIN left and the local file still has the same SHA-256; otherwise it is uploaded again.
File names sent to the provider are content hashes (no project or person names).
"""

import hashlib
import json
import struct
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from .. import db
from ..errors import StudioError
from ..research.media import _tool, probe

REUSE_MARGIN = timedelta(hours=3)
CTYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
          ".mp4": "video/mp4", ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".wav": "audio/wav",
          ".mp3": "audio/mpeg", ".aac": "audio/aac", ".ogg": "audio/ogg"}


class UploadError(StudioError):
    pass


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def image_size(path):
    b = Path(path).read_bytes()   # whole file: a JPEG can hold far over 64 KB of metadata before its size
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", b[16:24])
    if b[:2] == b"\xff\xd8":
        i = 2
        while i < len(b) - 9:
            if b[i] != 0xFF:
                i += 1
                continue
            marker = b[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", b[i + 5:i + 9])
                return w, h
            i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP" and len(b) >= 30:
        chunk = b[12:16]
        if chunk == b"VP8X":       # extended: 24-bit canvas width-1 / height-1
            return (int.from_bytes(b[24:27], "little") + 1, int.from_bytes(b[27:30], "little") + 1)
        if chunk == b"VP8 " and b[23:26] == b"\x9d\x01\x2a":   # lossy: key-frame start code, then 14-bit sizes
            w, h = struct.unpack("<HH", b[26:30])
            return w & 0x3FFF, h & 0x3FFF
        if chunk == b"VP8L" and b[20] == 0x2F:                 # lossless: 14-bit width-1 / height-1
            bits = int.from_bytes(b[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    return None


def validate_file(path, media, rules):
    """Problems for one reference file against the registry's documented limits."""
    p = Path(path)
    probs = []
    if not p.is_file():
        return [f"{p.name}: file not found"]
    ext = p.suffix.lower().lstrip(".")
    fmts = [f.lower() for f in rules.get("formats", [])]
    if fmts and ext not in fmts and not (ext == "jpg" and "jpeg" in fmts):
        probs.append(f"{p.name}: format .{ext} not in {fmts}")
    if p.stat().st_size > rules.get("max_mb", 10 ** 6) * 1024 * 1024:
        probs.append(f"{p.name}: larger than {rules['max_mb']} MB")
    if media == "image":
        size = image_size(p)
        if size is None:
            probs.append(f"{p.name}: image dimensions could not be verified (PNG/JPEG headers only)")
        else:
            w, h = size
            lo, hi = rules.get("side_px", [0, 10 ** 6])
            if not (lo <= w <= hi and lo <= h <= hi):
                probs.append(f"{p.name}: {w}x{h}px outside {lo}-{hi}px")
            ar = w / h
            a0, a1 = rules.get("aspect_range", [0, 100])
            if not a0 <= ar <= a1:
                probs.append(f"{p.name}: aspect {ar:.2f} outside {a0}-{a1}")
    elif media in ("video", "audio"):
        try:
            info = probe(p)
        except Exception as e:  # noqa: BLE001
            return probs + [f"{p.name}: cannot be probed ({type(e).__name__})"]
        d = float(info.get("duration") or 0)
        lo, hi = rules.get("each_seconds", [0, 10 ** 6])
        if not lo <= d <= hi:
            probs.append(f"{p.name}: {d:.1f}s outside {lo}-{hi}s")
        if media == "video":
            w, h = info.get("width") or 0, info.get("height") or 0
            px0, px1 = rules.get("total_pixels", [0, 10 ** 9])
            if not px0 <= w * h <= px1:
                probs.append(f"{p.name}: {w}x{h} = {w * h} pixels outside {px0}-{px1}")
            fr = str(info.get("frame_rate") or "0/1")
            try:
                n, dd = fr.split("/") if "/" in fr else (fr, "1")
                fps = float(n) / float(dd)
            except (ValueError, ZeroDivisionError):
                fps = 0
            f0, f1 = rules.get("fps", [0, 1000])
            if not f0 <= fps <= f1:
                probs.append(f"{p.name}: {fps:.1f} fps outside {f0}-{f1}")
    return probs


def make_excerpt(src, dest, seconds):
    """Last `seconds` of approved footage as a separate derived file (the original is only read)."""
    dest = Path(dest)
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-sseof", f"-{seconds:.3f}", "-i",
                        str(src), "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-movflags", "+faststart",
                        str(dest)], capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not dest.is_file():
        raise UploadError("EXCERPT_FAILED", "could not cut the reference excerpt")
    return dest


def make_muted(src, dest):
    """The whole approved footage WITHOUT its sound, as a separate derived file (video stream copied, original only
    read). A whole previous segment is a look/movement reference; its dialogue would invite the model to repeat it."""
    dest = Path(dest)
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-i", str(src), "-map", "0:v:0",
                        "-c:v", "copy", "-an", "-movflags", "+faststart", str(dest)],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not dest.is_file():
        raise UploadError("MUTE_FAILED", "could not make the silent reference copy")
    return dest


def resolve_local(studio, project, slot):
    """Local file for a reference slot, restricted to the project's registered material."""
    pdir = Path(studio.root) / "projects" / project
    src = slot["source"]
    if src == "asset":
        man = json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
        a = next((x for x in man["assets"] if x["asset_id"] == slot["ref"]), None)
        if a is None:
            raise UploadError("NOT_REGISTERED", f"{slot['ref']} is not a registered asset")
        p = pdir / a["path"]
        if not p.is_file() or _sha(p) != a["sha256"]:
            raise UploadError("ASSET_CHANGED", f"{slot['ref']}: file missing or changed since registration")
        return p, a["asset_id"]
    if src == "observation":
        p = (pdir / slot["ref"]).resolve()
        if pdir.resolve() not in p.parents or not p.is_file():
            raise UploadError("NOT_IN_PROJECT", "ending frame must be an evidence file inside the project")
        return p, f"frame:{slot['ref']}"
    if src == "footage":
        p = studio.segments.abs_path(slot["ref"])
        if not p.is_file():
            raise UploadError("NO_FOOTAGE", "approved footage file not found")
        if slot["type"] == "preceding_excerpt":
            secs = float((slot.get("interval") or {}).get("from_end_seconds") or slot.get("seconds") or 3)
            secs = max(2.0, secs)  # documented minimum reference length
            dest = pdir / "derived" / "references" / f"{p.stem}-{_sha(p)[:12]}-tail-{secs:g}s.mp4"
            return make_excerpt(p, dest, secs), f"excerpt:{_sha(p)[:16]}:{secs:g}"
        if slot["type"] == "preceding_segment":
            tail = (slot.get("interval") or {}).get("from_end_seconds")
            if tail:
                # only the end of the previous segment (Robert SEG09 is 30.96 s, over the 30 s reference cap): cut the
                # tail, then drop its sound
                secs = max(2.0, float(tail))
                cut = pdir / "derived" / "references" / f"{p.stem}-{_sha(p)[:12]}-tail-{secs:g}s.mp4"
                dest = pdir / "derived" / "references" / f"{p.stem}-{_sha(p)[:12]}-tail-{secs:g}s-silent.mp4"
                return make_muted(make_excerpt(p, cut, secs), dest), f"silent:{_sha(p)[:16]}:tail{secs:g}"
            dest = pdir / "derived" / "references" / f"{p.stem}-{_sha(p)[:12]}-silent.mp4"
            return make_muted(p, dest), f"silent:{_sha(p)[:16]}"
        return p, f"footage:{_sha(p)[:16]}"
    if src == "frame extracted from the registered footage being repaired":
        # a boundary frame the repair step extracted from the footage it repairs (request._frame_ref); like an
        # observation frame it must be a file inside this project
        p = Path(slot["ref"])
        p = (p if p.is_absolute() else pdir / p).resolve()
        if pdir.resolve() not in p.parents or not p.is_file():
            raise UploadError("NOT_IN_PROJECT", "repair boundary frame must be a file inside the project")
        return p, f"repairframe:{_sha(p)[:16]}"
    if src == "approved footage's own sound (the voice to keep)":
        # voice reference for a re-voicing edit (request._edit_request): a clip cut from approved footage, inside this project
        p = Path(slot["ref"])
        p = (p if p.is_absolute() else pdir / p).resolve()
        if pdir.resolve() not in p.parents or not p.is_file():
            raise UploadError("NOT_IN_PROJECT", "voice reference must be a file inside the project")
        return p, f"voiceref:{_sha(p)[:16]}"
    if src == "delivered clip to upscale":
        # input of a video upscale (provider.RevanaUpscaleProvider): a finished clip inside this project
        p = Path(slot["ref"])
        p = (p if p.is_absolute() else pdir / p).resolve()
        if pdir.resolve() not in p.parents or not p.is_file():
            raise UploadError("NOT_IN_PROJECT", "the clip to upscale must be a file inside the project")
        return p, f"upscalesrc:{_sha(p)[:16]}"
    raise UploadError("BAD_SOURCE", f"unknown reference source {src}")


def ensure_uploaded(studio, client, reg, project, slot, *, model, now=None, synthetic=False):
    """Return the provider URL for one reference slot, uploading (or re-uploading) only when necessary."""
    now = now or datetime.fromisoformat(studio.now_iso())
    path, ref_key = resolve_local(studio, project, slot)
    media = slot["media"]
    rules = reg["models"][model]["fields"][slot.get("rules_field") or {
        "image": "reference_image_urls", "video": "reference_video_urls", "audio": "reference_audio_urls"}[media]] \
        if slot["field"].endswith("_urls") else {"formats": ["jpeg", "png", "webp"], "max_mb": 30,
                                                  "side_px": [300, 6000], "aspect_range": [0.4, 2.5]}
    probs = validate_file(path, media, rules)
    if probs:
        raise UploadError("REFERENCE_INVALID", "; ".join(probs))
    sha = _sha(path)
    row = studio.conn.execute("SELECT * FROM provider_uploads WHERE project=? AND local_sha256=? AND provider=? "
                              "AND status='active' ORDER BY id DESC LIMIT 1", (project, sha, client.provider)).fetchone()
    if row and row["expires_at"] and datetime.fromisoformat(row["expires_at"]) - now > REUSE_MARGIN:
        return row["reference_url"], row["uid"], True
    if row:
        with db.transaction(studio.conn):
            studio.conn.execute("UPDATE provider_uploads SET status='expired' WHERE uid=?", (row["uid"],))
    content = path.read_bytes()
    name = f"{sha[:24]}{path.suffix.lower()}"
    d = client.upload_stream(name, content, CTYPES.get(path.suffix.lower(), "application/octet-stream"),
                             "ai-studio-references")
    hours = reg["endpoints"]["upload_retention_hours"]
    dur = None
    if media in ("video", "audio"):
        dur = float(probe(path).get("duration") or 0)
    with db.transaction(studio.conn):
        uid = f"UP-{studio.conn.execute('SELECT COALESCE(MAX(id),0)+1 FROM provider_uploads').fetchone()[0]:05d}"
        studio.conn.execute(
            "INSERT INTO provider_uploads(uid, project, asset_ref, local_sha256, file_type, file_size, duration_seconds, "
            "provider, provider_path, reference_url, uploaded_at, expires_at, status, synthetic) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'active',?)",
            (uid, project, ref_key, sha, media, len(content), dur, client.provider, d.get("filePath"), d["downloadUrl"],
             now.isoformat(timespec="seconds"), (now + timedelta(hours=hours)).isoformat(timespec="seconds"),
             int(synthetic)))
    return d["downloadUrl"], uid, False


__all__ = ["ensure_uploaded", "validate_file", "image_size", "make_excerpt", "resolve_local", "UploadError"]
