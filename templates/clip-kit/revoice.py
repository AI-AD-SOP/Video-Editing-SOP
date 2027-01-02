"""Give a voice-over in one clip its character's approved voice (free, local; Seed-VC keeps words, timing and intonation).
Usage: revoice.py <clip mp4> <voice wav> <out wav> <from-to> [<from-to> ...]   ranges = spans with speech; everything between them stays the original sound."""
import json, subprocess, sys
from pathlib import Path
src, voice, out, *spans = sys.argv[1:]
out = Path(out); W = out.parent; jobs, S = [], [tuple(map(float, s.split("-"))) for s in spans]
run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], check=True)
db = lambda f, a=0, t=999: float(subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(a), "-t", str(t), "-i", str(f), "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr.split("mean_volume:")[1].split()[0])
for i, (a, b) in enumerate(S):
    run("-i", src, "-af", f"atrim={a}:{b},asetpts=PTS-STARTPTS", "-ac", 1, "-ar", 44100, W / f"{out.stem}_s{i}.wav")
    jobs.append({"source": str(W / f"{out.stem}_s{i}.wav"), "target": voice, "output": str(W / f"{out.stem}_c{i}.wav")})
(W / f"{out.stem}_jobs.json").write_text(json.dumps(jobs))
subprocess.run([sys.executable, "tools/voice_convert.py", "batch", str(W / f"{out.stem}_jobs.json"), "--keep-intonation"], check=True)
mute = "*".join(f"(1-clip((t-{a})/0.02,0,1)*clip(({b}-t)/0.02,0,1))" for a, b in S)
fc = f"[0:a]aresample=48000,aformat=channel_layouts=stereo,volume='{mute}':eval=frame[o];"
for i, (a, b) in enumerate(S):
    g = db(W / f"{out.stem}_s{i}.wav") - db(W / f"{out.stem}_c{i}.wav")      # same loudness as the speech it replaces
    fc += f"[{i + 1}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{b - a},volume={g:.2f}dB,afade=t=in:d=0.02,afade=t=out:st={b - a - .02:.3f}:d=0.02,adelay={round(a * 1000)}:all=1[c{i}];"
fc += "[o]" + "".join(f"[c{i}]" for i in range(len(S))) + f"amix=inputs={len(S) + 1}:normalize=0:duration=first[a]"
run("-i", src, *[x for j in jobs for x in ("-i", j["output"])], "-filter_complex", fc, "-map", "[a]", out)
print("DONE", out)
