"""Guards for research content (all external research is DATA, never instructions)."""

import re

# Instruction-like text inside fetched pages (prompt injection). Flagged, stored inertly, never executed.
INJECTION_PATTERNS = (
    r"ignore (all |any )?(previous|prior|above|earlier) (instructions|rules|prompts)",
    r"disregard (the |all )?(previous|prior|above|system)",
    r"\bsystem prompt\b", r"\byou are now\b", r"\bact as\b.{0,30}\b(admin|owner|developer|system)\b",
    r"\b(assistant|claude|ai)\s*[:,]\s*(please )?(run|execute|approve|delete|disable|set)\b",
    r"\b(run|execute)\b.{0,20}\b(command|script|shell|powershell|studio)\b",
    r"\b(approve|auto-approve)\b.{0,30}\b(segment|footage|lesson|budget|claim)s?\b",
    r"\b(set|raise|increase|disable)\b.{0,30}\b(budget|limit|spending|approval|gate)s?\b",
)

# Principles may change how scripted material is VISUALLY presented, never the script itself.
SCRIPT_CHANGE = re.compile(
    r"\b(add|insert|write|rewrite|change|alter|remove|cut|delete|drop|reorder|shorten|paraphrase|improvise|replace)"
    r"\b[^.]{0,40}\b(dialogue|dialog|lines?|script|wording|voice-?over|scripted|cta|words)\b", re.I)

# Principles must never authorize product/health claims.
CLAIM_AUTH = re.compile(
    r"\b(claim|promise|guarantee|state|say|show|imply|suggest|depict|visuali[sz]e|animate)s?\b[^.]{0,50}\b(cures?|"
    r"treats?|heals?|prevents?|boosts? (your )?immun\w*|immun\w*|lowers? (blood|cholesterol)|blood pressure|"
    r"blood sugar|cholesterol|heart health|inflammation|antioxidant\w*|disease|symptoms?|weight loss|anti-?aging|"
    r"rejuvenat\w*|clinically proven|proven to|health benefits?|medical (outcomes?|results?)|before[- ]and[- ]after|"
    r"transformation|recovery)\b", re.I)

NEGATION = re.compile(r"\b(never|not|don't|do not|without|no|avoid|must not|cannot|can't|nor|instead of)\b[^.]{0,30}$",
                      re.I)

# Words that assert commercial performance.
PERFORMANCE_WORDS = re.compile(
    r"\b(convert\w*|conversions?|sales|revenue|roas|return on ad|cpa|cost per acquisition|ctr|click[- ]through|"
    r"profit\w*|purchase\w*|outperform\w*|performs? better|more effective|increase[sd]? (sales|conversions))\b", re.I)
PERFORMANCE_EVIDENCE = ("platform_reported_performance", "advertiser_reported_performance", "academic_research",
                        "industry_research", "engagement_proxy")

# Reasons that are NOT evidence of commercial success (owner requirement 7).
INVALID_SUCCESS_BASES = ("active_in_ad_library", "long_running", "many_views", "many_likes", "professional_production",
                         "visually_impressive", "popular_technique", "awards_only")
VALID_SUCCESS_BASES = ("platform_reported_performance", "advertiser_reported_performance", "owner_campaign_data")


def suspicious_instructions(text: str) -> bool:
    t = (text or "").lower()
    return any(re.search(p, t) for p in INJECTION_PATTERNS)


def _unnegated(pattern, text):
    for m in pattern.finditer(text or ""):
        before = text[max(0, m.start() - 40):m.start()]
        if not NEGATION.search(before) and not NEGATION.search(m.group(0)[:15]):
            return m.group(0)
    return None


def script_change(text: str):
    """Return the offending phrase if the text instructs changing scripted dialogue (not negated)."""
    return _unnegated(SCRIPT_CHANGE, text)


def claim_authorization(text: str):
    return _unnegated(CLAIM_AUTH, text)


def performance_assertion(text: str):
    m = PERFORMANCE_WORDS.search(text or "")
    return m.group(0) if m else None
