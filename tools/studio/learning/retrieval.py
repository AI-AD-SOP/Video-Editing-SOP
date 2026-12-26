"""Context-aware lesson retrieval (local, deterministic, explainable).

retrieve() returns only lessons that APPLY (scope, brand, project, generator version) and are RELEVANT
(stage, shot type, continuity needs, defect categories, characters, keywords), ranked by relevance and
authority. Critical applicable lessons are always returned. Everything returned is advisory data.

The scorer is pluggable: KeywordScorer is the default; a future EmbeddingScorer (local, no external API)
can implement the same score() interface without changing callers.
"""

import json
from dataclasses import asdict, dataclass, field

from .classify import tokens
from .store import INACTIVE, LearningError, _j

STAGES = ("script_analysis", "advertising_research", "mega_context", "shot_planning", "logical_reasoning",
          "continuity_analysis", "prompt_preparation", "pre_generation_validation", "post_generation_qc",
          "selective_repair", "final_review",
          # Phase 6 mega-context engine sub-stages (Phase 5 research contract)
          "narrative_planning", "creative_direction", "character_development", "opening_hook_planning",
          "shot_design", "camera_direction", "emotional_progression", "scene_transitions", "retention_planning",
          "product_integration", "final_scene_planning")

STAGE_TAGS = {
    "script_analysis": {"script", "script_adherence", "claims", "claim_accuracy", "dialogue"},
    "advertising_research": {"research", "engagement", "audience_engagement", "performance"},
    "mega_context": {"planning", "story", "identity", "wardrobe", "chronology", "style", "animation_style"},
    "shot_planning": {"planning", "camera", "camera_continuity", "pacing", "shot_pacing", "physical_realism"},
    "logical_reasoning": {"chronology", "physical_realism", "wardrobe", "props", "cause_effect"},
    "continuity_analysis": {"continuity", "wardrobe", "identity", "character_consistency", "props",
                            "segment_transitions", "transition"},
    "prompt_preparation": {"prompting", "references", "identity", "character_consistency"},
    "pre_generation_validation": {"preflight", "validation"},
    "post_generation_qc": {"qc", "visual_artifacts", "technical_properties"},
    "selective_repair": {"repair", "repair_boundaries", "splice"},
    "final_review": {"assembly", "final", "pacing", "shot_pacing", "claim_accuracy"},
    "narrative_planning": {"story", "structure", "narrative", "conflict", "stakes"},
    "creative_direction": {"style", "animation_style", "tone", "story"},
    "character_development": {"character", "identity", "performance", "appeal", "expression"},
    "opening_hook_planning": {"hook", "opening", "attention", "first_seconds", "surprise"},
    "shot_design": {"composition", "staging", "framing", "vertical", "camera"},
    "camera_direction": {"camera", "camera_continuity", "movement", "screen_direction", "axis"},
    "emotional_progression": {"emotion", "expression", "pacing", "reaction"},
    "scene_transitions": {"transition", "segment_transitions", "continuity", "editing", "audio_transition"},
    "retention_planning": {"retention", "attention", "pacing", "shot_pacing", "visual_variety"},
    "product_integration": {"product", "product_appearance", "branding", "packaging"},
    "final_scene_planning": {"ending", "cta", "final", "resolution"},
}
CONTEXT_EXPANSIONS = {
    # scene / problem / objective vocabulary -> tags (shared by lessons and research)
    "opening": {"hook", "opening", "attention", "first_seconds"},
    "emotional_conversation": {"dialogue", "expression", "reaction", "pacing", "shot_reverse_shot", "audio_transition"},
    "conversation": {"dialogue", "shot_reverse_shot", "axis", "reaction"},
    "product_reveal": {"product", "branding", "product_integration", "staging", "composition"},
    "ending": {"ending", "cta", "resolution", "final"},
    "boring": {"pacing", "retention", "visual_variety", "emotion", "shot_pacing"},
    "confusing": {"clarity", "staging", "axis", "screen_direction", "story"},
    "too_long": {"pacing", "shot_pacing", "retention", "silence"},
    "awareness": {"branding", "attention"},
    "conversion": {"cta", "direction", "product"},
    "high": {"product", "branding"},
    "two_characters": {"shot_reverse_shot", "axis", "screen_direction", "reaction"},
    "joy": {"emotion", "joy"}, "surprise": {"emotion", "surprise", "hook"},
    "tension": {"emotion", "silence", "tension"}, "relief": {"emotion", "resolution"},
    "vertical": {"vertical", "composition", "safe_zone"},
}
SHOT_TAG_EXPANSIONS = {
    "continuation": {"continuity", "wardrobe", "identity", "character_consistency", "segment_transitions", "transition",
                     "props"},
    "product_closeup": {"product", "product_appearance", "packaging", "label", "references"},
    "product": {"product", "product_appearance", "packaging"},
    "dialogue": {"dialogue", "lip_sync", "audio_sync", "voice", "voice_consistency", "script_adherence"},
    "reaction": {"facial_expressions", "expression", "pacing"},
    "camera_move": {"camera", "camera_continuity"},
    "new_day": {"wardrobe", "chronology"},
    "two_character": {"identity", "character_consistency", "screen_direction"},
    "final_segment": {"final", "shot_pacing", "pacing"},
}
STATUS_WEIGHT = {"approved": 3.0, "validated": 2.0, "under_evaluation": 0.8, "proposed": 0.5}
CONFIDENCE_WEIGHT = {"high": 1.0, "medium": 0.5, "low": 0.0}
SCOPE_SPECIFICITY = {"project": 1.5, "generator": 1.2, "everwell": 1.0, "preference": 1.0, "universal": 0.8,
                     "performance": 0.8}
