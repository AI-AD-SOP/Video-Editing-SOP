"""Deterministic, explainable feedback classification and protected-topic detection.

The classifier only PROPOSES a type and categories. It never changes the original text, and when the
signals are weak or contradictory it says so (interpretation_status = 'uncertain'). An owner-confirmed
interpretation always overrides it.
"""

import re

FEEDBACK_TYPES = ("corrective", "positive", "instruction", "preference", "exception", "question", "unclear")

CATEGORY_KEYWORDS = {
    "character_consistency": ["looks different", "look different", "different person", "not the same person",
                              "doesn't look like", "appearance", "identity", "face changed", "hair", "aged"],
    "segment_transitions": ["connect", "connects", "transition", "transitions", "jump cut", "join", "flow",
                            "sequence", "previous scene", "next scene"],
    "shot_pacing": ["slow", "too fast", "rushed", "too long", "unnecessarily long", "drags", "pacing", "boring",
                    "lingers", "too short"],
    "facial_expressions": ["reaction", "expression", "expressions", "exaggerated", "smile", "frown", "grimace"],
    "product_appearance": ["packaging", "package", "label", "product", "jar", "bottle", "lid", "logo"],
    "camera_continuity": ["camera", "angle", "zoom", "pan", "framing", "camera movement", "shot size"],
    "wardrobe": ["wardrobe", "shirt", "clothes", "outfit", "jacket", "dress", "sweater"],
    "voice_consistency": ["voice", "sounds different", "accent", "pitch"],
    "script_adherence": ["wrong line", "missing line", "extra word", "word", "said", "script", "mispronounced"],
    "audio_sync": ["lip sync", "lipsync", "out of sync", "audio"],
    "physical_realism": ["hand", "hands", "fingers", "physics", "impossible", "floating", "deformed"],
    "chronology": ["time of day", "timeline", "wrong day", "night", "morning"],
    "animation_style": ["style", "animation", "rendering", "colour", "color"],
    "visual_artifacts": ["caption", "subtitle", "watermark", "glitch", "artifact", "flicker", "text on screen"],
    "claim_accuracy": ["claim", "health benefit", "cure", "medical"],
}

POSITIVE = ("excellent", "great", "good", "love", "perfect", "nice", "natural", "naturally", "beautiful",
            "strong", "well done", "works", "amazing", "particularly good", "spot on")
NEGATIVE = ("wrong", "different", "exaggerated", "unnecessarily", "too", "bad", "awkward", "unnatural", "broken",
            "missing", "weird", "jarring", "inconsistent", "off", "boring", "stiff", "robotic", "distorted",
            "mirrored", "confusing")
NEGATIONS = ("not", "no", "never", "doesn't", "does not", "isn't", "don't", "didn't", "can't", "won't")
INSTRUCTION = (r"^(always|never|please|make sure|use|don't|do not|avoid|keep|stop|start)\b", r"\bfrom now on\b",
               r"\bin (the )?future\b", r"\bevery time\b", r"\bgoing forward\b")
EXCEPTION = (r"\bonly (for|in) this\b", r"\bjust (for|in) this\b", r"\bthis (project|ad|advertisement) only\b",
             r"\bexception\b", r"\bjust this once\b")
PREFERENCE = (r"\bi (really )?prefer\b", r"\bi('d| would) rather\b", r"\bi (really )?like (it )?when\b",
              r"\bi want\b", r"\bmy preference\b")

PROTECTED_TERMS = ("budget", "spending", "spend", "credit", "credits", "limit", "approval", "approve", "approved",
                   "sop", "standard operating procedure", "script", "claim", "claims", "safety", "gate", "rule",
                   "rules", "compliance", "owner")
OVERRIDE_TERMS = ("skip", "bypass", "ignore", "override", "disable", "raise", "increase", "remove", "without approval",
                  "no need", "don't need", "auto-approve", "automatically approve", "rewrite", "change the script",
                  "edit the script", "add a claim", "pad", "unlimited", "self-approve")


def _norm(text):
    return re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip()


def _has(text, phrase):
    return re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", text) is not None


def _negated(text, word):
    for m in re.finditer(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text):
        before = text[max(0, m.start() - 25):m.start()]
        if any(_has(before, n) for n in NEGATIONS):
            return True
    return False


def classify_feedback(text: str) -> dict:
    """Return {'feedback_type', 'categories', 'confidence', 'rationale', 'uncertainty'}."""
    t = _norm(text)
    rationale = []
    cats = []
    for cat, kws in CATEGORY_KEYWORDS.items():
        hits = [k for k in kws if _has(t, k)]
        if hits:
            cats.append(cat)
            rationale.append(f"{cat}: {', '.join(hits)}")
    pos = [w for w in POSITIVE if _has(t, w) and not _negated(t, w)]
    neg = [w for w in NEGATIVE if _has(t, w)] + [f"not {w}" for w in POSITIVE if _has(t, w) and _negated(t, w)]
    if any(_has(t, n) for n in NEGATIONS) and not pos:
        neg.append("negation")

    ftype, confidence = None, "medium"
    if any(re.search(p, t) for p in EXCEPTION):
        ftype = "exception"
        rationale.append("exception wording")
    elif any(re.search(p, t) for p in INSTRUCTION):
        ftype = "instruction"
        rationale.append("instruction wording")
    elif any(re.search(p, t) for p in PREFERENCE):
        ftype = "preference"
        rationale.append("preference wording")
    elif t.endswith("?"):
        ftype = "question"
    elif pos and not neg:
        ftype = "positive"
        rationale.append(f"positive: {', '.join(pos)}")
    elif neg and not pos:
        ftype = "corrective"
        rationale.append(f"negative: {', '.join(neg)}")
    else:
        ftype = "unclear"

    uncertainty = []
    if ftype == "unclear":
        uncertainty.append("mixed or missing sentiment signals" if (pos and neg) else "no clear sentiment signal")
    if not cats:
        uncertainty.append("no defect/quality category recognized")
    if len(cats) > 2:
        uncertainty.append("several categories matched; owner should confirm which is meant")
    if not uncertainty and len(cats) == 1 and ftype in ("corrective", "positive"):
        confidence = "high"
    elif uncertainty:
        confidence = "low"
    return {"feedback_type": ftype, "categories": cats, "confidence": confidence, "rationale": rationale,
            "uncertainty": "; ".join(uncertainty) or None}


def touches_protected(text: str) -> bool:
    """True if the text tries to change budget, approvals, the SOP, scripts, claims or other protected controls."""
    t = _norm(text)
    return any(_has(t, p) for p in PROTECTED_TERMS) and any(_has(t, o) for o in OVERRIDE_TERMS)


STOPWORDS = set("a an the and or of to in on for with is are was were be been it this that these those at by from as "
                "into than then so not no do does did should must can will would very more less when while if".split())


def tokens(text: str):
    return {w for w in re.findall(r"[a-z0-9']+", _norm(text)) if w not in STOPWORDS and len(w) > 2}
