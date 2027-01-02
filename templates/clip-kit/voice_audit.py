"""Nora's voice phrase by phrase over a joined ad without music: likeness to her voice sample, pitch, tone colour, level.
Run with the voice tool's python. Usage: voice_audit.py <ad without music> <words json [[start,end,word],...]> <voice sample wav> [from_s]   * = stands out"""
import json, subprocess, sys
from pathlib import Path
import numpy as np, torch, torchaudio, librosa
H = Path.home() / "voice-tools/seed-vc"; sys.path.insert(0, str(H))
from modules.campplus.DTDNN import CAMPPlus
m = CAMPPlus(feat_dim=80, embedding_size=192); m.load_state_dict(torch.load(H / "campplus_cn_common.bin", map_location="cpu")); m.eval()
def load(f): return np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", f, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout, np.float32)
def emb(x):
    k = torchaudio.compliance.kaldi.fbank(torch.tensor(x.copy())[None], num_mel_bins=80, dither=0, sample_frequency=16000)
    with torch.no_grad(): return m((k - k.mean(0))[None])[0]
def bands(x):
    s = np.abs(np.fft.rfft(x)) ** 2; fr = np.fft.rfftfreq(len(x), 1 / 16000); t = s[fr > 80].sum()
    return [10 * np.log10(s[(fr >= a) & (fr < b)].sum() / t) for a, b in ((80, 400), (400, 1000), (1000, 2500), (2500, 5000), (5000, 8000))]
x = load(sys.argv[1]); W = json.load(open(sys.argv[2], encoding="utf-8")); ref = emb(load(sys.argv[3])); t0 = float(sys.argv[4]) if len(sys.argv) > 4 else 0
P, cur = [], []
for w in W:
    if cur and ((cur[-1][1] - cur[0][0] > 1.1 and (cur[-1][2][-1] in ".,?!" or w[0] - cur[-1][1] > .15)) or cur[-1][1] - cur[0][0] > 2.2): P.append(cur); cur = []
    cur.append(w)
P.append(cur); R = []
for p in P:
    a, b = max(0, p[0][0] - .03), p[-1][1] + .05
    if b < t0 or b > len(x) / 16000 or b - a < .5: continue   # too short to judge, or after the ad
    y = x[int(a * 16000):int(b * 16000)]; f = librosa.yin(y, fmin=110, fmax=420, sr=16000, frame_length=1024); r = librosa.feature.rms(y=y, frame_length=1024, hop_length=256)[0][:len(f)]; f = f[:len(r)][r > .35 * r.max()]
    R.append([a, b, float(torch.cosine_similarity(ref, emb(y), 0)), np.median(f), *bands(y), 20 * np.log10(np.sqrt((y ** 2).mean()) + 1e-9), " ".join(w[2] for w in p)])
V = np.array([r[2:10] for r in R]); md = np.median(V, 0); sd = np.median(np.abs(V - md), 0) * 1.48 + [.03, 8, 1, 1, 1, 1, 1, 1]
print("   from    to   like pitch |  low   mid  pres  high   air | level")
for r, v in zip(R, V): print(f"{r[0]:6.2f} {r[1]:6.2f}  {v[0]:.2f}{'*' if v[0] < md[0] - 2 * sd[0] else ' '} {v[1]:4.0f}{'*' if abs(v[1] - md[1]) > 2 * sd[1] else ' '}|" + " ".join(f"{q:5.1f}{'*' if abs(q - c) > 2.2 * s else ' '}" for q, c, s in zip(v[2:7], md[2:7], sd[2:7])) + f"| {v[7]:.1f}{'*' if abs(v[7] - md[7]) > 2 * sd[7] else ''}  {r[10]}")