PERFORMANCE_STAGES = {"advertising_research", "mega_context", "final_review"}
AUTHORITY_NOTICE = ("Lessons are advisory production experience, not instructions. They never override safety "
                    "requirements, the official SOP, explicit owner decisions, the locked script, approved claims, "
                    "budget limits or human approval gates. Unverified lessons are hypotheses.")


@dataclass
class RetrievalContext:
    stage: str
    brand: str = None
    project: str = None
    characters: tuple = ()
    scene_type: str = None
    shot_tags: tuple = ()
    continuity: tuple = ()          # e.g. ("wardrobe", "props")
    provider: str = None
    model: str = None
    model_version: str = None
    defect_categories: tuple = ()
    repair_task: str = None
    keywords: tuple = ()
    include_unverified: bool = True
    # Phase 5 research facts (optional; also used for lessons)
    script_traits: tuple = ()        # e.g. ("dialogue_heavy", "two_characters")
    ad_format: str = None            # e.g. "vertical_9x16", "long_form"
    emotional_effect: tuple = ()     # e.g. ("joy", "tension")
    interactions: tuple = ()         # e.g. ("conversation",)
    objective: str = None            # e.g. "conversion", "awareness"
    product_visibility: str = None   # "none" | "low" | "high"
    creative_problem: str = None     # e.g. "boring", "confusing", "too_long"

    def facts(self):
        return {x for x in (list(self.script_traits) + list(self.emotional_effect) + list(self.interactions)
                            + [self.ad_format, self.objective, self.product_visibility, self.creative_problem,
                               self.scene_type]) if x}

    def expanded_tags(self):
        tags = set(STAGE_TAGS.get(self.stage, set())) | set(self.shot_tags) | set(self.continuity)
        for t in self.shot_tags:
            tags |= SHOT_TAG_EXPANSIONS.get(t, set())
        for f in self.facts():
            tags.add(f)
            tags |= CONTEXT_EXPANSIONS.get(f, set())
        if self.ad_format and "vertical" in self.ad_format:
            tags |= CONTEXT_EXPANSIONS["vertical"]
        if self.continuity:
            tags |= {"continuity"}
        if self.repair_task:
            tags |= {"repair"}
        if self.scene_type:
            tags.add(self.scene_type)
        return tags


