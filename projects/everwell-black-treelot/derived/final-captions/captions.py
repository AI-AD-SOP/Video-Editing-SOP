"""Burned-in captions for the assembled Dale (treelot) ad (owner 2026-12-21: captions like the reference video).

The caption TEXT is the locked script (spoken + narration lines, original spelling, never the transcript); only the
TIMING comes from local Whisper word times of the final mix, matched word by word to the script.
  captions.py words   -> out/final_words.json  (local faster-whisper on out/mix.wav, offline)
  captions.py build   -> out/captions.ass + out/captions_report.json (finish.py burns the .ass in)
"""
import difflib, json, re, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
ROOT = HERE.parents[3]
LEDGER = HERE.parents[1] / "script" / "ledger.json"
MAX_CHARS = 32                        # reference video: short phrase cards, usually one line
HOLD, MIN_DUR, GAP = 0.25, 0.7, 0.04  # seconds: linger after the last word, shortest card, gap before the next card


def norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def script_words():
    lines = [l for l in json.loads(LEDGER.read_text(encoding="utf-8"))["lines"] if l["kind"] in ("spoken", "narration")]
    out = []                                   # (line_id, word as written, normalized)
    for l in lines:
        text = re.sub(r"\s*\[[^\]]*\]\s*", " ", l["text"]).strip()   # bracketed delivery cues are not spoken
        out += [(l["line_id"], w, norm(w)) for w in text.split() if norm(w)]
    return lines, out


def words():
    sys.path.insert(0, str(ROOT / "tools"))
    from studio.inspection import transcribe
    r = transcribe.get("default", ROOT).transcribe(OUT / "mix.wav")
    ws = [[w["start"], w["end"], w["word"].strip()] for s in r["segments"] for w in s["words"]]
    (OUT / "final_words.json").write_text(json.dumps(ws, indent=0), encoding="utf-8")
    print(len(ws), "words")


def align(sw, hw):
    """Script word i -> (start, end): matched words take Whisper's times; unmatched ones are interpolated between the
    neighbouring matches inside the same line (a line with no match at all is reported, never guessed)."""
    sm = difflib.SequenceMatcher(None, [w[2] for w in sw], [norm(w[2]) for w in hw], autojunk=False)
    t = [None] * len(sw)
    for a, b, n in sm.get_matching_blocks():
        for k in range(n):
            t[a + k] = (hw[b + k][0], hw[b + k][1])
    # fuzzy pass for respelled / misheard words inside replace blocks of equal length
    for op, a0, a1, b0, b1 in sm.get_opcodes():
        if op == "replace" and a1 - a0 == b1 - b0:
            for k in range(a1 - a0):
                t[a0 + k] = (hw[b0 + k][0], hw[b0 + k][1])
    i = 0
    while i < len(sw):
        if t[i] is None:
            j = i
            while j < len(sw) and t[j] is None:
                j += 1
            lo = t[i - 1][1] if i and sw[i - 1][0] == sw[i][0] else None
            hi = t[j][0] if j < len(sw) and sw[j][0] == sw[i][0] else None
            if lo is not None and hi is not None and hi >= lo:
                step = (hi - lo) / (j - i)
                for k in range(i, j):
                    t[k] = (lo + (k - i) * step, lo + (k - i + 1) * step)
            i = j
        else:
            i += 1
    return t


def runs(t):
    """Untimed runs (i, j): script words i..j-1 have no time."""
    out, i = [], 0
    while i < len(t):
        if t[i] is None:
            j = i
            while j < len(t) and t[j] is None:
                j += 1
            out.append((i, j)); i = j
        else:
            i += 1
    return out


