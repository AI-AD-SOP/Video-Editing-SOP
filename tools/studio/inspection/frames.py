"""Targeted frame extraction and timestamped contact sheets (item 4).

Sampling is deliberate, not exhaustive: uniform samples, first/last frames, frames around planned and detected
boundaries, and denser sampling inside suspicious intervals. Full extraction is available when justified (`full=True`).
Each extracted frame keeps its link: frame id -> exact timestamp + frame index -> source file SHA-256 -> version.
The manifest records actual coverage (frames extracted / frames in the file). Extraction is NOT inspection: a frame
only counts as reviewed when a review record lists it (studio.inspection.review).
"""

import json
from pathlib import Path

from . import media


def _snap(t, fps, duration, total=None):
    import math
    last = (total - 1) if total else max(0, math.floor(duration * fps + 1e-6) - 1)
    return min(last, max(0, int(round(t * fps))))


def plan_samples(duration, fps, *, every=1.0, boundaries=(), suspicious=(), dense_fps=4.0, around=0.25, edge=True,
                 max_frames=160, full=False, total_frames=None):
    """Return [{"n": frame_index, "t": seconds, "reasons": [...]}] sorted by time, at most max_frames (unless full)."""
    fps = fps or 24.0
    picks = {}

    def add(t, why):
        n = _snap(t, fps, duration, total_frames)
        picks.setdefault(n, set()).add(why)

    if full:
        for n in range(total_frames or int(duration * fps + 1e-6)):
            add(n / fps, "full_extraction")
    else:
        if edge:
            add(0, "first_frame")
            add(duration, "last_frame")
        t = 0.0
        while every and t < duration:
            add(t, "uniform")
            t += every
        for b in boundaries:
            bt = b["t"] if isinstance(b, dict) else b
            why = (b.get("why") if isinstance(b, dict) else None) or "boundary"
            for dt in (-around, -1 / fps, 0.0, 1 / fps, around):
                add(bt + dt, why)
        for iv in suspicious:
            s, e = (iv["start"], iv["end"]) if isinstance(iv, dict) else iv
            why = (iv.get("why") if isinstance(iv, dict) else None) or "suspicious_interval"
            t = s
            while t <= e:
                add(t, why)
                t += 1 / dense_fps
            add(e, why)
    rows = [{"n": n, "t": round(n / fps, 4), "reasons": sorted(r)} for n, r in sorted(picks.items())]
    if not full and len(rows) > max_frames:   # keep every boundary/suspicious frame; thin the uniform ones
        keep = [r for r in rows if r["reasons"] != ["uniform"]]
        uni = [r for r in rows if r["reasons"] == ["uniform"]]
        room = max(0, max_frames - len(keep))
        step = max(1, len(uni) // room) if room else len(uni) + 1
        rows = sorted(keep + uni[::step][:room], key=lambda r: r["n"])
    return rows


def _select(ns):  # call with -reinit_filter 0: a colour-tag change inside a joined clip restarts n
    return "select='" + "+".join(f"eq(n\\,{n})" for n in ns) + "'"


def extract(video, samples, out_dir, *, version=None, project=None, segment_index=None, batch=60, thumb_width=None):
    """Extract the sampled frames as PNG evidence into out_dir (a new folder). Returns the manifest (also saved)."""
    video, out_dir = Path(video), Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise media.InspectionError("EXISTS", f"{out_dir} already holds evidence; frames are never overwritten")
    out_dir.mkdir(parents=True, exist_ok=True)
    src_sha = media.sha256(video)
    info = media.probe(video)
    frames = []
    for b in range(0, len(samples), batch):
        chunk = samples[b:b + batch]
        vf = _select([s["n"] for s in chunk]) + (f",scale={thumb_width}:-2" if thumb_width else "")
        media.ffmpeg("-v", "error", "-reinit_filter", "0", "-i", str(video), "-vf", vf, "-fps_mode", "passthrough",
                     str(out_dir / f"b{b // batch:02d}_%04d.png"))
        got = sorted(out_dir.glob(f"b{b // batch:02d}_*.png"))
        if len(got) != len(chunk):
            raise media.InspectionError("EXTRACTION_MISMATCH", f"expected {len(chunk)} frames, got {len(got)}")
        for s, f in zip(chunk, got):
            fid = f"F{len(frames) + 1:04d}"
            final = out_dir / f"{fid}_n{s['n']:05d}_t{s['t']:08.3f}.png"
            f.rename(final)
            frames.append({"id": fid, "n": s["n"], "t": s["t"], "reasons": s["reasons"], "file": final.name,
                           "sha256": media.sha256(final)})
    total = None
    if info.get("video") and info["video"].get("frames"):
        total = info["video"]["frames"]
    elif info.get("duration") and info.get("video", {}).get("fps"):
        total = int(round(info["duration"] * info["video"]["fps"]))
    manifest = {"kind": "frame_extraction", "source": str(video), "source_sha256": src_sha, "project": project,
                "segment_index": segment_index, "version_no": version, "fps": (info.get("video") or {}).get("fps"),
                "frames": frames,
                "coverage": {"frames_extracted": len(frames), "frames_in_file": total,
                             "fraction": round(len(frames) / total, 4) if total else None,
                             "statement": (f"{len(frames)} of {total} decoded frames were extracted "
                                           f"({(len(frames) / total if total else 0):.1%}). Extraction is not review: "
                                           "only frames listed in a review record were actually looked at.")}}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def contact_sheets(video, samples, out_dir, *, cols=4, rows=3, width=160, prefix="sheet"):
    """Timestamped contact sheets (internal inspection images, never footage). Each tile shows its source time."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if list(out_dir.glob(f"{prefix}_*.png")):
        raise media.InspectionError("EXISTS", f"contact sheets already exist in {out_dir}")
    label = media.drawtext("%{pts\\:flt}s", size=12)
    per = cols * rows
    # one ffmpeg call per sheet: a single select over every sample becomes too long for ffmpeg on long or repaired
    # clips (it failed with 'Cannot allocate memory' at ~100 samples)
    for i in range(0, len(samples), per):
        vf = _select([s["n"] for s in samples[i:i + per]]) + f",scale={width}:-2" + (f",{label}" if label else "") + \
             f",tile={cols}x{rows}"
        media.ffmpeg("-v", "error", "-reinit_filter", "0", "-i", str(video), "-vf", vf, "-fps_mode", "passthrough", "-frames:v", "1",
                     str(out_dir / f"{prefix}_{i // per + 1:02d}.png"))
    sheets = []
    for i, f in enumerate(sorted(out_dir.glob(f"{prefix}_*.png"))):
        tiles = samples[i * per:(i + 1) * per]
        sheets.append({"file": f.name, "sha256": media.sha256(f), "tiles": [{"n": s["n"], "t": s["t"]} for s in tiles],
                       "layout": f"{cols}x{rows}, left-to-right then top-to-bottom", "labelled": bool(label)})
    return sheets


__all__ = ["plan_samples", "extract", "contact_sheets"]