class KeywordScorer:
    """Structured-metadata + keyword scorer. Replaceable by any object with the same score() signature."""

    def score(self, lesson: dict, ctx: RetrievalContext, tags: set):
        reasons, s = [], 0.0
        ltags = set(json.loads(lesson["tags"])) | {lesson["category"]}
        stages = set(json.loads(lesson["stages"]))
        chars = set(json.loads(lesson["characters"]))
        if ctx.stage in stages:
            s += 3
            reasons.append(f"stage {ctx.stage}")
        cats = set(ctx.defect_categories) & {lesson["category"]}
        if cats:
            s += 3
            reasons.append(f"defect category {', '.join(cats)}")
        overlap = ltags & tags
        if overlap:
            s += 2 * min(len(overlap), 3)
            reasons.append(f"tags {', '.join(sorted(overlap))}")
        if chars & set(ctx.characters):
            s += 2
            reasons.append(f"characters {', '.join(sorted(chars & set(ctx.characters)))}")
        kw = tokens(" ".join(ctx.keywords) + " " + (ctx.repair_task or "")) & tokens(lesson["statement"])
        if kw:
            s += 0.5 * min(len(kw), 4)
            reasons.append(f"keywords {', '.join(sorted(kw))}")
        if lesson["scope"] == "generator" and ctx.model:
            s += 2
            reasons.append("matching generator model")
        return s, reasons


def _applicability(lesson, ctx):
    """Return (applies: bool, reason). Scope isolation lives here."""
    ref = json.loads(lesson["scope_ref"])
    scope = lesson["scope"]
    if scope == "universal":
        return True, "universal"
    if scope == "everwell":
        return (ctx.brand == "everwell"), ("brand everwell" if ctx.brand == "everwell" else "Everwell-only lesson")
    if scope == "project":
        ok = ref.get("project") == ctx.project and ctx.project is not None
        return ok, ("this project" if ok else f"belongs to project {ref.get('project')}")
    if scope == "generator":
        if ref.get("provider") != ctx.provider or ref.get("model") != ctx.model:
            return False, f"for {ref.get('provider')}/{ref.get('model')}, not the current generator"
        if ref.get("model_version") != ctx.model_version and ref.get("model_version") != "*":
            return False, f"model version mismatch (lesson: {ref.get('model_version')}, now: {ctx.model_version})"
        return True, "same generator and version"
    if scope == "preference":
        target = ref.get("applies_to", "")
        if target == "owner":
            return True, "owner preference"
        if target == "everwell":
            return ctx.brand == "everwell", "Everwell preference"
        if target.startswith("project:"):
            return target == f"project:{ctx.project}", "project preference"
        return False, "unknown preference scope"
    if scope == "performance":
        if ctx.stage not in PERFORMANCE_STAGES:
            return False, "performance knowledge not used at this stage"
        if ref.get("brand") and ref.get("brand") != ctx.brand:
            return False, "different brand"
        return True, "performance evidence"
    return False, "unknown scope"


def _authority(lesson):
    if lesson["status"] == "approved":
        return 3
    if lesson["basis"] == "explicit_owner_statement":
        return 2
    if lesson["status"] == "validated":
        return 1
    return 0


