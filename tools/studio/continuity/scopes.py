"""Explicit instruction scopes for generation briefs (replaces the Phase 6 "repeat it in every shot" heuristic).

Every instruction has ONE scope and (except for the broad scopes) one target:

    universal    -  every generation (SOP / safety / honesty rules)               target: none
    brand        -  every ad for the brand                                        target: none
    project      -  every shot of this ad                                         target: none
    character    -  wherever that character appears                               target: character_id
    environment  -  wherever that location is used                                target: location_id
    scene        -  every shot of that scene                                      target: scene_id
    segment      -  every shot of that segment (even if not repeated per shot)    target: segment_id
    shot         -  only that shot                                                target: shot_id
    transition   -  only the cut between two shots                                target: "S01->S02"

Inheritance: a shot receives every instruction whose scope applies to it. Nothing is ever widened: a shot-scoped
instruction never reaches other shots, and repeating one in every shot does NOT promote it.
Conflict resolution: a narrower instruction may replace a broader one only through an explicit `overrides` link, and
only where the narrower one applies. Mandatory instructions (SOP, safety, claims, owner decisions) can never be
overridden; an attempt is a BLOCKER.

Sources of instructions:
  * UNIVERSAL below (SOP Section 01 and OD-005; mandatory)
  * plan["instructions"] (explicit, authored)
  * derived from bibles: product prohibitions (brand, mandatory), style consistency rules (project), character
    identity preservation (character), environment continuity rules (environment)
  * legacy per-shot lists shot.generation.critical_instructions / prohibited_changes (shot scope by definition)
"""

import re

from ..validation import BLOCKER, INFO, MAJOR, Issue

SCOPES = ("universal", "brand", "project", "character", "environment", "scene", "segment", "shot", "transition")
RANK = {s: i for i, s in enumerate(SCOPES)}
BROAD = ("universal", "brand", "project")
KINDS = ("critical", "prohibited")
SOURCES = ("sop", "owner_decision", "safety", "claims", "brand", "plan", "lesson", "research")
MANDATORY_SOURCES = {"sop", "owner_decision", "safety", "claims"}

UNIVERSAL = [
    {"instruction_id": "U-NO-ADDED-TEXT", "scope": "universal", "target": None, "kind": "prohibited",
     "text": "no captions, subtitles, watermarks or added on-screen text", "source": "sop", "mandatory": True,
     "basis": "SOP section 01"},
    {"instruction_id": "U-EXACT-DIALOGUE", "scope": "universal", "target": None, "kind": "prohibited",
     "text": "no dialogue other than the exact scripted lines, in order", "source": "sop", "mandatory": True,
     "basis": "SOP section 01 / script integrity"},
    {"instruction_id": "U-NO-IMPLIED-EFFECT", "scope": "universal", "target": None, "kind": "prohibited",
     "text": "no implied product effects, benefit claims or before/after transformation imagery",
     "source": "claims", "mandatory": True, "basis": "OD-005, honest-advertising rule"},
]


