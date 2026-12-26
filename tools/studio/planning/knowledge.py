"""Mandatory knowledge retrieval for creative planning (Phase 4 lessons + Phase 5 research).

run_knowledge_retrieval() performs a fixed set of planning-stage retrievals plus scene-specific retrievals derived
from the plan (opening, conversations, product scenes, transitions, final scene), logs each as a Phase 4 task, and
writes plan/knowledge-context.json with every retrieved item (uid, kind, title, guidance, must_address, task).
The planner may cite ONLY these items; the validator enforces that and that critical items are addressed.
record_applications() writes the plan's knowledge_applications back to the Phase 4 application records.
"""

import json
from pathlib import Path

from ..learning import LearningError, learning_context

BASE_QUERIES = [
    ("script_analysis", {}),
    ("narrative_planning", {}),
    ("creative_direction", {}),
    ("character_development", {"interactions": ("conversation",)}),
    ("opening_hook_planning", {"scene_type": "opening"}),
    ("shot_design", {"interactions": ("emotional_conversation",)}),
    ("camera_direction", {"interactions": ("two_characters",)}),
    ("emotional_progression", {"emotional_effect": ("empathy", "joy")}),
    ("scene_transitions", {"shot_tags": ("continuation",)}),
    ("retention_planning", {"creative_problem": "boring"}),
    ("product_integration", {"scene_type": "product_reveal", "product_visibility": "high"}),
    ("final_scene_planning", {"scene_type": "ending"}),
    ("continuity_analysis", {"shot_tags": ("continuation", "new_day")}),
    ("prompt_preparation", {}),
    # compliance boundaries are tagged to these stages; without them claim guidance was not retrieved (found in demo)
    ("mega_context", {}),
    ("post_generation_qc", {}),
]


def run_knowledge_retrieval(studio, project, *, brand, extra_queries=()):
    pdir = Path(studio.root) / "projects" / project
    items, tasks = {}, []
    for stage, facts in list(BASE_QUERIES) + list(extra_queries):
        ctx = learning_context(studio, stage, brand=brand, project=project, research_limit=6, **facts)
        tasks.append({"task_uid": ctx["task_uid"], "stage": stage, "facts": facts,
                      "lessons": len(ctx["lessons"]), "research": len(ctx["research"]["principles"])})
        for l in ctx["lessons"]:
            it = items.setdefault(l["uid"], {"uid": l["uid"], "kind": "lesson", "title": l["title"],
                                             "guidance": l["statement"], "scope": l["scope"], "status": l["status"],
                                             "confidence": l["confidence"], "must_address": False, "tasks": [],
                                             "warnings": l["warnings"]})
            it["must_address"] = it["must_address"] or l["must_address"]
            it["tasks"].append(ctx["task_uid"])
        for p in ctx["research"]["principles"]:
            it = items.setdefault(p["uid"], {"uid": p["uid"], "kind": "research", "title": p["title"],
                                             "guidance": p["implementation_guidance"], "area": p["area"],
                                             "confidence": p["confidence"], "mega_context": p["mega_context_application"],
                                             "qc": p["qc_application"], "avoid_when": p["avoid_when"],
                                             "sources": sorted({e["source"] for e in p["evidence"]}),
                                             "must_address": False, "tasks": [], "warnings": p["warnings"]})
            it["tasks"].append(ctx["task_uid"])
    out = {"project": project, "generated_at": studio.now_iso(), "tasks": tasks,
           "notice": "Advisory knowledge. Cite only these items. Research shapes visual presentation only; it never "
                     "changes the script, authorizes claims or overrides the SOP/owner decisions. Phase 5 inspected only "
                     "one real ad, by 9 sampled frames; most research is platform guidance, craft convention or abstracts.",
           "items": sorted(items.values(), key=lambda i: i["uid"])}
    (pdir / "plan" / "knowledge-context.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    return out


def record_applications(studio, project):
    """Mirror plan.knowledge_applications into Phase 4 lesson_applications and close the retrieval tasks."""
    pdir = Path(studio.root) / "projects" / project
    plan = json.loads((pdir / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
    kc = json.loads((pdir / "plan" / "knowledge-context.json").read_text(encoding="utf-8"))
    L = studio.learning
    apps = {a["item"]: a for a in plan["knowledge_applications"]}
    recorded = 0
    for it in kc["items"]:
        a = apps.get(it["uid"])
        for task in it["tasks"]:
            if a is None:
                continue
            try:
                L.record_application(task, it["uid"], decision=a["decision"],
                                     influenced=a.get("influenced") if a["decision"] == "applied" else None,
                                     exclusion_reason=a.get("reason") if a["decision"] == "excluded" else None)
                recorded += 1
            except LearningError:
                pass
    closed = 0
    for t in kc["tasks"]:
        L.close_task(t["task_uid"])
        closed += 1
    return {"applications_recorded": recorded, "tasks_closed": closed}
