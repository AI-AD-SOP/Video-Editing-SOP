"""Same speaker? Cosine similarity of Seed-VC's speaker model (run with the voice tool's python). Usage: spk.py <ref wav> <file[:from-to]> ...   (shortcut: a guide, not proof; compare with known same/different pairs)"""
import sys, torch, librosa, torchaudio
from pathlib import Path
H = Path.home() / "voice-tools/seed-vc"; sys.path.insert(0, str(H))
from modules.campplus.DTDNN import CAMPPlus
m = CAMPPlus(feat_dim=80, embedding_size=192); m.load_state_dict(torch.load(H / "campplus_cn_common.bin", map_location="cpu")); m.eval()
def emb(s):
    import re
    g = re.match(r"(.+\.\w+):([\d.]+)-([\d.]+)$", s); f, a, b = g.groups() if g else (s, 0, None)
    x, _ = librosa.load(f, sr=16000, offset=float(a), duration=float(b) - float(a) if b else None)
    k = torchaudio.compliance.kaldi.fbank(torch.tensor(x)[None], num_mel_bins=80, dither=0, sample_frequency=16000)
    with torch.no_grad(): return m((k - k.mean(0))[None])[0]
r = emb(sys.argv[1])
for s in sys.argv[2:]: print(f"{torch.cosine_similarity(r, emb(s), 0):.2f}  {s[-60:]}")
