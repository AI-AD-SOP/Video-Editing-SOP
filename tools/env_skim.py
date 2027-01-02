"""Quick environment skim (owner OD-025): one small frame per shot of every APPROVED earlier segment, tiled into one
contact sheet per segment, so Claude can glance at what every location and every character's background looked like
before planning the next segment. Cheap on purpose: no AI, no network, ffmpeg scene cuts only.

Usage:  .venv\\Scripts\\python.exe tools\\env_skim.py <project> <up_to_segment> [--out DIR]
Writes  projects/<project>/continuity/env-skim/SEGnn.png (skips segments already skimmed at the same approved version).
"""
import argparse, json, os, re, sqlite3, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def approved_versions(project):
    db = sqlite3.connect(f"file:{ROOT / 'state' / 'studio.db'}?mode=ro", uri=True)
    q = ("SELECT s.idx, MAX(h.version_no) FROM human_decisions h JOIN segments s ON s.id = h.segment_id "
         "JOIN projects p ON p.id = s.project_id WHERE p.name = ? AND h.decision = 'approved' GROUP BY s.idx")
    return {i: v for i, v in db.execute(q, (project,))}


def cuts(src):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(src), "-vf", "select='gt(scene,0.30)',showinfo", "-an", "-f",
                        "null", "-"], capture_output=True, text=True)
    return [float(m) for m in re.findall(r"pts_time:([\d.]+)", r.stderr)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project"); ap.add_argument("up_to", type=int); ap.add_argument("--out")
    a = ap.parse_args()
    out = Path(a.out) if a.out else ROOT / "projects" / a.project / "continuity" / "env-skim"
    out.mkdir(parents=True, exist_ok=True)
    stamp = out / "versions.json"
    seen = json.loads(stamp.read_text()) if stamp.exists() else {}
    for idx, ver in sorted(approved_versions(a.project).items()):
        if idx >= a.up_to:
            continue
        key = f"SEG{idx:02d}"
        if seen.get(key) == ver and (out / f"{key}.png").exists():
            continue
        src = ROOT / "projects" / a.project / "footage" / f"seg-{idx:02d}" / f"v{ver}.mp4"
        times = [0.4] + [t + 0.4 for t in cuts(src)]
        sel = "+".join(f"between(t\\,{t:.3f}\\,{t + 0.04:.3f})" for t in times)
        n = len(times)
        vf = f"select='{sel}',scale=150:-1,tile={n}x1"   # no drawtext: it needs fontconfig, absent on Windows
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", vf, "-frames:v", "1", "-fps_mode", "vfr",
                        str(out / f"{key}.png")], check=True)
        seen[key] = ver
        print(key, f"v{ver}", n, "shots")
    stamp.write_text(json.dumps(seen, indent=1))
    print("skim sheets in", out)


if __name__ == "__main__":
    sys.exit(main())
