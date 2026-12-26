"""Local transition previews (FFmpeg) and ending-frame extraction.

make_transition_preview() joins the END interval of the preceding segment and the START interval of the following
segment into one review file, with a DIRECT CUT (no crossfade, no added transition). Originals are only read; their
hashes are checked before and after. Output goes to projects/<p>/derived/previews/ and never overwrites a file.
A manifest beside the preview records sources, hashes, windows and the method ("technical_media_inspection").
The preview is for a human (and, from Phase 9, the multimodal reviewer). It does not judge continuity itself.
"""

import hashlib
import json
import subprocess
from pathlib import Path

from ..research.media import _tool, probe
from .observations import ContinuityError


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _run(args):
    r = subprocess.run(args, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise ContinuityError("FFMPEG_FAILED", (r.stderr or "")[-600:])
    return r


def _media(path):
    info = probe(Path(path))
    if not info.get("width") or not info.get("height"):
        raise ContinuityError("NOT_A_VIDEO", f"{path} has no video stream")
    return {"duration": float(info.get("duration") or 0), "width": int(info["width"]), "height": int(info["height"]),
            "has_audio": bool(info.get("has_audio"))}


def suggest_windows(plan, segment_index):
    """Inspection windows from the plan: the last shot of the previous segment and the first shot of the next,
    each clamped to 1.5-5 s (configurable on the command line)."""
    segs = {g["index"]: g for g in plan["segments"]}
    shots = {s["shot_id"]: s for s in plan["shots"]}
    prev_last = shots[segs[segment_index - 1]["shot_ids"][-1]]
    next_first = shots[segs[segment_index]["shot_ids"][0]]
    clamp = lambda x: max(1.5, min(5.0, float(x)))  # noqa: E731
    return clamp(prev_last["timing"]["estimated_seconds"]), clamp(next_first["timing"]["estimated_seconds"])


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 1000):
        p = path.with_name(f"{path.stem}-{i}{path.suffix}")
        if not p.exists():
            return p
    raise ContinuityError("TOO_MANY_PREVIEWS", str(path))


def make_transition_preview(prev_file, next_file, out_dir, *, tail_seconds=3.0, head_seconds=3.0, label="preview",
                            extra=None):
    prev_file, next_file, out_dir = Path(prev_file), Path(next_file), Path(out_dir)
    before = {str(prev_file): _sha(prev_file), str(next_file): _sha(next_file)}
    a, b = _media(prev_file), _media(next_file)
    tail = min(float(tail_seconds), a["duration"])
    head = min(float(head_seconds), b["duration"])
    out_dir.mkdir(parents=True, exist_ok=True)
    out = _unique(out_dir / f"{label}.mp4")
    w, h = a["width"], a["height"]
    args = [_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, a['duration'] - tail):.3f}",
            "-t", f"{tail:.3f}", "-i", str(prev_file), "-t", f"{head:.3f}", "-i", str(next_file)]
    n = 2
    audio_in = []
    for i, m in enumerate((a, b)):
        if m["has_audio"]:
            audio_in.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
        else:  # silent stand-in so the cut can be heard as a cut (never invented sound)
            args += ["-f", "lavfi", "-t", f"{(tail if i == 0 else head):.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
            audio_in.append(f"[{n}:a]anull[a{i}]")
            n += 1
    fc = (f"[0:v]scale={w}:{h},setsar=1,fps=30,format=yuv420p[v0];[1:v]scale={w}:{h},setsar=1,fps=30,format=yuv420p[v1];"
          + ";".join(audio_in) + ";[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]")
    args += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "23", "-c:a", "aac", "-movflags", "+faststart", str(out)]
    _run(args)
    after = {str(prev_file): _sha(prev_file), str(next_file): _sha(next_file)}
    if before != after:
        raise ContinuityError("SOURCE_CHANGED", "a source file changed while building the preview")
    manifest = {"preview": out.name, "sha256": _sha(out), "method": "technical_media_inspection",
                "edit": "direct cut (no crossfade or added transition)",
                "sources": [{"file": str(prev_file), "sha256": before[str(prev_file)], "window": f"last {tail:.2f}s"},
                            {"file": str(next_file), "sha256": before[str(next_file)], "window": f"first {head:.2f}s"}],
                "cut_at_seconds": round(tail, 3), "inspect": ["visual cut", "character continuity", "movement",
                                                              "wardrobe", "environment", "props", "product",
                                                              "dialogue boundary", "audio continuity", "lighting",
                                                              "overall coherence"],
                "note": "Review aid only. Continuity is judged by a person (and from Phase 9 the multimodal engine).",
                **(extra or {})}
    out.with_suffix(".json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return {**manifest, "preview": str(out), "manifest": str(out.with_suffix(".json"))}


def extract_frame(video, out_png, *, from_end=True, offset=0.05):
    """Extract one frame (the last by default) as PNG evidence. Never overwrites."""
    video, out_png = Path(video), Path(out_png)
    if out_png.exists():
        raise ContinuityError("EXISTS", f"{out_png} already exists")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    # from the end: when the audio track runs slightly longer than the video, a tiny offset lands after the last
    # picture, so step back until a frame is found (still the last frame(s) of the clip)
    for off in ((offset, 0.1, 0.2, 0.35, 0.5) if from_end else (offset,)):
        pos = ["-sseof", f"-{off}"] if from_end else ["-ss", f"{off}"]
        _run([_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", *pos, "-i", str(video), "-frames:v", "1",
              "-update", "1", str(out_png)])
        if out_png.is_file():
            break
    if not out_png.is_file():
        raise ContinuityError("NO_FRAME", "no frame was extracted")
    return {"ref": str(out_png), "sha256": _sha(out_png)}


def make_test_clip(path, *, seconds=4.0, size="270x480", color="testsrc2", tone=440, with_audio=True):
    """Local technical test clip (lavfi test pattern + sine). Free; no AI, no network. For tests and demos only."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    args = [_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
            f"{color}=size={size}:rate=30:duration={seconds}"]
    if with_audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency={tone}:duration={seconds}"]
    args += ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p"]
    args += (["-c:a", "aac", "-shortest"] if with_audio else [])
    _run(args + [str(path)])
    return path


__all__ = ["make_transition_preview", "extract_frame", "suggest_windows", "make_test_clip"]
