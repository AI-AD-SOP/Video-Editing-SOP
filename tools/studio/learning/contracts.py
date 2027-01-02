"""Integration contracts between the learning engine and the production lifecycle.

Every production stage that plans, generates, checks or repairs MUST:
    1. ctx = learning_context(studio, stage=..., <task facts>)      # retrieve + log
    2. use ctx["lessons"] (critical ones flagged must_address)       # as advisory input
    3. store.record_application(task, lesson, decision='applied'|'excluded', influenced=..., exclusion_reason=...)
    4. store.close_task(task)                                         # refuses if a critical lesson was ignored
    5. later: store.record_recurrence(task, lesson, recurred=..., ref=...)

STAGE_STATUS says, honestly, which consumers exist today. "manual" means Claude performs the stage by hand
in a session using the CLI (studio learning context / apply / close); "engine" means automated code.
"""

from .retrieval import STAGES, RetrievalContext, retrieve
from .store import LearningStore

STAGE_STATUS = {
    "script_analysis": {"consumer": "manual (Claude in session)", "engine_phase": 6},
    "advertising_research": {"consumer": "not yet: research engine", "engine_phase": 5},
    "mega_context": {"consumer": "manual (Claude in session)", "engine_phase": 6},
    "shot_planning": {"consumer": "manual (Claude in session)", "engine_phase": 6},
    "logical_reasoning": {"consumer": "manual; deterministic checks in studio validate", "engine_phase": 7},
    "continuity_analysis": {"consumer": "manual; deterministic transition check", "engine_phase": 7},
    "prompt_preparation": {"consumer": "not yet: brief extractor", "engine_phase": 6},
    "pre_generation_validation": {"consumer": "manual; studio validate", "engine_phase": 7},
    "post_generation_qc": {"consumer": "not yet: no video-analysis engine", "engine_phase": 9},
    "selective_repair": {"consumer": "not yet: repair engine", "engine_phase": 9},
    "final_review": {"consumer": "not yet: assembly", "engine_phase": 12},
    **{s: {"consumer": "manual now; mega context engine later", "engine_phase": 6}
       for s in ("narrative_planning", "creative_direction", "character_development", "opening_hook_planning",
                 "shot_design", "camera_direction", "emotional_progression", "scene_transitions",
                 "retention_planning", "product_integration", "final_scene_planning")},
}
assert set(STAGE_STATUS) == set(STAGES)


def learning_context(studio, stage: str, include_research: bool = True, research_limit: int = 8, **facts) -> dict:
    """Retrieve lessons AND (Phase 5) research principles for one task, tracked under one TASK id.

    facts = RetrievalContext fields (brand, project, shot_tags, emotional_effect, creative_problem, ...).
    """
    ctx = RetrievalContext(stage=stage, **{k: (tuple(v) if isinstance(v, (list, set)) else v)
                                           for k, v in facts.items()})
    result = retrieve(LearningStore(studio), ctx)
    if include_research:
        from ..research.retrieval import retrieve_research
        from ..research.store import ResearchStore
        result["research"] = retrieve_research(ResearchStore(studio), ctx, limit=research_limit,
                                               task_uid=result["task_uid"])
    return result