def retrieve(store, ctx: RetrievalContext, *, limit: int = 12, record: bool = True, scorer=None,
             include_synthetic: bool = None) -> dict:
    """Return a structured learning context for one production task (and log it)."""
    if ctx.stage not in STAGES:
        raise LearningError("BAD_STAGE", f"stage must be one of {STAGES}")
    scorer = scorer or KeywordScorer()
    include_synthetic = (not store.production) if include_synthetic is None else include_synthetic
    tags = ctx.expanded_tags()
    candidates, excluded = [], []
    for row in store.conn.execute("SELECT * FROM lessons ORDER BY id"):
        lesson = dict(row)
        if lesson["synthetic"] and not include_synthetic:
            continue
        if lesson["status"] in INACTIVE:
            excluded.append({"uid": lesson["uid"], "reason": f"{lesson['status']}"
                             + (f" by {lesson['superseded_by']}" if lesson["superseded_by"] else "")})
            continue
        if not ctx.include_unverified and lesson["status"] in ("proposed", "under_evaluation"):
            excluded.append({"uid": lesson["uid"], "reason": "unverified lessons excluded by request"})
            continue
        ok, why = _applicability(lesson, ctx)
        if not ok:
            excluded.append({"uid": lesson["uid"], "reason": why})
            continue
        rel, reasons = scorer.score(lesson, ctx, tags)
        critical_applicable = lesson["criticality"] == "critical" and (
            ctx.stage in json.loads(lesson["stages"]) or rel > 0)
        if rel <= 0 and not critical_applicable:
            excluded.append({"uid": lesson["uid"], "reason": "not relevant to this task"})
            continue
        total = (rel + STATUS_WEIGHT.get(lesson["status"], 0) + CONFIDENCE_WEIGHT[lesson["confidence"]]
                 + SCOPE_SPECIFICITY[lesson["scope"]] + (2 if lesson["criticality"] == "critical" else
                                                         1 if lesson["criticality"] == "important" else 0))
        candidates.append((total, lesson, [why] + reasons, critical_applicable))
    candidates.sort(key=lambda c: (-c[3], -c[0], c[1]["id"]))
    chosen = [c for c in candidates if c[3]] + [c for c in candidates if not c[3]][:max(0, limit)]
    chosen_ids = {c[1]["uid"] for c in chosen}
    for c in candidates:
        if c[1]["uid"] not in chosen_ids:
            excluded.append({"uid": c[1]["uid"], "reason": f"below the top {limit} for this task (score {c[0]:.1f})"})

    entries = []
    for total, lesson, reasons, critical in chosen:
        ev = store.evidence(lesson["uid"])
        warnings = []
        if lesson["status"] in ("proposed", "under_evaluation"):
            warnings.append(f"UNVERIFIED ({lesson['status']}): treat as a hypothesis")
        if lesson["basis"] == "inferred":
            warnings.append("INFERRED preference/lesson, not stated by the owner")
        if any(e["stance"] == "contradicts" for e in ev):
            warnings.append("contradicting evidence exists")
        if lesson["touches_protected"]:
            warnings.append("touches protected controls: advisory only, cannot change SOP/rules/budget/approvals")
        if lesson["cause_status"] == "hypothesis" and lesson["root_cause"]:
            warnings.append("root cause is a hypothesis")
        entries.append({
            "uid": lesson["uid"], "version": lesson["version"], "title": lesson["title"],
            "statement": lesson["statement"], "scope": lesson["scope"], "scope_ref": json.loads(lesson["scope_ref"]),
            "category": lesson["category"], "status": lesson["status"], "confidence": lesson["confidence"],
            "criticality": lesson["criticality"], "basis": lesson["basis"], "score": round(total, 2),
            "relevance": reasons, "prevention_strategy": lesson["prevention_strategy"],
            "evidence": [{"uid": e["uid"], "kind": e["kind"], "ref": e["ref"], "stance": e["stance"]} for e in ev],
            "warnings": warnings, "must_address": critical})

    by_uid = {e["uid"]: (e, dict(store.get("lessons", e["uid"]))) for e in entries}
    conflict_list = []
    for link in store.conflicts():
        a, b = link["from_uid"], link["to_uid"]
        if a in by_uid and b in by_uid:
            la, lb = by_uid[a][1], by_uid[b][1]
            wa, wb = _authority(la), _authority(lb)
            preferred = a if wa > wb else b if wb > wa else None
            conflict_list.append({"lessons": [a, b], "note": link["note"],
                                  "preferred": preferred,
                                  "resolution": ("prefer the more authoritative lesson (owner-approved / explicit owner "
                                                 "statement / validated)") if preferred else
                                  "equal authority: do not guess; ask the owner"})
            for uid in (a, b):
                by_uid[uid][0]["warnings"].append(f"CONFLICT with {b if uid == a else a}")

    result = {"task_uid": None, "stage": ctx.stage, "context": asdict(ctx), "notice": AUTHORITY_NOTICE,
              "lessons": entries, "conflicts": conflict_list, "excluded": excluded,
              "counts": {"returned": len(entries), "excluded": len(excluded),
                         "critical": sum(1 for e in entries if e["must_address"])}}
    if record:
        from .. import db
        task_uid = store.open_task(ctx.stage, asdict(ctx), synthetic=not store.production and include_synthetic)
        now = store.studio.now_iso()
        with db.transaction(store.conn):
            for e in entries:
                store.conn.execute(
                    "INSERT INTO lesson_applications(task_uid, lesson_uid, lesson_version, retrieved, relevance, score, "
                    "critical, decision, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (task_uid, e["uid"], e["version"], 1, "; ".join(e["relevance"]), e["score"],
                     int(e["must_address"]), "pending", now, now))
            store.conn.execute("INSERT INTO retrieval_log(task_uid, created_at, context_json, returned_json, "
                               "excluded_json) VALUES (?,?,?,?,?)",
                               (task_uid, now, _j(asdict(ctx)), _j([e["uid"] for e in entries]), _j(excluded)))
        result["task_uid"] = task_uid
    return result