def relisten(hw, t, pad=3.0):
    """Whisper sometimes skips a stretch of a long file: transcribe each gap again on its own (local, offline) and put
    those words in place of the long-file words of that window."""
    sys.path.insert(0, str(ROOT / "tools"))
    from studio.inspection import transcribe
    tr = transcribe.get("default", ROOT)
    wins = []
    for i, j in runs(t):
        k = i - 1                          # Whisper smears the words before a skipped stretch (0 s or many s long)
        while k > 0 and not 0.01 <= t[k][1] - t[k][0] <= 1.2:
            k -= 1
        lo = t[k][0] if i else 0.0
        hi = t[j][0] if j < len(t) else lo + 8
        a, b = min(lo, hi) - pad, max(lo, hi) + pad
        if wins and a <= wins[-1][1]:
            wins[-1][1] = max(wins[-1][1], b)
        else:
            wins.append([a, b])
    for a, b in wins:
        clip = OUT / "_gap.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(a, 0):.3f}", "-to", f"{b:.3f}", "-i",
                        str(OUT / "mix.wav"), str(clip)], check=True)
        r = tr.transcribe(clip)
        new = [[w["start"] + max(a, 0), w["end"] + max(a, 0), w["word"].strip()] for s in r["segments"] for w in s["words"]]
        hw = [w for w in hw if not a <= w[0] < b] + new
        hw.sort()
        clip.unlink()
        print(f"  re-listened {a:.1f}-{b:.1f} s: {' '.join(w[2] for w in new)}")
    return hw


def estimate(sw, t, rate=0.3):
    """Last resort for a word Whisper never heard (e.g. a quiet one-word reply): place it next to its own line's timed
    words at ~0.3 s a word, inside the gap. Returned so the report names every estimated word."""
    est = []
    for i, j in runs(t):
        lo = t[i - 1][1] if i else 0.0
        hi = t[j][0] if j < len(t) else lo + rate * (j - i)
        n = j - i
        if j < len(t) and sw[j][0] == sw[i][0]:          # run opens its line: end right before the next word
            s = max(lo, hi - rate * n)
        else:                                            # run closes its line (or a whole unheard line): start after
            s = lo
        step = max(min(rate, (hi - s) / n), 0.05)
        for k in range(i, j):
            t[k] = (s + (k - i) * step, s + (k - i + 1) * step)
            est.append([sw[k][0], sw[k][1], round(t[k][0], 2)])
    return est


WEAK = {"a", "an", "the", "to", "of", "my", "your", "in", "on", "and", "i", "for", "at", "that", "with", "from", "is",
        "was", "be", "he", "she", "you", "his", "her", "but", "so", "or", "it", "this", "every", "no", "than", "as",
        "black", "healthy", "daily", "active", "real", "blood"}   # adjectives: "fermented black | garlic" tears the phrase


def _txt(c):
    return " ".join(x[1] for x in c)


def _split(ws):
    """A sentence too long for one card is cut where the halves balance best, preferring a comma, never after a weak
    word ("the", "your") so a phrase is not torn in two."""
    if len(_txt(ws)) <= MAX_CHARS or len(ws) < 2:
        return [ws]
    def cost(k):
        c = abs(len(_txt(ws[:k])) - len(_txt(ws[k:])))
        last = ws[k - 1][1]
        return c - (15 if re.search(r"[,;:\u2014]$", last) else 0) + (25 if norm(last) in WEAK else 0)
    k = min(range(1, len(ws)), key=cost)
    return _split(ws[:k]) + _split(ws[k:])


def chunks(ws):
    """One line's words -> cards: sentence by sentence, long sentences split, short ones joined (no flash cards)."""
    sents, cur = [], []
    for w in ws:
        cur.append(w)
        if re.search(r"[.?!]$|\.\.\.$", w[1]):
            sents.append(cur); cur = []
    if cur:
        sents.append(cur)
    k = 0
    while k + 1 < len(sents):                   # join a short sentence with a neighbouring whole sentence that fits
        if min(len(_txt(sents[k])), len(_txt(sents[k + 1]))) <= 14 and len(_txt(sents[k] + sents[k + 1])) <= MAX_CHARS + 4:
            sents[k] += sents.pop(k + 1)
        else:
            k += 1
    return [c for s in sents for c in _split(s)]


