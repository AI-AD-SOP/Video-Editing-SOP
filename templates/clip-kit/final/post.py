"""Finish one of the three videos: join hook k + body, then captions, mistake cards, notes, badge, insets and censor tones.
Usage: post.py <hook 1|2|3> join | words | burn      (config.json holds every measured time; nothing is guessed here)
config: {"clips": [[clip, version], ...], "hooks": {"1": [from, to], ...}, "body_from": s, "trim": {"<clip>": [from, to]},
         "censor": [[clip, from_s, to_s], ...], "cards": [[clip, from_s, to_s, top, text], ...],
         "notes": [[clip, from_s, to_s, text, y], ...], "pics": [[clip, from_s, to_s, file, x, y, w], ...]}   (clip-relative seconds)"""
import json, re, subprocess, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent; P = HERE.parents[1]; OUT = HERE / "out"
sys.path.insert(0, str(HERE)); import captions as C
k, step = sys.argv[1], sys.argv[2]
cfg = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
base, FPS = OUT / f"base{k}.mp4", 24
W, H = 720, 1280
CENSORED = {"[bleep]": "****", "[bleep].": "****.", "[bleep]ers,": "****ers,", "[bleep]ers": "****ers"}


def run(a): subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], check=True)
def dur(f): return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)], capture_output=True, text=True, check=True).stdout)


def pieces():
    """[(clip, file, from, to)] in playing order."""
    out = []
    for c, v in cfg["clips"]:
        f = P / cfg.get("files", {}).get(str(c), f"footage/seg-{c:02d}/v{v}.mp4")   # "files": a free picture fix laid over an approved clip
        a, b = cfg.get("trim", {}).get(str(c), [0, dur(f)])
        if c == 1:
            out += [(1, f, *cfg["hooks"][k]), (1, f, cfg["body_from"], b)]
        else:
            out.append((c, f, a, b))
    return [(c, f, round(a * FPS) / FPS, round(b * FPS) / FPS) for c, f, a, b in out]


def at(clip, t, ps):
    """clip-relative time -> time in the joined video, or None when that part is not in this video."""
    x = 0
    for c, _, a, b in ps:
        if c == clip and a - 1e-6 <= t <= b + 1e-6:
            return x + t - a
        x += b - a
    return None


def join():
    ps, a, f = pieces(), [], ""
    for i, (c, src, s, e) in enumerate(ps):
        g = cfg.get("gain_db", {}).get(str(c), 0); a += ["-i", src]
        z = "".join(f"[w{i}{n}];[w{i}{n}]split[x{i}{n}][y{i}{n}];[y{i}{n}]crop={w}:{h}:{x}:{y},scale={W}:{H},setsar=1[q{i}{n}];[x{i}{n}][q{i}{n}]overlay=enable='between(t,{p - s:.3f},{q - s:.3f})'"
                    for n, (cc, p, q, x, y, w, h) in enumerate(cfg.get("zooms", [])) if cc == c)   # clip-relative punch-in
        z += "".join(f"[g{i}{n}];[g{i}{n}]split[h{i}{n}][k{i}{n}];[k{i}{n}]scale=w='2*trunc({W}*(1+{amt}*clip((t-{p - s:.3f})/{q - p:.3f},0,1)))':h='2*trunc({H}*(1+{amt}*clip((t-{p - s:.3f})/{q - p:.3f},0,1)))':eval=frame,"
                     f"crop={2 * W}:{2 * H},scale={W}:{H},setsar=1[l{i}{n}];[h{i}{n}][l{i}{n}]overlay=enable='between(t,{p - s:.3f},{q - s:.3f})'"
                     for n, (cc, p, q, amt) in enumerate(cfg.get("pushes", [])) if cc == c)   # slow push-in on a still shot
        f += (f"[{i}:v]trim={s}:{e},setpts=PTS-STARTPTS,fps={FPS},scale={W}:{H},setsar=1,format=yuv420p{z}[v{i}];"
              f"[{i}:a]atrim={s}:{e},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,volume={g}dB,afade=t=in:d=0.008,afade=t=out:st={e - s - .008}:d=0.008[a{i}];")
    f += "".join(f"[v{i}][a{i}]" for i in range(len(ps))) + f"concat=n={len(ps)}:v=1:a=1[v][j];[j]volume={cfg.get('master_db', 0)}dB,alimiter=limit=0.84:level=false[a]"
    run([*a, "-filter_complex", f, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "14", "-preset", "medium", "-c:a", "aac", "-b:a", "256k", base])
    x = 0
    for c, _, s, e in ps:
        print(f"clip {c}: {x:.2f}-{x + e - s:.2f}"); x += e - s


def script():
    L = [l for l in json.loads(C.LEDGER.read_text(encoding="utf-8"))["lines"] if l["line_id"] not in {f"L00{j}" for j in "123" if j != k}]
    out = []
    for l in L:
        for w in l["text"].split():
            if C.norm(w): out.append((l["line_id"], CENSORED.get(w, w), C.norm(w)))
    return out


