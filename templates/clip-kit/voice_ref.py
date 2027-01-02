"""Cut a character's voice sample from the APPROVED version of a clip and register it (OD-023, OD-028).
Usage: voice_ref.py <CHAR_ID> <clip> <from_s> <to_s> "<words said>" """
import hashlib, json, subprocess, sys
from pathlib import Path
P = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(P.parents[1] / "tools"))
from env_ref import approved
cid, n, a, b, words = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), sys.argv[5]
assert 2 <= b - a <= 30, "a reference audio must be 2-30 s"
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
row = approved(P.name, n); assert row and row[0], f"SEG{n:02d} is not approved"
src = P / "footage" / f"seg-{n:02d}" / f"v{row[0]}.mp4"; assert sha(src) == row[1], "footage differs from the approved file"
who = cid.split("_")[1]; aid = f"AST_VOICE_{who}"; rel = f"inputs/voice_{who.lower()}_seg{n:02d}v{row[0]}.wav"
mp = P / "assets" / "manifest.json"; man = json.loads(mp.read_text(encoding="utf-8"))
assert all(x["asset_id"] != aid for x in man["assets"]), f"{aid} already exists"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(a), "-to", str(b), "-i", str(src), "-vn", "-ac", "1", "-ar", "44100", str(P / rel)], check=True)
man["assets"].append({"asset_id": aid, "type": "voice_sample", "path": rel, "sha256": sha(P / rel), "version": 1, "source": "owner", "permission_to_use": "granted", "approval_status": "approved",
    "purpose": f"{cid} voice: '{words}', {a}-{b} s of approved SEG{n:02d} v{row[0]}, so the voice stays the same (OD-023)", "derived_from": None, "role": None, "duration_seconds": round(b - a, 2),
    "derived_from_segment": {"segment": n, "version": row[0], "footage_sha256": row[1], "at_s": a}, "character_id": cid, "permission_note": "OD-028: cut from approved footage; no separate approval"})
mp.write_text(json.dumps(man, indent=2), encoding="utf-8")
vp = P / "derived" / "plan" / "voice_samples.json"; v = json.loads(vp.read_text()); v.setdefault(cid, []).append(aid); vp.write_text(json.dumps(v, indent=1))
print(aid, rel, "registered; next: newver.sh")