def norm(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def _derived(plan):
    out = []
    for i, t in enumerate((plan.get("product") or {}).get("prohibited", []), 1):
        out.append({"instruction_id": f"D-PRODUCT-{i}", "scope": "brand", "target": None, "kind": "prohibited",
                    "text": t, "source": "claims", "mandatory": True, "basis": "product bible"})
    for i, t in enumerate((plan.get("style_bible") or {}).get("consistency_rules", []), 1):
        out.append({"instruction_id": f"D-STYLE-{i}", "scope": "project", "target": None, "kind": "critical",
                    "text": t, "source": "plan", "mandatory": False, "basis": "style bible"})
    for c in plan.get("characters", []):
        for i, t in enumerate(c.get("identity_preservation", []), 1):
            out.append({"instruction_id": f"D-ID-{c['character_id']}-{i}", "scope": "character",
                        "target": c["character_id"], "kind": "critical", "text": t, "source": "plan",
                        "mandatory": False, "basis": "character bible: permanent identity"})
    for e in plan.get("environments", []):
        for i, t in enumerate(e.get("continuity_rules", []), 1):
            out.append({"instruction_id": f"D-ENV-{e['location_id']}-{i}", "scope": "environment",
                        "target": e["location_id"], "kind": "critical", "text": t, "source": "plan",
                        "mandatory": False, "basis": "environment bible"})
    for s in plan.get("shots", []):
        gen = s.get("generation") or {}
        for kind, key in (("critical", "critical_instructions"), ("prohibited", "prohibited_changes")):
            for i, t in enumerate(gen.get(key, []), 1):
                out.append({"instruction_id": f"S-{s['shot_id']}-{kind[0].upper()}{i}", "scope": "shot",
                            "target": s["shot_id"], "kind": kind, "text": t, "source": "plan", "mandatory": False,
                            "basis": f"shot {s['shot_id']} generation guidance"})
    return out


def collect(plan):
    """Every instruction that exists for this plan (universal + explicit + derived)."""
    explicit = []
    for x in plan.get("instructions", []) or []:
        if isinstance(x, dict):
            d = {"target": None, "mandatory": x.get("source") in MANDATORY_SOURCES, "basis": "plan instructions", **x}
            d["mandatory"] = bool(d["mandatory"]) or d.get("source") in MANDATORY_SOURCES
            explicit.append(d)
    return list(UNIVERSAL) + explicit + _derived(plan)


def _targets(plan):
    return {"character": {c["character_id"] for c in plan.get("characters", [])},
            "environment": {e["location_id"] for e in plan.get("environments", [])},
            "scene": {s["scene_id"] for s in plan.get("scenes", [])},
            "segment": {g["segment_id"] for g in plan.get("segments", [])},
            "shot": {s["shot_id"] for s in plan.get("shots", [])},
            "transition": {f"{t['from_shot']}->{t['to_shot']}" for t in plan.get("transitions", [])}}


def validate(plan):
    """Structural and conflict checks for explicit instructions."""
    issues, seen = [], set()
    targets = _targets(plan)
    allx = collect(plan)
    by_id = {x.get("instruction_id"): x for x in allx}
    for x in plan.get("instructions", []) or []:
        ref = f"instructions.{x.get('instruction_id', '?')}"
        iid = x.get("instruction_id")
        if not iid or iid in seen:
            issues.append(Issue(BLOCKER, "INSTRUCTION_ID", "instruction_id missing or duplicated", ref))
        seen.add(iid)
        if x.get("scope") not in SCOPES:
            issues.append(Issue(BLOCKER, "INSTRUCTION_SCOPE", f"scope must be one of {SCOPES}", ref))
            continue
        if x.get("kind") not in KINDS:
            issues.append(Issue(BLOCKER, "INSTRUCTION_KIND", f"kind must be one of {KINDS}", ref))
        if x.get("source") not in SOURCES:
            issues.append(Issue(BLOCKER, "INSTRUCTION_SOURCE", f"source must be one of {SOURCES}", ref))
        if not str(x.get("text", "")).strip():
            issues.append(Issue(BLOCKER, "INSTRUCTION_TEXT", "instruction text is empty", ref))
        if x["scope"] in BROAD:
            if x.get("target"):
                issues.append(Issue(MAJOR, "INSTRUCTION_TARGET", f"{x['scope']} instructions take no target", ref))
        elif x.get("target") not in targets[x["scope"]]:
            issues.append(Issue(BLOCKER, "INSTRUCTION_TARGET",
                                f"{x['scope']} target '{x.get('target')}' does not exist in the plan", ref))
        ov = x.get("overrides")
        if ov:
            base = by_id.get(ov)
            if base is None:
                issues.append(Issue(BLOCKER, "OVERRIDE_TARGET_MISSING", f"overrides unknown instruction {ov}", ref))
            elif base.get("mandatory"):
                issues.append(Issue(BLOCKER, "MANDATORY_OVERRIDE",
                                    f"{ov} is a mandatory {base.get('source')} requirement and can never be overridden",
                                    ref))
            elif RANK.get(x["scope"], 0) <= RANK.get(base.get("scope"), 0):
                issues.append(Issue(MAJOR, "OVERRIDE_NOT_NARROWER",
                                    "an override must be narrower than the instruction it replaces", ref))
            elif not str(x.get("reason", "")).strip():
                issues.append(Issue(MAJOR, "OVERRIDE_WITHOUT_REASON", "an override needs a reason", ref))
    # redundant shot-level copies of inherited instructions are harmless but noted
    for s in plan.get("shots", []):
        inherited = {norm(x["text"]) for x in applicable(plan, s, allx) if x["scope"] != "shot"}
        dup = [x for x in allx if x["scope"] == "shot" and x["target"] == s["shot_id"] and norm(x["text"]) in inherited]
        if dup:
            issues.append(Issue(INFO, "INSTRUCTION_REDUNDANT",
                                f"{len(dup)} shot-level instruction(s) repeat an inherited instruction", s["shot_id"]))
    return issues


def _applies(x, shot, transitions_touching):
    sc, tgt = x.get("scope"), x.get("target")
    if sc in BROAD:
        return True
    if sc == "character":
        return tgt in {c.get("character_id") for c in shot.get("characters", [])}
    if sc == "environment":
        return tgt == shot.get("location_id")
    if sc == "scene":
        return tgt == shot.get("scene_id")
    if sc == "segment":
        return tgt == shot.get("segment_id")
    if sc == "shot":
        return tgt == shot.get("shot_id")
    if sc == "transition":
        return tgt in transitions_touching
    return False


def applicable(plan, shot, allx=None):
    """Instructions that apply to one shot, after explicit overrides (mandatory ones are never removed)."""
    allx = allx if allx is not None else collect(plan)
    touching = {f"{t['from_shot']}->{t['to_shot']}" for t in plan.get("transitions", [])
                if shot.get("shot_id") in (t.get("from_shot"), t.get("to_shot"))}
    here = [x for x in allx if _applies(x, shot, touching)]
    overridden = {x["overrides"] for x in here if x.get("overrides")}
    return [x for x in here if x.get("mandatory") or x.get("instruction_id") not in overridden]


def for_segment(plan, segment_id):
    """Structured, de-duplicated instructions for one segment brief.

    Returns {"global": [...], "character": {id: [...]}, "environment": {id: [...]}, "scene": {id: [...]},
             "segment": [...], "shot": {shot_id: [...]}, "transition": {"A->B": [...]}, "overrides": [...]}.
    Each item: {id, kind, text, source, mandatory, except_in: [shot ids where an override replaces it]}.
    A shot-level instruction whose text equals an instruction it already inherits is dropped as redundant.
    """
    allx = collect(plan)
    shots = [s for s in plan.get("shots", []) if s.get("segment_id") == segment_id]
    sids = {s["shot_id"] for s in shots}
    per_shot = {s["shot_id"]: applicable(plan, s, allx) for s in shots}
    out = {"global": [], "character": {}, "environment": {}, "scene": {}, "segment": [], "shot": {},
           "transition": {}, "overrides": []}
    placed = {}

    def item(x):
        return {"id": x["instruction_id"], "kind": x["kind"], "text": x["text"], "source": x.get("source"),
                "mandatory": bool(x.get("mandatory")), "except_in": []}

    for sid, xs in per_shot.items():
        inherited = {norm(x["text"]) for x in xs if x["scope"] != "shot"}
        for x in xs:
            if x["scope"] == "shot" and norm(x["text"]) in inherited:
                continue
            key = x["instruction_id"]
            if key in placed:
                continue
            it = item(x)
            placed[key] = it
            sc = x["scope"]
            if sc in BROAD:
                out["global"].append(it)
            elif sc in ("character", "environment", "scene"):
                out[sc].setdefault(x["target"], []).append(it)
            elif sc == "segment":
                out["segment"].append(it)
            elif sc == "shot":
                out["shot"].setdefault(sid, []).append(it)
            elif sc == "transition":
                a_, _, b_ = str(x["target"]).partition("->")
                # a cut into the NEXT segment is that segment's opening: it belongs to its brief, not this one
                if b_ in sids:
                    out["transition"].setdefault(x["target"], []).append(it)
            if x.get("overrides"):
                out["overrides"].append({"id": key, "replaces": x["overrides"], "where": x["target"],
                                         "reason": x.get("reason", "")})
    # mark where a broader instruction is replaced by an override
    for o in out["overrides"]:
        base = placed.get(o["replaces"])
        if base is not None:
            where = [sid for sid in sids if o["id"] in {x["instruction_id"] for x in per_shot[sid]}]
            base["except_in"] = sorted(set(base["except_in"]) | set(where))
    for sid in sids:
        out["shot"].setdefault(sid, [])
    return out


def flatten(structured, kind):
    """Whole-segment texts of one kind (global + segment scopes) for summary lists."""
    return sorted({i["text"] for grp in ("global", "segment") for i in structured[grp] if i["kind"] == kind})


__all__ = ["SCOPES", "UNIVERSAL", "collect", "validate", "applicable", "for_segment", "flatten", "norm"]
