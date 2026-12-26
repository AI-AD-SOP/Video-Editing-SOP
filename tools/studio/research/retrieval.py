"""Context-sensitive retrieval of creative principles (shares RetrievalContext and task tracking with Phase 4).

Returns a small, ranked, explained selection, never the whole database. Each principle carries its
evidence (findings → sources with reliability), confidence, Everwell applicability, limitations and warnings.
Principles are ADVISORY: they shape visual presentation only and never override the SOP, owner decisions, the
locked script, claims rules, budget limits or approval gates.
"""

import json

from ..learning.classify import tokens
from ..learning.retrieval import STAGES, RetrievalContext

RESEARCH_NOTICE = ("Research principles are advisory creative knowledge. They may shape how scripted material is "
                   "visually presented. They may never change, add, remove or reorder scripted dialogue, authorize "
                   "product or health claims, or override the SOP, owner decisions, budget limits or approvals. "
                   "Correlation in a source is not causation; platform and vendor figures are self-reported.")
CONF_W = {"high": 2.0, "medium": 1.0, "low": 0.3}
EVERWELL_W = {"high": 1.5, "medium": 0.8, "low": 0.2, "unknown": 0.4}
STATUS_W = {"active": 1.0, "contested": 0.3, "needs_revalidation": 0.2}


def _score(p, ctx: RetrievalContext, tags: set):
    reasons, s = [], 0.0
    stages = set(json.loads(p["stages"]))
    if ctx.stage in stages:
        s += 3
        reasons.append(f"stage {ctx.stage}")
    ptags = set(json.loads(p["tags"])) | {p["playbook_area"]}
    overlap = ptags & tags
    if overlap:
        s += 2 * min(len(overlap), 3)
        reasons.append(f"tags {', '.join(sorted(overlap))}")
    emo = set(json.loads(p["emotional_effects"])) & set(ctx.emotional_effect)
    if emo:
        s += 2
        reasons.append(f"emotional effect {', '.join(sorted(emo))}")
    scenes = set(json.loads(p["scene_types"])) & ({ctx.scene_type} | set(ctx.interactions) | {ctx.creative_problem})
    if scenes - {None}:
        s += 2
        reasons.append(f"scene/problem {', '.join(sorted(scenes - {None}))}")
    fmts = set(json.loads(p["formats"]))
    if ctx.ad_format and ctx.ad_format in fmts:
        s += 1
        reasons.append(f"format {ctx.ad_format}")
    kw = tokens(" ".join(ctx.keywords)) & tokens(f"{p['title']} {p['technique']}")
    if kw:
        s += 0.5 * min(len(kw), 4)
        reasons.append(f"keywords {', '.join(sorted(kw))}")
    return s, reasons


def retrieve_research(store, ctx: RetrievalContext, *, limit=8, task_uid=None, include_synthetic=None):
    """Return {'principles', 'excluded_count', 'notice', 'gaps'}; logs to the Phase 4 task if task_uid is given."""
    if ctx.stage not in STAGES:
        from .store import ResearchError
        raise ResearchError("BAD_STAGE", f"stage must be one of {STAGES}")
    include_synthetic = (not store.production) if include_synthetic is None else include_synthetic
    tags = ctx.expanded_tags()
    scored, excluded = [], 0
    for row in store.conn.execute("SELECT * FROM creative_principles WHERE status NOT IN ('superseded','retired')"):
        p = dict(row)
        if p["synthetic"] and not include_synthetic:
            continue
        rel, reasons = _score(p, ctx, tags)
        if rel < 3:  # needs more than a single weak tag match
            excluded += 1
            continue
        total = rel + CONF_W[p["confidence"]] + STATUS_W.get(p["status"], 0) + (
            EVERWELL_W[p["everwell_applicability"]] if ctx.brand == "everwell" else 0)
        scored.append((total, p, reasons))
    scored.sort(key=lambda x: (-x[0], x[1]["id"]))
    excluded += max(0, len(scored) - limit)
    out = []
    for total, p, reasons in scored[:limit]:
        ev = store.principle_evidence(p["uid"])
        warnings = []
        if p["status"] != "active":
            warnings.append(f"status {p['status']}: weigh with care")
        if any(e["stance"] == "contradicts" for e in ev):
            warnings.append("contradicting evidence exists")
        if any(e["finding_status"] in ("outdated", "needs_revalidation", "contested") for e in ev):
            warnings.append("some supporting findings are contested or need revalidation")
        if p["confidence"] == "low":
            warnings.append("low confidence: hypothesis to test, not a rule")
        if p["basis"] == "research" and ctx.brand == "everwell":
            warnings.append("research-based, not a confirmed Everwell preference")
        out.append({
            "uid": p["uid"], "version": p["version"], "area": p["playbook_area"], "title": p["title"],
            "technique": p["technique"], "implementation_guidance": p["implementation_guidance"],
            "mega_context_application": p["mega_context_application"], "qc_application": p["qc_application"],
            "avoid_when": p["avoid_when"], "generation_limitations": p["generation_limitations"],
            "confidence": p["confidence"], "everwell_applicability": p["everwell_applicability"],
            "basis": p["basis"], "score": round(total, 2), "relevance": reasons, "warnings": warnings,
            "evidence": [{"finding": e["finding_uid"], "stance": e["stance"], "type": e["evidence_type"],
                          "source": e["source_uid"], "reliability": e["reliability"], "url": e["url"]} for e in ev]})
    if task_uid:
        from .. import db
        now = store.studio.now_iso()
        with db.transaction(store.conn):
            for e in out:
                store.conn.execute(
                    "INSERT OR IGNORE INTO lesson_applications(task_uid, lesson_uid, lesson_version, retrieved, "
                    "relevance, score, critical, decision, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (task_uid, e["uid"], e["version"], 1, "; ".join(e["relevance"]), e["score"], 0, "pending", now, now))
    gaps = []
    if not out:
        gaps.append(f"no research principles match stage '{ctx.stage}' with these facts; consider targeted research")
    elif all(e["confidence"] == "low" for e in out):
        gaps.append("only low-confidence principles available for this task")
    return {"notice": RESEARCH_NOTICE, "principles": out, "excluded_count": excluded, "gaps": gaps}
