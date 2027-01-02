"""AI Ad Studio core: persistent state, budget guard, and segment approval gate.

Usage:
    from studio import Studio
    with Studio() as s:
        s.budget.summary()
"""

import os
from datetime import datetime
from pathlib import Path

from . import db
from .budget import BudgetGuard
from .segments import SegmentManager

DEFAULT_ROOT = Path(__file__).resolve().parents[2]


class Studio:
    def __init__(self, root=None, *, environ=None, clock=None):
        self.root = Path(root or os.environ.get("STUDIO_HOME") or DEFAULT_ROOT).resolve()
        self.environ = environ if environ is not None else os.environ
        self._clock = clock or (lambda: datetime.now().astimezone())
        self.db_path = self.root / "state" / "studio.db"
        self.conn = db.connect(self.db_path)
        self.budget = BudgetGuard(self)
        self.segments = SegmentManager(self)

    @property
    def learning(self):
        from .learning import LearningStore
        return LearningStore(self)

    def now(self):
        return self._clock()

    def now_iso(self) -> str:
        return self.now().isoformat(timespec="seconds")

    def today(self) -> str:
        return self.now().date().isoformat()

    def backup(self):
        stamp = self.now().strftime("%Y%m%d-%H%M%S")
        return db.backup(self.conn, self.root / "state" / "backups" / f"studio-{stamp}.db")

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
