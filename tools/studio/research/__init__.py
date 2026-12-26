"""Phase 5 advertising research & creative intelligence (extends the Phase 4 learning engine).

    from studio.research import ResearchStore, retrieve_research, import_dataset
See docs/production/RESEARCH_ENGINE.md.
"""

from .importer import import_dataset
from .playbook import gaps, render_playbook, summary
from .retrieval import RESEARCH_NOTICE, retrieve_research
from .store import PLAYBOOK_AREAS, ResearchError, ResearchStore, url_key

__all__ = ["ResearchStore", "ResearchError", "retrieve_research", "import_dataset", "render_playbook", "summary",
           "gaps", "PLAYBOOK_AREAS", "RESEARCH_NOTICE", "url_key"]
