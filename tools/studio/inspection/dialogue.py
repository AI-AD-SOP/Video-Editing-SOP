"""Exact dialogue verification against the immutable script ledger (item 6; non-negotiable).

The expected words come from the LEDGER (the locked script), in the segment's planned line order. The script is
never altered here. Punctuation and letter case are ignored; a few spoken-form equivalences are applied and listed
(digits vs number words, "okay"/"ok", "percent"/"%"), so a match through an equivalence is visible, not hidden.

Every difference is graded:
    confidence  high / medium / low   from word probabilities, segment no-speech probability and avg log-probability
    status      confirmed / suspected
        confirmed only when confidence is high AND independent support exists:
            - the difference persists in a second, script-primed transcription pass (priming makes the model MORE
              likely to hear the script, so a difference that survives it is strong evidence), or
            - for missing words: the measured audio is silent where the words belong.
        Everything else is suspected: it needs a human to listen before any repair. A low-confidence difference is
        never a confirmed dialogue defect and never triggers regeneration by itself (owner instruction, 2026-11-24).
Speaker identity is not verifiable locally: it is `requires_human` unless a speaker-observation record exists.
"""

import re
from difflib import SequenceMatcher

THRESHOLDS = {"word_high": 0.85, "word_low": 0.5, "no_speech_high": 0.6, "logprob_low": -1.0, "edge_seconds": 0.15}

_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen " \
        "seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
EQUIV = {"ok": "okay", "%": "percent", "mr": "mister", "mrs": "missus", "dr": "doctor", "&": "and"}


