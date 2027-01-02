"""Fingerprinted, resumable inspection runs (item 27).

A run is identified by (media SHA-256, analyzer, analyzer version, SHA-256 of its settings). Unchanged media is never
re-analysed: the stored result is reused, so analysis survives restarts and context loss. Runs are append-only.
"""

import hashlib
import json

from .. import db
from ..learning.store import is_production_root
from . import ANALYZER_VERSION
from .media import InspectionError


def params_sha(params):
    return hashlib.sha256(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()


class InspectionCache:
    def __init__(self, studio):
        self.studio, self.conn = studio, studio.conn
        self.production = is_production_root(studio.root)

    def _uid(self):
        n = self.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM inspection_runs").fetchone()["n"]
        return n, f"IR-{n:06d}"

    def lookup(self, media_sha, analyzer, params, version=ANALYZER_VERSION):
        row = self.conn.execute(
            "SELECT * FROM inspection_runs WHERE media_sha256=? AND analyzer=? AND analyzer_version=? AND params_sha256=? "
            "AND status='completed' ORDER BY id DESC LIMIT 1",
            (media_sha, analyzer, version, params_sha(params))).fetchone()
        return dict(row) if row else None

    def store(self, *, media_ref, media_sha, analyzer, params, status, result, coverage=None, evidence_dir=None,
              project=None, segment_index=None, version_no=None, synthetic=False):
        if synthetic and self.production:
            raise InspectionError("SYNTHETIC_IN_PRODUCTION", "synthetic inspection records may not enter the real studio")
        with db.transaction(self.conn):
            n, uid = self._uid()
            self.conn.execute(
                "INSERT INTO inspection_runs(id, uid, created_at, synthetic, project, segment_index, version_no, "
                "media_ref, media_sha256, analyzer, analyzer_version, params_sha256, params_json, status, result_json, "
                "coverage_json, evidence_dir) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (n, uid, self.studio.now_iso(), int(synthetic), project, segment_index, version_no, str(media_ref),
                 media_sha, analyzer, ANALYZER_VERSION, params_sha(params), json.dumps(params, default=str), status,
                 json.dumps(result, default=str), json.dumps(coverage or {}, default=str), evidence_dir))
        return uid

    def get_or_run(self, analyzer, *, media_ref, media_sha, params, fn, force=False, **ctx):
        """Return (result, run_uid, cached). `fn()` returns (status, result, coverage)."""
        if not force:
            hit = self.lookup(media_sha, analyzer, params)
            if hit:
                return json.loads(hit["result_json"]), hit["uid"], True
        status, result, coverage = fn()
        uid = self.store(media_ref=media_ref, media_sha=media_sha, analyzer=analyzer, params=params, status=status,
                         result=result, coverage=coverage, **ctx)
        return result, uid, False

    def get(self, uid):
        row = self.conn.execute("SELECT * FROM inspection_runs WHERE uid=?", (uid,)).fetchone()
        if not row:
            raise InspectionError("NOT_FOUND", f"inspection run {uid} not found")
        d = dict(row)
        d["result"] = json.loads(d.pop("result_json"))
        d["coverage"] = json.loads(d.pop("coverage_json"))
        return d

    def latest(self, project, segment_index, version_no, analyzer):
        row = self.conn.execute(
            "SELECT uid FROM inspection_runs WHERE project=? AND segment_index=? AND version_no=? AND analyzer=? "
            "ORDER BY id DESC LIMIT 1", (project, segment_index, version_no, analyzer)).fetchone()
        return self.get(row["uid"]) if row else None

    def list(self, project=None, segment_index=None):
        q, p = "SELECT uid, created_at, project, segment_index, version_no, analyzer, status, media_sha256 FROM " \
               "inspection_runs WHERE 1=1", []
        if project:
            q += " AND project=?"
            p.append(project)
        if segment_index is not None:
            q += " AND segment_index=?"
            p.append(segment_index)
        return [dict(r) for r in self.conn.execute(q + " ORDER BY id", p)]


__all__ = ["InspectionCache", "params_sha"]
