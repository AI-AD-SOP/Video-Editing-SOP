"""Result retrieval and technical validation.

Result URLs come only from the provider's task record. Each must be https on an allow-listed result host; the key goes
only to Revana's own content address and never to the file host. Files are written atomically under a unique versioned
name, size-capped, fingerprinted and probed with FFprobe. Provider files are never treated as storage: the downloaded
original is the record.

Technical validation compares the actual file with the AUTHORIZED request: decodable, video stream, audio stream
when audio was requested, duration, short side for the resolution, aspect ratio, frame rate. A technical pass says
nothing about visual quality, continuity, exact dialogue or acting (Phase 9).
"""

from pathlib import Path

from ..research.media import probe

RES_SHORT_SIDE = {"480p": 480, "720p": 720, "1080p": 1080, "4k": 2160}
MAX_BYTES = 800 * 1024 * 1024


def technical_check(path, *, requested):
    """Returns {"passed", "issues", "properties"} - never raises for media problems."""
    p = Path(path)
    out = {"passed": False, "issues": [], "properties": {}, "note": "technical properties only; not a quality check"}
    if not p.is_file() or p.stat().st_size == 0:
        out["issues"].append("file missing or empty")
        return out
    try:
        info = probe(p)
    except Exception as e:  # noqa: BLE001
        out["issues"].append(f"not decodable by FFprobe ({type(e).__name__})")
        return out
    w, h = int(info.get("width") or 0), int(info.get("height") or 0)
    dur = float(info.get("duration") or 0)
    fr = str(info.get("frame_rate") or "0/1")
    try:
        n, d = fr.split("/") if "/" in fr else (fr, "1")
        fps = float(n) / float(d)
    except (ValueError, ZeroDivisionError):
        fps = 0.0
    out["properties"] = {"width": w, "height": h, "duration": dur, "fps": round(fps, 3),
                         "has_audio": bool(info.get("has_audio")), "bytes": p.stat().st_size}
    if not w or not h:
        out["issues"].append("no video stream")
    else:
        want_short = RES_SHORT_SIDE.get(requested.get("resolution"))
        if want_short and abs(min(w, h) - want_short) > 0.05 * want_short:
            out["issues"].append(f"short side {min(w, h)}px does not match {requested['resolution']}")
        ar = requested.get("aspect_ratio")
        if ar and ":" in ar:
            a, b = (float(x) for x in ar.split(":"))
            if abs((w / h) - (a / b)) > 0.02 * (a / b):
                out["issues"].append(f"aspect {w}x{h} does not match {ar}")
    req_d = requested.get("duration")
    if isinstance(req_d, int) and req_d > 0:
        if abs(dur - req_d) > 0.75:
            out["issues"].append(f"duration {dur:.2f}s differs from the requested {req_d}s")
    elif req_d == -1 and not 0 < dur <= 30.5:
        out["issues"].append(f"automatic duration {dur:.2f}s outside the documented 4-30 s")
    if fps and not 20 <= fps <= 61:
        out["issues"].append(f"frame rate {fps:.2f} is unusual")
    if requested.get("generate_audio") and not info.get("has_audio"):
        out["issues"].append("audio was requested but the file has no audio stream")
    out["passed"] = not out["issues"]
    return out


def fetch_result(client, transport, url, dest, *, reg):
    """Download one provider result to dest. Returns bytes written. Raises TransportError / RevanaApiError."""
    key = client.result_key(url)
    return transport.download(url, Path(dest), max_bytes=MAX_BYTES, **({"key": key} if key else {}))


__all__ = ["technical_check", "fetch_result", "MAX_BYTES"]