def number_words(n: int):
    if n < 20:
        return [_ONES[n]]
    if n < 100:
        return [_TENS[n // 10]] + ([_ONES[n % 10]] if n % 10 else [])
    if n < 1000:
        return [_ONES[n // 100], "hundred"] + (number_words(n % 100) if n % 100 else [])
    if n < 10000:
        return number_words(n // 1000) + ["thousand"] + (number_words(n % 1000) if n % 1000 else [])
    return [str(n)]


def normalize(text):
    """Tokens for comparison: lower case, no punctuation (apostrophes inside words kept), spoken-form equivalences."""
    t = text.lower().replace("’", "'").replace("‘", "'").replace("—", " ").replace("–", " ")
    # a short direction in round brackets inside a scripted line, e.g. "(fast)" or "(beat)", is acted, never spoken
    # (the prompt says so); it is not an expected word (Robert SEG02 flagged "fast" as missing on every take). Up to 60
    # characters: Robert SEG19 L148 "(opens a cabinet above the workbench)" (35) was flagged as missing speech.
    t = re.sub(r"\(\s*[a-z][a-z \-']{0,60}\)", " ", t)
    t = re.sub(r"(\d+)%", r"\1 percent", t)
    t = re.sub(r"(\d)\.(\d)", r"\1 point \2", t)          # "3.5" is spoken "three point five"
    t = re.sub(r"(?<=[a-z])\.(?=[a-z])", " dot ", t)      # web addresses: "tea.example" is spoken "tea dot example"
    t = re.sub(r"(^|\s)\.(?=[a-z])", r"\1dot ", t)         # ...also when the transcriber splits it: "tea" ".example"
    out = []
    for raw in re.split(r"[\s\-/]+", t):
        w = re.sub(r"[^\w'%&]", "", raw).strip("'")
        if not w:
            continue
        w = EQUIV.get(w, w)
        if w.isdigit():
            out.extend(number_words(int(w)))
        else:
            out.append(w)
    return out


def expected_lines(plan, ledger, segment_index):
    """[(line_id, text, speaker)] in the planned order for the segment, text taken from the LEDGER. Plus conflicts."""
    led = {ln["line_id"]: ln for ln in ledger.get("lines", [])}
    seg = next(g for g in plan["segments"] if g["index"] == segment_index)
    shots = {s["shot_id"]: s for s in plan["shots"]}
    lines, conflicts, seen = [], [], set()
    for sid in seg["shot_ids"]:
        for ln in shots[sid].get("audio", {}).get("lines", []):
            lid = ln.get("line_id")
            key = (lid, ln.get("part"))   # parts of one split line are separate entries (OD-046)
            if key in seen:
                continue
            seen.add(key)
            src = led.get(lid)
            if src is None:
                conflicts.append(f"{lid} is in the plan but not in the locked script ledger")
                continue
            if isinstance(ln.get("part"), int):
                # one part of a line split across segments (OD-046): this segment is checked against its own words,
                # which must be a piece of the ledger text
                part, whole = normalize(ln.get("text", "")), normalize(src["text"])
                if not part or not any(whole[i:i + len(part)] == part for i in range(len(whole) - len(part) + 1)):
                    conflicts.append(f"{lid} part {ln['part']}: the part's text is not in the locked script")
                    continue
                lines.append({"line_id": lid, "text": ln["text"], "speaker": src.get("speaker"), "shot_id": sid,
                              "part": ln["part"]})
                continue
            if ln.get("text") and normalize(ln["text"]) != normalize(src["text"]):
                conflicts.append(f"{lid}: plan text differs from the locked script; the ledger text is used")
            lines.append({"line_id": lid, "text": src["text"], "speaker": src.get("speaker"), "shot_id": sid})
    return lines, conflicts


def _hyp_tokens(transcript):
    toks = []
    for w in transcript.get("words", []):
        for tk in normalize(w["word"]):
            toks.append({"tok": tk, "word": w})
    return toks


def _grade(words, th, *, silence_ok=None):
    if silence_ok is not None and not words:
        return "high" if silence_ok else "low"
    if not words:
        return "low"
    p = min(w.get("probability", 0) for w in words)
    ns = max(w.get("segment_no_speech", 0) for w in words)
    lp = min(w.get("segment_avg_logprob", 0) for w in words)
    if p < th["word_low"] or ns >= th["no_speech_high"] or lp <= th["logprob_low"]:
        return "low"
    if p >= th["word_high"] and ns < 0.3:
        return "high"
    return "medium"


def _silent(a, b, silences, cover=0.8):
    if b - a <= 0.15:
        return True
    covered = sum(max(0.0, min(b, e) - max(a, s)) for s, e in silences or [])
    return covered >= cover * (b - a)


def align(lines, transcript, *, duration=None, silences=None, thresholds=None):
    th = {**THRESHOLDS, **(thresholds or {})}
    exp = [{"tok": tk, "line_id": ln["line_id"], "pos": i} for ln in lines for i, tk in enumerate(normalize(ln["text"]))]
    hyp = _hyp_tokens(transcript)
    sm = SequenceMatcher(None, [e["tok"] for e in exp], [h["tok"] for h in hyp], autojunk=False)
    diffs, matched = [], {}
    ops = sm.get_opcodes()

    def t_before(j):
        return hyp[j - 1]["word"]["end"] if j > 0 else 0.0

    def t_after(j):
        return hyp[j]["word"]["start"] if j < len(hyp) else (duration or (hyp[-1]["word"]["end"] if hyp else 0.0))

    first_line_j = next((j1 for tag, i1, i2, j1, j2 in ops if tag == "equal"), None)
    last_equal_j = max((j2 for tag, i1, i2, j1, j2 in ops if tag == "equal"), default=None)
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            for k in range(i2 - i1):
                matched.setdefault(exp[i1 + k]["line_id"], []).append(hyp[j1 + k]["word"])
            continue
        e_toks = [e["tok"] for e in exp[i1:i2]]
        h_toks = [h["tok"] for h in hyp[j1:j2]]
        words = []
        for h in hyp[j1:j2]:
            if not words or words[-1] is not h["word"]:
                words.append(h["word"])
        line_ids = sorted({e["line_id"] for e in exp[i1:i2]}) or sorted(
            {exp[min(i1, len(exp) - 1)]["line_id"]} if exp else set())
        start = words[0]["start"] if words else t_before(j1)
        end = words[-1]["end"] if words else t_after(j1)
        d = {"expected": " ".join(e_toks), "heard": " ".join(h_toks), "line_ids": line_ids,
             "start": round(start, 3), "end": round(end, 3),
             "min_word_probability": min((w["probability"] for w in words), default=None)}
        if tag == "delete":
            sil = _silent(t_before(j1), t_after(j1), silences)
            around = [hyp[k]["word"] for k in (j1 - 1, j1) if 0 <= k < len(hyp)]
            conf = (_grade(around, th) if around else "high") if sil else "low"
            d.update(type="missing", confidence=conf, silence_corroborated=sil)
        elif tag == "insert":
            prev = [e["tok"] for e in exp[max(0, i1 - len(h_toks)):i1]]
            outside = (first_line_j is None) or j2 <= first_line_j or (last_equal_j is not None and j1 >= last_equal_j)
            if prev == h_toks:
                kind = "repeated"
            elif outside and not lines:
                kind = "unscripted_speech"
            elif outside:
                kind = "unscripted_speech" if len(h_toks) >= 2 else "added"
            else:
                kind = "added"
            d.update(type=kind, confidence=_grade(words, th), line_ids=[] if kind == "unscripted_speech" else line_ids)
        else:
            d.update(type="substituted", confidence=_grade(words, th))
        diffs.append(d)
    # reordered: a missing run that reappears as an added run elsewhere
    for a in [x for x in diffs if x["type"] == "missing"]:
        for b in [x for x in diffs if x["type"] in ("added", "unscripted_speech")]:
            if a["expected"] and a["expected"] == b["heard"]:
                a["type"], b["type"] = "reordered", "reordered_partner"
                a["heard"] = b["heard"]
                a["confidence"] = b["confidence"]
                a["start"], a["end"] = b["start"], b["end"]
    diffs = [d for d in diffs if d["type"] != "reordered_partner"]
    # line-level status
    line_report = []
    last_end = max((w["end"] for w in transcript.get("words", [])), default=0.0)
    for ln in lines:
        toks = normalize(ln["text"])
        got = matched.get(ln["line_id"], [])
        ws = sorted(got, key=lambda w: w["start"])
        status = "matched" if len(got) == len(toks) else ("missing_line" if not got else "partial")
        line_report.append({"line_id": ln["line_id"], "speaker": ln["speaker"], "tokens": len(toks), "matched": len(got),
                            "start": ws[0]["start"] if ws else None, "end": ws[-1]["end"] if ws else None,
                            "min_probability": min((w["probability"] for w in ws), default=None), "status": status})
        if status == "partial":
            tail_missing = any(x["type"] == "missing" and ln["line_id"] in x["line_ids"] and
                               x["expected"].split()[-1:] == toks[-1:] for x in diffs)
            if tail_missing and duration and last_end >= duration - th["edge_seconds"]:
                diffs.append({"type": "runs_beyond_segment", "expected": ln["text"], "heard": "", "line_ids": [ln["line_id"]],
                              "start": round(last_end, 3), "end": round(duration, 3), "min_word_probability": None,
                              "confidence": "medium", "silence_corroborated": False,
                              "note": "the line's ending is missing and speech reaches the end of the segment"})
        if status == "missing_line":
            for x in diffs:
                if x["type"] == "missing" and x["line_ids"] == [ln["line_id"]]:
                    x["type"] = "missing_line"
    words = transcript.get("words", [])
    if duration and words and words[-1]["end"] >= duration - 0.05:
        diffs.append({"type": "truncated_word", "expected": "", "heard": words[-1]["word"].strip(), "line_ids": [],
                      "start": words[-1]["start"], "end": words[-1]["end"],
                      "min_word_probability": words[-1]["probability"], "confidence": _grade([words[-1]], th),
                      "silence_corroborated": False, "note": "speech is still running at the last frame"})
    return diffs, line_report


def _key(d):
    return (d["type"], d["expected"], d["heard"]) if d["type"] not in ("missing", "missing_line") else (d["type"], d["expected"])


def compare(lines, transcript, *, duration=None, silences=None, primed=None, speaker_observations=None,
            thresholds=None):
    """Full comparison. `primed` is a second transcript made with the script as initial prompt (verification pass)."""
    diffs, line_report = align(lines, transcript, duration=duration, silences=silences, thresholds=thresholds)
    primed_keys = None
    if primed is not None:
        pd, _ = align(lines, primed, duration=duration, silences=silences, thresholds=thresholds)
        primed_keys = {_key(d): d for d in pd}
    for d in diffs:
        persists = None if primed_keys is None else (_key(d) in primed_keys)
        d["persists_in_primed_pass"] = persists
        support = bool(persists) or (d["type"] in ("missing", "missing_line") and d.get("silence_corroborated")
                                     and persists is not False)
        no_dialogue = not lines
        if no_dialogue and d["confidence"] != "high":
            d["status"], d["verdict"] = "suspected", "possible_hallucination"
            d["severity"] = "minor"
            d["note"] = ("text transcribed in a segment with no scripted dialogue, with low/medium confidence: probably "
                         "a transcription hallucination on ambience; a person should listen")
        elif d["confidence"] == "high" and support:
            d["status"], d["verdict"], d["severity"] = "confirmed", "script_mismatch", "critical"
        else:
            d["status"], d["verdict"], d["severity"] = "suspected", "needs_listening", "critical"
            if persists is False:
                d["note"] = ("the script-primed pass heard the script here: transcription uncertainty; a person must "
                             "listen (priming can also make the model hear words that are not there)")
                d["confidence"] = "low"
    for so in speaker_observations or []:
        ln = next((x for x in lines if x["line_id"] == so["line_id"]), None)
        if ln and so.get("observed_speaker") and so["observed_speaker"] != ln["speaker"]:
            human = so.get("method") == "human_confirmation"
            diffs.append({"type": "wrong_speaker", "expected": ln["speaker"], "heard": so["observed_speaker"],
                          "line_ids": [ln["line_id"]], "start": so.get("start"), "end": so.get("end"),
                          "confidence": "high" if human else "low", "status": "confirmed" if human else "suspected",
                          "verdict": "speaker_mismatch", "severity": "critical",
                          "evidence": so.get("evidence"), "method": so.get("method")})
    spk = {so["line_id"] for so in speaker_observations or []}
    confirmed = [d for d in diffs if d["status"] == "confirmed"]
    if confirmed:
        overall = "mismatch_confirmed"
    elif diffs:
        overall = "differences_suspected"
    elif not lines:
        overall = "no_dialogue_confirmed_by_transcript" if not transcript.get("words") else "match"
    else:
        low = [r for r in line_report if r["min_probability"] is not None and r["min_probability"] < THRESHOLDS["word_low"]]
        overall = "match_low_confidence" if low else "match"
    return {"overall": overall, "differences": diffs, "lines": line_report,
            "speaker_check": {"verified_lines": sorted(spk),
                              "unverified_lines": [x["line_id"] for x in lines if x["line_id"] not in spk],
                              "note": "speaker identity has no verified local capability; a person must confirm"},
            "transcript_backend": transcript.get("backend"), "transcript_model": transcript.get("model"),
            "primed_pass": primed is not None, "thresholds": {**THRESHOLDS, **(thresholds or {})},
            "normalization": "lower case, punctuation removed, digits->words, 3.5->three point five, ok->okay, %->percent, a.b->a dot b"}


def primer(lines):
    return " ".join(ln["text"] for ln in lines)


__all__ = ["normalize", "expected_lines", "align", "compare", "primer", "THRESHOLDS"]
