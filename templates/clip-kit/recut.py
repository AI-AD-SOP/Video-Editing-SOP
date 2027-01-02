"""Free local re-cut of a clip: picture and sound are cut separately, so voice-over pictures can follow the words.
Usage: recut.py <n> <spec.json> "<reason>"   spec = {"video": [[from, to, crop?, file?], ...], "audio": [[from, to, null, file?], ...]}  (source seconds; crop = [x, y, w] as 0-1 of the
frame or null; file = another footage file, relative to the project, default the newest version); picture from > to = played backwards
Registers the result as the clip's next version."""
import json, subprocess, sys
from pathlib import Path
F = Path(__file__).resolve().parent; P = F.parent
n, spec, why = int(sys.argv[1]), json.load(open(sys.argv[2])), sys.argv[3]
src = sorted((P / "footage" / f"seg-{n:02d}").glob("v*.mp4"), key=lambda p: int(p.stem[1:]))[-1]
fr = lambda t: round(t * 24)
files = [src]
def inp(e):   # input number of an entry's file
    f = P / e[3] if len(e) > 3 and e[3] else src
    if f not in files: files.append(f)
    return files.index(f)
fc, dv = "", 0
for i, e in enumerate(spec["video"]):
    a, b, c = e[0], e[1], e[2] if len(e) > 2 else None
    back = ",reverse" if a > b else ""; a, b = min(a, b), max(a, b)
    crop = f",crop=iw*{c[2]}:ih*{c[2]}:iw*{c[0]}:ih*{c[1]},scale=720:1280:flags=lanczos" if c else ""
    fc += f"[{inp(e)}:v]trim=start_frame={fr(a)}:end_frame={fr(b)},setpts=PTS-STARTPTS{back}{crop},setsar=1,format=yuv420p[v{i}];"; dv += (fr(b) - fr(a)) / 24
da = sum(e[1] - e[0] for e in spec["audio"]); print(f"picture {dv:.3f}s sound {da:.3f}s"); assert abs(dv - da) < .045, "picture and sound lengths differ"
for i, e in enumerate(spec["audio"]):
    a, b = e[:2]
    fc += f"[{inp(e)}:a]atrim={a}:{b},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,afade=t=in:d=0.006,afade=t=out:st={b - a - .006:.4f}:d=0.006[a{i}];"
nv, na = len(spec["video"]), len(spec["audio"])
fc += "".join(f"[v{i}]" for i in range(nv)) + f"concat=n={nv}[v];" + "".join(f"[a{i}]" for i in range(na)) + f"concat=n={na}:v=0:a=1,apad[a]"
out = F / "work"; out.mkdir(exist_ok=True); out = out / f"recut{n:02d}.mp4"
subprocess.run(["ffmpeg", "-v", "error", "-y", *[x for f in files for x in ("-i", str(f))], "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", f"{dv:.4f}", "-c:v", "libx264", "-crf", "12", "-preset", "slow", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", str(out)], check=True)
subprocess.run([sys.executable, str(F / "register_local.py"), str(n), str(out), src.stem[1:], ",".join(map(str, files)), why], check=True)