def wrap(text):
    """Two balanced lines when the card is long (reference video style: white bold on a translucent dark box, ~79% down)."""
    if len(text) <= 24:                       # reference: one line for short phrases
        return text
    ws = text.split()
    glue = WEAK | {"soft", "jet", "everwell", "all", "over", "money-back"}   # never end line 1 on these ('soft / gels')
    best = min(range(1, len(ws)), key=lambda k: abs(len(" ".join(ws[:k])) - len(" ".join(ws[k:])))
               + (30 if norm(ws[k - 1]) in glue else 0))
    return " ".join(ws[:best]) + r"\N" + " ".join(ws[best:])


def ts(x):
    cs = round(x * 100); return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def build():
    lines, sw = script_words()
    hw = json.loads((OUT / "final_words.json").read_text(encoding="utf-8"))
    t = align(sw, hw)
    if any(x is None for x in t):
        hw = relisten(hw, t)
        t = align(sw, hw)
    matched = sum(1 for x in t if x is not None)
    estimated = estimate(sw, t)
    for i in range(len(sw) - 1):   # a line's first word heard early (it matched the previous speaker's same word)
        if (i == 0 or sw[i - 1][0] != sw[i][0]) and sw[i + 1][0] == sw[i][0] and t[i + 1][0] - t[i][1] > 2.5:
            t[i] = (t[i + 1][0] - 0.35, t[i + 1][0] - 0.05); estimated.append([sw[i][0], sw[i][1], round(t[i][0], 2)])
    for i, x in enumerate(t):      # a word over 1.2 s is smeared over a silence: keep only its speech side
        if x[1] - x[0] > 1.2:
            opens = i == 0 or sw[i - 1][0] != sw[i][0] or re.search(r"[.?!,]$", sw[i - 1][1])
            t[i] = (x[1] - 0.6, x[1]) if opens else (x[0], x[0] + 0.8)
    cards, missing = [], []
    for l in lines:
        ws = [(i, w) for i, (lid, w, _) in enumerate(sw) if lid == l["line_id"]]
        if any(t[i] is None for i, _ in ws):
            missing.append(l["line_id"]); continue
        for c in chunks([(i, w) for i, w in ws]):
            cards.append([t[c[0][0]][0], t[c[-1][0]][1], " ".join(w for _, w in c), l["line_id"]])
    cards.sort()
    for k, c in enumerate(cards):              # hold a little, never overlap the next card, never flash
        nxt = cards[k + 1][0] - GAP if k + 1 < len(cards) else c[1] + 1
        c[1] = min(max(c[1] + HOLD, c[0] + MIN_DUR), max(nxt, c[0] + 0.3))
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,FONT_NAME,78,&H00FFFFFF,&H00FFFFFF,&H90000000,&H00000000,-1,0,0,0,100,100,0,0,3,18,0,2,90,90,365,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = [f"Dialogue: 0,{ts(a)},{ts(b)},Cap,,0,0,0,,{wrap(x)}" for a, b, x, _ in cards]
    head = head.replace("FONT_NAME", "Segoe UI" if sys.platform == "win32" else "Helvetica Neue")   # Macs have no Segoe UI
    (OUT / "captions.ass").write_text(head + "\n".join(ev) + "\n", encoding="utf-8")
    jumps = [[sw[i][0], sw[i][1], sw[i + 1][1], round(t[i + 1][0] - t[i][1], 2)] for i in range(len(sw) - 1)
             if sw[i][0] == sw[i + 1][0] and not -0.05 <= t[i + 1][0] - t[i][1] <= 3.0]   # odd pause/overlap inside a line
    rep = {"script_words": len(sw), "timed_words": matched, "estimated_words": estimated, "in_line_jumps": jumps,
           "cards": len(cards), "lines_without_timing": missing,
           "cards_list": [[round(a, 2), round(b, 2), x, lid] for a, b, x, lid in cards]}
    (OUT / "captions_report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(cards)} cards, {matched}/{len(sw)} words heard, estimated: {estimated}, untimed lines: {missing}, jumps: {jumps}")


if __name__ == "__main__":
    {"words": words, "build": build}[sys.argv[1]]()