def words():
    from studio.inspection import transcribe
    wav = OUT / f"mix{k}.wav"; run(["-i", base, "-ac", "1", "-ar", "16000", wav])
    r = transcribe.get("faster-whisper", C.ROOT).transcribe(wav)
    hw = [[w["start"], w["end"], w["word"].strip()] for s in r["segments"] for w in s["words"]]
    (OUT / f"words{k}.json").write_text(json.dumps(hw), encoding="utf-8")
    sw = script(); import difflib
    for op, a, b, c, d in difflib.SequenceMatcher(None, [w[2] for w in sw], [C.norm(w[2]) for w in hw], autojunk=False).get_opcodes():
        if op != "equal": print(op, f"{hw[min(c, len(hw) - 1)][0]:.1f}s script:", " ".join(w[1] for w in sw[a:b]), "| heard:", " ".join(w[2] for w in hw[c:d]))


def cards(ws):
    """1-3 words a card, never across a sentence or comma (reference style)."""
    out, cur = [], []
    for w in ws:
        if cur and (w[0][0] != cur[-1][0][0] or len(cur) == 3 or len(" ".join(x[0][1] for x in cur + [w])) > 18 or re.search(r"[.,?!:]$", cur[-1][0][1])):
            out.append(cur); cur = []
        cur.append(w)
    return out + [cur]


def ts(t): cs = round(max(t, 0) * 100); return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def burn():
    ps, total = pieces(), dur(base)
    hw = json.loads((OUT / f"words{k}.json").read_text(encoding="utf-8")); sw = script(); t = C.align(sw, hw)
    est = C.estimate(sw, t) if any(x is None for x in t) else []
    for e in est: print("estimated time:", e)
    cs = cards(list(zip(sw, t))); ev = []
    mv = [(at(c, a, ps), at(c, b, ps), y) for c, a, b, y in cfg.get("cap_moves", [])]   # shots where the usual caption height covers the product or a sign
    for i, c in enumerate(cs):
        a = c[0][1][0]; nxt = cs[i + 1][0][1][0] if i + 1 < len(cs) else total - cfg.get("endcard_s", 0) - .04   # one frame early: never over the closing card
        b = min(max(c[-1][1][1] + .25, a + .3), nxt)
        ev.append(f"Dialogue: 0,{ts(a)},{ts(b)},Cap,,0,0,0,,{{\\pos({W // 2},{next((y for p, q, y in mv if p <= (a + b) / 2 < q), cfg.get('cap_y', 976))})}}{' '.join(x[0][1] for x in c)}")
    for c, a, b, top, text in cfg.get("cards", []):
        x, y = at(c, a, ps), at(c, b, ps)
        ev += [f"Dialogue: 1,{ts(x)},{ts(y)},Card,,0,0,0,,{{\\pos({W // 2},{top})\\fs40}}{text.split('|')[0]}", *(f"Dialogue: 1,{ts(x)},{ts(y)},Card,,0,0,0,,{{\\pos({W // 2},{top + 92 + 62 * j})\\fs46}}{l}" for j, l in enumerate(text.split("|")[1:]))]
    for c, a, b, text, y in cfg.get("notes", []):
        x, z = at(c, a, ps), at(c, b, ps); ev.append(f"Dialogue: 2,{ts(x)},{ts(z)},Note,,0,0,0,,{{\\pos({W // 2},{y})}}{text}")
    st = "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
    f = cfg.get("font", "Century Gothic")
    ass = OUT / f"text{k}.ass"
    ass.write_text("\n".join(["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]", st,
        f"Style: Cap,{f},50,&H0000F5FF,&H0,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,1,5,30,30,0,1",
        "Style: Card,Arial Narrow,46,&H00000000,&H0,&H0022EEFF,&H0,-1,0,0,0,100,100,0,0,3,14,0,5,10,10,0,1",
        "Style: Note,Segoe UI,30,&H00FFFFFF,&H0,&H00000000,&H0,0,0,0,0,100,100,0,0,1,1.5,0,5,20,20,0,1", "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", *ev]).replace("Style: Cap,", "Style: Cap,").replace(",5,30,30,0,1\nStyle: Card", ",5,30,30,0,1\nStyle: Card"), encoding="utf-8")
    ins, fc, last = ["-i", base], "", "0:v"
    for j, (c, a, b, file, x, y, w) in enumerate(cfg.get("pics", []), 1):
        ins += ["-loop", "1", "-t", total, "-i", P / file]; s, e = at(c, a, ps), at(c, b, ps)
        fc += f"[{j}:v]scale={w}:-1,format=rgba[p{j}];[{last}][p{j}]overlay={x}:{y}:enable='between(t,{s:.3f},{e:.3f})':shortest=0[o{j}];"; last = f"o{j}"
    rel = ass.relative_to(C.ROOT).as_posix()
    fc += f"[{last}]ass={rel}[v];"
    cen = [(at(c, a, ps), at(c, b, ps)) for c, a, b in cfg.get("censor", [])]
    mute = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in cen) or "0"
    fc += f"[0:a]volume=0:enable='{mute}'[m];sine=f=1000:r=48000:d={total},volume='if({mute},1.1,0)':eval=frame,aformat=channel_layouts=stereo[s];[m][s]amix=2:normalize=0:duration=first[a]"
    out = P / "outputs" / f"__AD__ - hook {k}.mp4"; out.parent.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, ins), "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", str(total), "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)], check=True, cwd=C.ROOT)
    print(out.name, f"{dur(out):.2f}s (base {total:.2f}s), {len(cs)} captions, {len(cen)} censored")


{"join": join, "words": words, "burn": burn}[step]()
