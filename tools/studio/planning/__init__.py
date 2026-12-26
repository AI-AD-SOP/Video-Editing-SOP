"""Phase 6 mega context generation engine (deterministic tooling around Claude-authored creative plans).

Claude (creative-director role) AUTHORS plan/shot-plan.json (schema 2). This package intakes sources, runs mandatory
knowledge retrieval, validates, versions, records independent reviews, renders the mega context + index + owner
overview, compiles segment briefs and tracks resumable planning state. See docs/production/PLANNING_ENGINE.md.
"""

from .compiler import UNVERIFIED_PROFILE, compile_all, compile_segment
from .intake import ingest_script, init_project, parse_script, register_asset
from .knowledge import record_applications, run_knowledge_retrieval
from .render import render_all, show
from .state import (approve_plan, plan_approval_status, plan_fingerprint, plan_status, readiness, record_plan_version,
                    record_review, set_stage)
from .validate import validate_bundle, validate_project_plan
