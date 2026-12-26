"""Measured timing fixes on top of captions.py build (owner 2026-12-21 captions): two cards whose words Whisper heard
outside the aligned window. Usage: fix_timing.py"""
import re
from pathlib import Path
OUT = Path(__file__).parent / "out"
FIX = {"Dad? Mom is he": (45.35, None), "S-allyl cysteine.": (165.30, 166.80)}   # measured word times (final_words.json)
def ts(x):
    cs = round(x * 100); return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"
p = OUT / "captions.ass"; lines = p.read_text(encoding="utf-8").splitlines(); n = 0
for i, l in enumerate(lines):
    m = re.match(r"(Dialogue: 0,)([^,]+),([^,]+)(,Cap,,0,0,0,,)(.*)$", l)
    if m and m.group(5).replace(r"\N", " ") in FIX:
        a, b = FIX[m.group(5).replace(r"\N", " ")]
        lines[i] = m.group(1) + ts(a) + "," + (ts(b) if b else m.group(3)) + m.group(4) + m.group(5); n += 1
p.write_text("\n".join(lines) + "\n", encoding="utf-8"); print("fixed", n)
# reference style: no full stops or commas on the cards ('That's way too heavy', 'No you're not'), '?' and '!' kept
lines = p.read_text(encoding="utf-8").splitlines()
for i, l in enumerate(lines):
    m = re.match(r"(Dialogue: [^,]+,[^,]+,[^,]+,Cap,,0,0,0,,)(.*)$", l)
    if m:
        t = re.sub(r"(?<!\.)\.$", "", m.group(2))                    # the card's closing full stop (not '...')
        t = re.sub(r",(?=\s|\\N|$)", "", t)                          # commas
        lines[i] = m.group(1) + t
p.write_text("\n".join(lines) + "\n", encoding="utf-8"); print("punctuation styled")
# owner 2026-12-20 removed the spoken 'has' from L040 (clip 8): the card shows what is said
lines = p.read_text(encoding="utf-8").splitlines()
for i, l in enumerate(lines):
    if l.endswith(",has to be fermented"):
        lines[i] = l[:-len("has to be fermented")] + "to be fermented"
p.write_text("\n".join(lines) + "\n", encoding="utf-8"); print("has removed")
