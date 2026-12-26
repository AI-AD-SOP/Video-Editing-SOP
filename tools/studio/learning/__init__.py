"""Phase 4 learning engine: structured, evidence-based production memory (not model training).

    from studio.learning import LearningStore, RetrievalContext, retrieve, learning_context
See docs/production/LEARNING_ENGINE.md.
"""

from .classify import classify_feedback, touches_protected
from .contracts import STAGE_STATUS, learning_context
from .report import format_report, learning_report
from .retrieval import AUTHORITY_NOTICE, STAGES, KeywordScorer, RetrievalContext, retrieve
from .store import LearningError, LearningStore, is_production_root

__all__ = ["LearningStore", "LearningError", "RetrievalContext", "retrieve", "learning_context", "learning_report",
           "format_report", "classify_feedback", "touches_protected", "STAGES", "STAGE_STATUS", "AUTHORITY_NOTICE",
           "KeywordScorer", "is_production_root"]
