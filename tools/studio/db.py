"""SQLite storage for all persistent production state.

One file: state/studio.db. Survives restarts and new Claude Code sessions.
History tables are append-only (enforced by SQLite triggers).
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 14  # latest; see migrations.py

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Every budget configuration the owner authorized (or the system accepted as a pure tightening).
CREATE TABLE IF NOT EXISTS budget_authorizations (
    id INTEGER PRIMARY KEY,
    config_json TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    channel TEXT NOT NULL,              -- 'baseline-safe' | 'auto-tightening' | 'owner-terminal'
    operator TEXT,
    confirmation_nonce TEXT UNIQUE,
    created_at TEXT NOT NULL
);

-- One row per paid request attempt (reserved -> submitted -> completed/failed, or cancelled).
CREATE TABLE IF NOT EXISTS budget_transactions (
    id INTEGER PRIMARY KEY,
    project TEXT NOT NULL,
    segment_index INTEGER NOT NULL,
    provider TEXT NOT NULL,
    model TEXT,
    purpose TEXT,
    reason TEXT NOT NULL,               -- 'initial' | 'auto_retry' | 'repair'
    fingerprint TEXT NOT NULL,
    estimated_micro INTEGER NOT NULL,   -- credits x 1,000,000 (avoids rounding errors)
    actual_micro INTEGER,
    status TEXT NOT NULL CHECK (status IN ('reserved','submitted','completed','failed','cancelled')),
    external_task_id TEXT,
    error TEXT,
    confirmation_nonce TEXT UNIQUE,
    created_at TEXT NOT NULL,
    created_day TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_tx_fingerprint ON budget_transactions(fingerprint);
CREATE INDEX IF NOT EXISTS ix_tx_segment ON budget_transactions(project, segment_index);
CREATE INDEX IF NOT EXISTS ix_tx_day ON budget_transactions(created_day);

-- Audit log of every budget decision, allowed or blocked.
CREATE TABLE IF NOT EXISTS budget_decisions (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    project TEXT,
    segment_index INTEGER,
    fingerprint TEXT,
    estimated_micro INTEGER,
    allowed INTEGER NOT NULL,
    code TEXT NOT NULL,
    message TEXT NOT NULL,
    transaction_id INTEGER
);

CREATE TABLE IF NOT EXISTS reconciliations (
    id INTEGER PRIMARY KEY,
    transaction_id INTEGER NOT NULL REFERENCES budget_transactions(id),
    estimated_micro INTEGER NOT NULL,
    actual_micro INTEGER NOT NULL,
    difference_micro INTEGER NOT NULL,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS segments (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    idx INTEGER NOT NULL,
    state TEXT NOT NULL,
    current_version INTEGER NOT NULL DEFAULT 0,
    approved_version INTEGER,
    approved_hash TEXT,
    last_error TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (project_id, idx)
);

CREATE TABLE IF NOT EXISTS segment_versions (
    id INTEGER PRIMARY KEY,
    segment_id INTEGER NOT NULL REFERENCES segments(id),
    version_no INTEGER NOT NULL,
    file_path TEXT NOT NULL UNIQUE,
    content_hash TEXT NOT NULL,
    transaction_id INTEGER REFERENCES budget_transactions(id),
    created_at TEXT NOT NULL,
    UNIQUE (segment_id, version_no)
);

CREATE TABLE IF NOT EXISTS qc_reports (
    id INTEGER PRIMARY KEY,
    segment_id INTEGER NOT NULL REFERENCES segments(id),
    version_no INTEGER NOT NULL,
    passed INTEGER NOT NULL,
    report_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Human decisions only. Each needs a single-use confirmation typed by the owner.
CREATE TABLE IF NOT EXISTS human_decisions (
    id INTEGER PRIMARY KEY,
    segment_id INTEGER NOT NULL REFERENCES segments(id),
    version_no INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('approved','changes_requested','reopened')),
    notes TEXT,
    channel TEXT NOT NULL,
    operator TEXT,
    confirmation_nonce TEXT UNIQUE NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS state_log (
    id INTEGER PRIMARY KEY,
    segment_id INTEGER NOT NULL REFERENCES segments(id),
    from_state TEXT,
    to_state TEXT NOT NULL,
    actor TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);
"""

APPEND_ONLY_TABLES = (
    "budget_authorizations",
    "budget_decisions",
    "reconciliations",
    "qc_reports",
    "human_decisions",
    "state_log",
)


def _append_only_triggers() -> str:
    parts = []
    for t in APPEND_ONLY_TABLES:
        parts.append(
            f"CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t} "
            f"BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;"
        )
        parts.append(
            f"CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t} "
            f"BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;"
        )
    return "\n".join(parts)


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    existed = db_path.is_file() and db_path.stat().st_size > 0
    conn = sqlite3.connect(str(db_path), isolation_level=None, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    conn.execute("PRAGMA synchronous = FULL")
    init_schema(conn)
    migrate(conn, backup_dir=(db_path.parent / "backups") if existed else None)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Version-1 tables (Phase 2/3). Later tables are added by numbered migrations."""
    conn.executescript(SCHEMA)
    conn.executescript(_append_only_triggers())
    conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', '1')")


def current_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    return int(row["value"]) if row else 0


def migrate(conn: sqlite3.Connection, backup_dir: Path = None) -> list:
    """Apply pending numbered migrations in order, each in its own transaction. Never drops data.

    An existing database is backed up (state/backups/pre-migration-vN-*.db) before the first migration runs.
    """
    from .migrations import MIGRATIONS

    applied = []
    version = current_version(conn)
    pending = sorted(v for v in MIGRATIONS if v > version)
    if pending and backup_dir is not None:
        from datetime import datetime
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup(conn, backup_dir / f"pre-migration-v{version}-{stamp}.db")
    for v in pending:
        with transaction(conn):
            for statement in MIGRATIONS[v]:
                conn.execute(statement)
            conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (str(v),))
        applied.append(v)
    return applied


@contextmanager
def transaction(conn: sqlite3.Connection):
    """Exclusive write transaction: all-or-nothing, and no two processes can interleave."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def backup(conn: sqlite3.Connection, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    target = sqlite3.connect(str(dest))
    try:
        conn.backup(target)
    finally:
        target.close()
    return dest
