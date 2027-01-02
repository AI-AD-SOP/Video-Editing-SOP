"""Strict JSON schemas for every model role (section 13) and a stdlib validator for them.

The schemas follow the strict structured-output subset (every property required, additionalProperties false,
optional values expressed as a null type), so the same schema can be sent to an API that enforces it AND re-checked
locally. Local validation always runs: a provider-side guarantee is never trusted on its own, and manual imports and
simulated responses go through exactly the same checks. Model output is DATA: nothing in it is executed.
"""

TEMPLATE_VERSION = "10.0"


def s(t):
    return {"type": t}


def ns(t):
    return {"type": [t, "null"]}


def arr(items):
    return {"type": "array", "items": items}


def obj(props, required=None):
    return {"type": "object", "properties": props, "required": list(required or props), "additionalProperties": False}


def enum(*v):
    return {"type": "string", "enum": list(v)}


SEVERITY = enum("BLOCKER", "MAJOR", "MINOR", "NOTE")
QC_SEVERITY = enum("critical", "major", "minor")
CONFIDENCE = enum("high", "medium", "low")
EVIDENCE_REQUEST = obj({"what": s("string"), "why": s("string"), "interval": ns("string")})

PLAN_FINDING = obj({
    "id": s("string"), "location": s("string"), "category": enum(
        "logic", "contradiction", "template_contamination", "timing", "product_reference", "wardrobe_day",
        "character_movement", "claims", "pacing", "visual_execution", "continuity", "script_integrity", "other"),
    "severity": SEVERITY, "requirement": s("string"), "evidence": s("string"), "reason": s("string"),
    "suggestion": s("string"), "uncertainty": s("string")})

ROLE_SCHEMAS = {
    # creative director / shot planner / mega-context author: a COMPLETE proposed shot plan (schema 2) as a JSON string
    # (the plan schema is large and project-specific; it is parsed and validated by the deterministic plan validator)
    "plan_draft": obj({
        "plan_json": s("string"), "rationale": s("string"),
        "line_allocation": arr(obj({"line_id": s("string"), "shot_id": s("string"), "seconds": s("number")})),
        "intentional_changes": arr(obj({"what": s("string"), "why": s("string"), "shot_id": s("string")})),
        "sources_used": arr(s("string")), "open_questions": arr(s("string"))}),
    "plan_critique": obj({"summary": s("string"), "findings": arr(PLAN_FINDING),
                          "evidence_requests": arr(EVIDENCE_REQUEST)}),
    "continuity_review": obj({"summary": s("string"), "findings": arr(PLAN_FINDING),
                              "evidence_requests": arr(EVIDENCE_REQUEST)}),
    "prompt_review": obj({
        "suggestions": arr(obj({"id": s("string"), "area": enum("shot_phrasing", "ordering", "action", "references",
                                                                  "negative_constraints", "clarity", "other"),
                                "current": s("string"), "proposed": s("string"), "reason": s("string")})),
        "revised_prompt": ns("string"), "conflicts": arr(s("string"))}),
    "visual_qc": obj({
        "coverage": obj({"frames_viewed": arr(s("string")), "modality": enum("still_images"),
                         "limitations": s("string")}),
        "findings": arr(obj({
            "category": s("string"), "verdict": enum("pass", "fail", "uncertain", "requires_human"),
            "kind": enum("visual_observation", "visual_hypothesis", "subjective_preference"),
            "description": s("string"), "frame_ids": arr(s("string")), "start": ns("number"), "end": ns("number"),
            "severity": {"type": ["string", "null"], "enum": ["critical", "major", "minor", None]},
            "confidence": CONFIDENCE, "expected": s("string"), "observed": s("string")})),
        "unverified": arr(s("string")), "evidence_requests": arr(EVIDENCE_REQUEST)}),
    "repair_advice": obj({
        "recommended_level": {"type": "integer", "minimum": 1, "maximum": 6}, "interval": arr(s("number")),
        "generate_seconds": ns("integer"), "replacement_seconds": ns("number"), "rationale": s("string"),
        "join_risks": arr(s("string")), "other_risks": arr(s("string")),
        "rejected_alternatives": arr(obj({"level": s("integer"), "why_not": s("string")})),
        "evidence_requests": arr(EVIDENCE_REQUEST)}),
    "reference_analysis": obj({
        "observations": arr(obj({"section": enum("opening", "storytelling", "cinematography", "editing", "performance",
                                                 "audio", "feasibility"),
                                 "aspect": s("string"), "start_tc": ns("string"), "end_tc": ns("string"),
                                 "observation": s("string"), "frame_ids": arr(s("string"))})),
        "transferable_principles": arr(obj({"technique": s("string"), "why_it_may_work": s("string"),
                                            "avoid_when": s("string")})),
        "limitations": s("string")}),
    "plan_completion": obj({
        "patches": arr(obj({"path": s("string"), "value_json": s("string"), "reason": s("string")})),
        "unresolved": arr(s("string"))}),
    "learning_review": obj({
        "assessments": arr(obj({"lesson_uid": s("string"), "verdict": enum("supported", "unsupported", "needs_evidence"),
                                "scope_recommendation": enum("keep", "narrow", "broaden_needs_owner"),
                                "reasons": s("string")}))}),
}


def schema_for(role):
    from .roles import ROLES
    return ROLE_SCHEMAS[ROLES[role]["schema"]]


def validate(value, schema, path="$"):
    """Return a list of problems (empty = valid) for the strict subset used above."""
    p = []
    t = schema.get("type")
    types = t if isinstance(t, list) else [t]

    def is_type(v, ty):
        return {"string": isinstance(v, str), "number": isinstance(v, (int, float)) and not isinstance(v, bool),
                "integer": isinstance(v, int) and not isinstance(v, bool), "boolean": isinstance(v, bool),
                "null": v is None, "array": isinstance(v, list), "object": isinstance(v, dict)}[ty]
    if not any(is_type(value, ty) for ty in types):
        return [f"{path}: expected {t}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        p.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            p.append(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            p.append(f"{path}: above maximum {schema['maximum']}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                p.append(f"{path}.{k}: missing")
        if schema.get("additionalProperties") is False:
            for k in value:
                if k not in props:
                    p.append(f"{path}.{k}: unsupported field")
        for k, v in value.items():
            if k in props:
                p += validate(v, props[k], f"{path}.{k}")
    if isinstance(value, list) and "items" in schema:
        for i, v in enumerate(value):
            p += validate(v, schema["items"], f"{path}[{i}]")
    return p


__all__ = ["ROLE_SCHEMAS", "validate", "schema_for", "TEMPLATE_VERSION"]
