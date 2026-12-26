"""Local advertisement media ingestion (owner-supplied videos, e.g. Resilia ads saved by the owner).

ingest_local_video():
  1. fingerprints the file, ffprobes duration/dimensions/audio streams (technical metadata only),
  2. extracts sampled frames every N seconds into knowledge/advertising/media/<collection>/<sha12>/frames/,
  3. registers a source + ad record at inspection level 'metadata_only' (honest: nobody has looked yet).
confirm_frame_review() upgrades the ad to 'sampled_frames' only after frames were actually viewed (by Claude reading the
images or by a human), recording how many. Audio content is NOT analysed here (no speech/music understanding);
ffmpeg silence detection gives technical silence intervals only.
Media files are git-ignored (large, third-party copyrighted); only analytical records go into the database.
"""

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .. import db
from .store import ResearchError


def _tool(name):
    found = shutil.which(name)
    if found:
        return found
    pattern = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\\" + name + ".exe")
    hits = glob.glob(pattern)
    if hits:
        return hits[0]
    mac = Path("/opt/homebrew/opt/ffmpeg-full/bin") / name      # apps opened from the Dock may miss Homebrew's PATH
    if mac.is_file():
        return str(mac)
    raise ResearchError("TOOL_MISSING", f"{name} not found (FFmpeg is required for local video ingestion)")


def probe(path: Path) -> dict:
    out = subprocess.run([_tool("ffprobe"), "-v", "error", "-show_entries",
                          "format=duration:stream=codec_type,width,height,r_frame_rate", "-of", "json", str(path)],
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise ResearchError("PROBE_FAILED", out.stderr.strip()[:300] or "ffprobe failed (file unreadable?)")
    data = json.loads(out.stdout)
    vids = [s for s in data.get("streams", []) if s.get("codec_type") == "video"]
    auds = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    v = vids[0] if vids else {}
    return {"duration": float(data.get("format", {}).get("duration", 0) or 0), "width": v.get("width"),
            "height": v.get("height"), "frame_rate": v.get("r_frame_rate"), "has_audio": bool(auds)}


def silence_intervals(path: Path, noise_db=-35, min_seconds=0.6):
    out = subprocess.run([_tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path), "-af",
                          f"silencedetect=noise={noise_db}dB:d={min_seconds}", "-f", "null", "-"],
                         capture_output=True, text=True, timeout=300)
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", out.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", out.stderr)]
    return [[round(s, 2), round(e, 2)] for s, e in zip(starts, ends)]


def ingest_local_video(store, file, *, advertiser, collection=None, every_seconds=1.0, ad_identifier=None,
                       permission_note="owner-supplied for internal creative analysis only"):
    path = Path(file)
    if not path.is_file():
        raise ResearchError("MEDIA_MISSING", f"not found: {file}")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    meta = probe(path)
    root = Path(store.studio.root)
    frame_dir = root / "knowledge" / "advertising" / "media" / (collection or "uncategorised") / sha[:12] / "frames"
    frame_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run([_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-i", str(path), "-vf",
                    f"fps=1/{every_seconds},scale=480:-2", str(frame_dir / "t%04d.jpg")], check=True, timeout=600)
    frames = sorted(frame_dir.glob("t*.jpg"))
    silences = silence_intervals(path) if meta["has_audio"] else []
    src = store.find_source(f"file://{sha}") or store.add_source(
        url=f"file://{sha}", title=f"Local video: {path.name}", source_type="proprietary", accessed_on=store.studio.today(),
        access_status="full_text", reliability="high", publisher=advertiser,
        reliability_note=f"Owner-supplied local file ({permission_note}); sha256 {sha}")
    with db.transaction(store.conn):
        store.conn.execute("UPDATE research_sources SET collection=?, priority=? WHERE uid=?",
                           (collection, 1 if collection else 0, src["uid"]))
    existing = store.conn.execute("SELECT uid FROM ad_records WHERE local_media_sha256=?", (sha,)).fetchone()
    if existing:
        ad_uid = existing["uid"]
    else:
        ad = store.add_ad(source_uid=src["uid"], advertiser=advertiser, inspection_level="metadata_only",
                          inspection_notes=(f"Local file probed (duration {meta['duration']:.1f}s, {meta['width']}x{meta['height']}, "
                                            f"audio stream: {meta['has_audio']}); {len(frames)} frames extracted every "
                                            f"{every_seconds}s, NOT YET REVIEWED. Audio content not analysed."),
                          ad_identifier=ad_identifier or f"file://{sha}", duration_seconds=meta["duration"],
                          ad_format=f"{meta['width']}x{meta['height']}")
        ad_uid = ad["uid"]
        with db.transaction(store.conn):
            store.conn.execute("UPDATE ad_records SET collection=?, local_media_path=?, local_media_sha256=? WHERE uid=?",
                               (collection, str(path), sha, ad_uid))
    return {"ad_uid": ad_uid, "source_uid": src["uid"], "sha256": sha, "metadata": meta, "frames": len(frames),
            "frame_dir": str(frame_dir.relative_to(root)), "technical_silences": silences,
            "next_step": "view the frames, then confirm_frame_review() and add time-coded observations"}


def confirm_frame_review(store, ad_uid, *, frames_reviewed, reviewer, notes):
    """Upgrade inspection level only after frames were actually viewed."""
    if frames_reviewed <= 0 or not str(notes).strip():
        raise ResearchError("INSPECTION_OVERSTATED", "state how many frames were actually reviewed and by whom")
    ad = store.get("ad_records", ad_uid)
    with db.transaction(store.conn):
        store.conn.execute("UPDATE ad_records SET inspection_level='sampled_frames', inspection_notes=?, updated_at=? "
                           "WHERE uid=?", (ad["inspection_notes"] + f" | REVIEWED: {frames_reviewed} frames by {reviewer}: "
                                           f"{notes}", store.studio.now_iso(), ad_uid))
        store.learning._audit("ad_records", ad_uid, "frame_review", {"frames": frames_reviewed, "reviewer": reviewer}, reviewer)
    return store.get("ad_records", ad_uid)
