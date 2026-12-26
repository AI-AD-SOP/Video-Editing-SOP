"""The owner's EverWell Black AI Voice Pronunciation Guide (OD-014; SOP supplement).

Source of truth: sop/supplements/EverWell_Black_AI_Voice_Pronunciation_Guide.pdf (hash-verified by `studio sop
verify`). Structured copy read by code: knowledge/everwell/pronunciation-guide.json.

Two layers:
  * voice directives (American accent, finish every word): always added to Everwell video prompts; they never touch
    the scripted words.
  * spoken rendering of the dialogue INSIDE the prompt (hard words respelled, numbers/units/abbreviations written as
    spoken): a deterministic function of the locked script line + the guide. Used only when the owner has approved the
    script-integrity amendment (OD-014 `respelling_in_dialogue_prompts` = approved). The script ledger, captions and
    on-screen text always keep the original spelling; the rendering is recorded next to every prompt.
"""

import json
import re
from pathlib import Path

GUIDE = Path("knowledge") / "everwell" / "pronunciation-guide.json"
_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def load_guide(root):
    from . import DEFAULT_ROOT
    for base in (Path(root), Path(DEFAULT_ROOT)):
        f = base / GUIDE
        if f.is_file():
            return json.loads(f.read_text(encoding="utf-8"))
    return None


def _decision(root):
    from . import DEFAULT_ROOT
    for base in (Path(root), Path(DEFAULT_ROOT)):
        f = base / "config" / "owner_decisions.json"
        if f.is_file():
            for d in json.loads(f.read_text(encoding="utf-8")).get("decisions", []):
                if d.get("topic") == "pronunciation_guide" and d.get("status") == "active":
                    return d
            return None
    return None


def directives_enabled(root):
    return _decision(root) is not None


def respelling_enabled(root):
    d = _decision(root)
    return bool(d) and d.get("respelling_in_dialogue_prompts") == "approved"


# ---------------------------------------------------------------- numbers, the way the guide says them
def words(n):
    """Standard reading: 5 -> five, 68 -> sixty-eight, 200 -> two hundred, 1250 -> one thousand two hundred fifty."""
    n = int(n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else "-" + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + words(n % 100))
    if n < 1_000_000:
        return words(n // 1000) + " thousand" + ("" if n % 1000 == 0 else " " + words(n % 1000))
    return " ".join(_ONES[int(c)] for c in str(n))


def casual(n):
    """Readings / lab values: 128 -> one twenty-eight, 250 -> two fifty, 620 -> six twenty, 79 -> seventy-nine."""
    n = int(n)
    if 100 <= n < 1000 and n % 100:
        rest = n % 100
        return _ONES[n // 100] + " " + (("oh-" + _ONES[rest]) if rest < 10 else words(rest))
    return words(n)


def year(n):
    """1910 -> nineteen-ten, 1997 -> nineteen ninety-seven, 2005 -> two thousand five."""
    n = int(n)
    if 2000 <= n < 2010:
        return words(n)
    hi, lo = divmod(n, 100)
    if lo == 0:
        return words(hi) + " hundred"
    return words(hi) + ("-" if lo < 20 or lo % 10 == 0 else " ") + (("oh-" + _ONES[lo]) if lo < 10 else words(lo))


_NUMBER_RULES = [
    (re.compile(r"\b(\d+)\s?(mg|MG|Mg)\b"), lambda m: f"{words(m.group(1))} milligrams"),
    (re.compile(r"\b(\d+)\s?%"), lambda m: f"{words(m.group(1))} percent"),
    (re.compile(r"\b(\d{2,3})/(\d{2,3})\b"), lambda m: f"{casual(m.group(1))} over {casual(m.group(2))}"),
    (re.compile(r"\b(\d{3}) to (\d{3})\b"), lambda m: f"{casual(m.group(1))} to {casual(m.group(2))}"),
    (re.compile(r"\b(\d+)-(day|week|month|year|minute|hour)\b"), lambda m: f"{words(m.group(1))}-{m.group(2)}"),
    (re.compile(r"\b(\d+)-year-old\b"), lambda m: f"{words(m.group(1))}-year-old"),
    (re.compile(r"\b(1[89]\d\d|20\d\d)\b"), lambda m: year(m.group(1))),
    (re.compile(r"(?<![\w.])(\d{1,6})(?![\w.,]?\d)"), lambda m: words(m.group(1))),
]


def _term_patterns(guide, use_backup=(), include_only_if_wrong=()):
    pats = []
    for t in guide.get("terms", []):
        if t.get("apply") == "only_if_wrong" and t["term"] not in include_only_if_wrong:
            continue
        say = t.get("backup") if t["term"] in use_backup and t.get("backup") else t["prompt"]
        alias_say = t.get("alias_prompts") or {}   # e.g. singular "softgel" must not be spoken as the plural
        for name in [t["term"], *t.get("aliases", [])]:
            flags = 0 if t.get("case_sensitive") else re.I
            esc = re.escape(name)
            pats.append((len(name), re.compile(r"(?<![\w-])" + esc + r"(?![\w-])", flags),
                         alias_say.get(name, say), t["term"]))
    return sorted(pats, key=lambda x: -x[0])


def render(text, guide, *, use_backup=(), include_only_if_wrong=()):
    """Spoken rendering of ONE scripted line for the video/voice prompt. Deterministic; returns
    {'rendered', 'substitutions'}. Terms first (longest match first, never re-replacing a replacement), then numbers."""
    if not guide:
        return {"rendered": text, "substitutions": []}
    subs, out = [], text
    placeholders = {}
    for _, pat, say, term in _term_patterns(guide, use_backup, include_only_if_wrong):
        def _rep(m, say=say, term=term):
            key = chr(0xE000 + len(placeholders))      # private-use char: no digits, never re-matched
            if say.endswith(".") and m.string[m.end():m.end() + 1] == ".":
                say = say[:-1]                         # "ED." -> "E. D." (the script's own full stop is kept)
            placeholders[key] = say
            subs.append({"original": m.group(0), "spoken_as": say, "term": term, "kind": "respelling"})
            return key
        out = pat.sub(_rep, out)
    for pat, fn in _NUMBER_RULES:
        def _num(m, fn=fn):
            said = fn(m)
            subs.append({"original": m.group(0), "spoken_as": said, "kind": "number"})
            key = chr(0xE000 + len(placeholders))
            placeholders[key] = said
            return key
        out = pat.sub(_num, out)
    for k, v in placeholders.items():
        out = out.replace(k, v)
    return {"rendered": out, "substitutions": subs}


def hard_words(text, guide):
    """Guide terms present in a scripted line (for planning: put them on cutaway/off-screen shots when possible)."""
    return [s["term"] for s in render(text, guide)["substitutions"] if s["kind"] == "respelling"]


__all__ = ["load_guide", "render", "hard_words", "directives_enabled", "respelling_enabled", "words", "casual", "year"]
