"""Advertising-intelligence store (schema v3): sources, ads, time-coded observations, findings, principles.

Integration with Phase 4: shares the database, the synthetic-data guard, the learning tasks/applications used to
track what influenced production, and performance_records for proprietary campaign analytics.

Core honesty rules (enforced here):
  * every finding cites a source; access level and inspection level are explicit and never upgraded;
  * performance statements need performance-type evidence; metric values need a definition and a reporter;
  * "success" can't be inferred from ad-library presence, longevity, views, likes, polish or awards;
  * principles need supporting findings; confidence is capped by evidence quality;
  * principles may shape visual presentation, never the script, claims, SOP, budget or approvals;
  * instruction-like text from the web is flagged and kept as inert data.
"""

import hashlib
import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

from .. import db
from ..errors import StudioError
from ..learning.classify import tokens, touches_protected
from ..learning.store import is_production_root
from . import guards

SOURCE_TYPES = ("platform_guideline", "ad_library", "academic", "industry_research", "platform_research", "expert",
                "educational", "regulation", "platform_policy", "case_study", "press", "proprietary", "other")
ACCESS = ("full_text", "partial", "search_snippet_only", "login_required", "blocked", "not_accessed")
READABLE = ("full_text", "partial")
EVIDENCE_TYPES = ("observed_creative", "platform_reported_performance", "advertiser_reported_performance",
                  "engagement_proxy", "expert_recommendation", "academic_research", "industry_research",
                  "regulation_or_policy", "creative_hypothesis", "unverified_assumption")
INSPECTION = ("full_frame_inspection", "sampled_frames", "transcript_only", "metadata_only", "secondhand_description")
OBS_METHOD = {"full_frame_inspection": "full_frame", "sampled_frames": "sampled_frame", "transcript_only": "transcript",
              "metadata_only": "metadata", "secondhand_description": "secondhand"}
METHOD_RANK = ["secondhand", "metadata", "transcript", "sampled_frame", "full_frame"]
SECTIONS = ("opening", "storytelling", "cinematography", "editing", "performance", "audio", "effectiveness",
            "feasibility")
PLAYBOOK_AREAS = ("opening_hook_design", "animated_storytelling", "character_development",
                  "natural_emotional_expression", "cinematography", "visual_pacing", "audience_retention",
                  "scene_composition", "product_integration", "dialogue_delivery", "audio_design", "transition_design",
                  "advertisement_endings", "common_creative_mistakes", "ai_generation_feasibility",
                  "compliance_boundaries")
REQUIRED_PRINCIPLE_TEXT = ("title", "technique", "why_it_may_work", "use_cases", "avoid_when", "implementation_guidance",
                           "mega_context_application", "qc_application", "everwell_note", "generation_limitations")
RELIABILITY_RANK = {"high": 2, "medium": 1, "low": 0, "unknown": 0}
MAX_EXCERPT_WORDS = 25


class ResearchError(StudioError):
    pass


def url_key(url: str) -> str:
    """Normalize a URL for deduplication (scheme, www, trailing slash, fragments, tracking params)."""
    p = urlsplit(url.strip())
    host = p.netloc.lower().removeprefix("www.")
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "fbclid", "gclid", "ref"))]
    path = re.sub(r"/+$", "", p.path) or "/"
    return f"{host}{path}" + (f"?{urlencode(sorted(q))}" if q else "")


def _j(v):
    return json.dumps(v, sort_keys=True, default=str)


def _fp(*parts):
    return hashlib.sha256(_j([re.sub(r"[^a-z0-9 ]+", "", str(p).lower()).strip() for p in parts]).encode()).hexdigest()


PREFIX = {"research_sources": "SRC", "ad_records": "AD", "ad_observations": "OBS", "research_findings": "RF",
          "creative_principles": "CP", "research_objectives": "RO"}


class ResearchStore:
    def __init__(self, studio):
        self.studio = studio
        self.conn = studio.conn
        self.production = is_production_root(studio.root)
        from ..learning import LearningStore
        self.learning = LearningStore(studio)

    # ------------------------------------------------------------------ helpers
    def _guard_synthetic(self, synthetic):
        if synthetic and self.production:
            raise ResearchError("SYNTHETIC_IN_PRODUCTION", "synthetic research may not enter the real knowledge base")

    def _insert(self, table, row, actor="claude"):
        n = self.conn.execute(f"SELECT COALESCE(MAX(id),0)+1 FROM {table}").fetchone()[0]
        uid = f"{PREFIX[table]}-{n:05d}"
        row = dict(row, id=n, uid=uid)
        self.conn.execute(f"INSERT INTO {table}({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                          tuple(row.values()))
        self.learning._audit(table, uid, "create", {k: v for k, v in row.items() if k != "id"}, actor)
        return uid

    def get(self, table, uid):
        r = self.conn.execute(f"SELECT * FROM {table} WHERE uid = ?", (uid,)).fetchone()
        if r is None:
            raise ResearchError("NOT_FOUND", f"{uid} not found")
        return dict(r)

    def _snapshot(self, table, uid, note, actor):
        row = self.get(table, uid)
        self.conn.execute("INSERT INTO research_versions(record_uid, version, snapshot_json, note, actor, created_at) "
                          "VALUES (?,?,?,?,?,?)", (uid, row["version"], _j(row), note, actor, self.studio.now_iso()))

    def versions(self, uid):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM research_versions WHERE record_uid = ? ORDER BY version", (uid,))]

    def _bump(self, table, uid, changes, note, actor):
        row = self.get(table, uid)
        changes = dict(changes, version=row["version"] + 1, updated_at=self.studio.now_iso())
        self.conn.execute(f"UPDATE {table} SET {', '.join(f'{k}=?' for k in changes)} WHERE uid=?",
                          (*changes.values(), uid))
        self.learning._audit(table, uid, note, changes, actor)
        self._snapshot(table, uid, note, actor)

    # ------------------------------------------------------------------ sources
    def add_source(self, *, url, title, source_type, accessed_on, access_status, reliability, publisher=None,
                   publication_date=None, reliability_note=None, revalidate_after=None, notes=None, synthetic=False,
                   priority=0, collection=None):
        if source_type not in SOURCE_TYPES or access_status not in ACCESS or reliability not in RELIABILITY_RANK:
            raise ResearchError("BAD_FIELD", "invalid source_type, access_status or reliability")
        if not url or not title:
            raise ResearchError("MISSING_FIELD", "a source needs url and title (attribution)")
        self._guard_synthetic(synthetic)
        key = url_key(url)
        with db.transaction(self.conn):
            dup = self.conn.execute("SELECT uid FROM research_sources WHERE url_key = ?", (key,)).fetchone()
            if dup:
                raise ResearchError("DUPLICATE_SOURCE", f"source already recorded as {dup['uid']}")
            now = self.studio.now_iso()
            uid = self._insert("research_sources", {
                "created_at": now, "updated_at": now, "synthetic": int(synthetic), "url": url, "url_key": key,
                "title": title, "publisher": publisher, "source_type": source_type, "publication_date": publication_date,
                "accessed_on": accessed_on, "access_status": access_status, "reliability": reliability,
                "reliability_note": reliability_note, "status": "active", "revalidate_after": revalidate_after,
                "notes": notes})
            if priority or collection:
                self.conn.execute("UPDATE research_sources SET priority=?, collection=? WHERE uid=?",
                                  (int(priority), collection, uid))
        return self.get("research_sources", uid)

    def find_source(self, url):
        r = self.conn.execute("SELECT * FROM research_sources WHERE url_key = ?", (url_key(url),)).fetchone()
        return dict(r) if r else None

    # ------------------------------------------------------------------ advertisements
    def add_ad(self, *, source_uid, advertiser, inspection_level, inspection_notes, ad_identifier=None, industry=None,
               platform=None, audience=None, ad_format=None, duration_seconds=None, creative_style=None,
               success_basis=None, synthetic=False, collection=None):
        if inspection_level not in INSPECTION:
            raise ResearchError("BAD_FIELD", f"inspection_level must be one of {INSPECTION}")
        if not (inspection_notes or "").strip():
            raise ResearchError("MISSING_FIELD", "state exactly what was inspected and how")
        if success_basis in guards.INVALID_SUCCESS_BASES:
            raise ResearchError("UNSUPPORTED_SUCCESS",
                                f"'{success_basis}' is not evidence of commercial success (ad-library presence, longevity, "
                                "views, likes, polish or awards do not prove sales)")
        if success_basis is not None and success_basis not in guards.VALID_SUCCESS_BASES:
            raise ResearchError("BAD_FIELD", f"success_basis must be one of {guards.VALID_SUCCESS_BASES} or empty")
        self._guard_synthetic(synthetic)
        src = self.get("research_sources", source_uid)
        if inspection_level != "secondhand_description" and src["access_status"] not in READABLE:
            raise ResearchError("INSPECTION_OVERSTATED",
                                f"source access is '{src['access_status']}'; cannot claim {inspection_level}")
        key = url_key(ad_identifier) if ad_identifier and "://" in ad_identifier else \
            _fp(platform, advertiser, ad_identifier or src["url_key"])
        with db.transaction(self.conn):
            dup = self.conn.execute("SELECT uid FROM ad_records WHERE ad_key = ?", (key,)).fetchone()
            if dup:
                raise ResearchError("DUPLICATE_AD", f"advertisement already recorded as {dup['uid']}")
            now = self.studio.now_iso()
            uid = self._insert("ad_records", {
                "created_at": now, "updated_at": now, "synthetic": int(synthetic), "source_uid": source_uid,
                "ad_key": key, "ad_identifier": ad_identifier, "advertiser": advertiser, "industry": industry,
                "platform": platform, "audience": audience or "unknown", "ad_format": ad_format,
                "duration_seconds": duration_seconds, "creative_style": creative_style,
                "inspection_level": inspection_level, "inspection_notes": inspection_notes,
                "success_basis": success_basis})
            if collection:
                self.conn.execute("UPDATE ad_records SET collection=? WHERE uid=?", (collection, uid))
        return self.get("ad_records", uid)

    def add_observation(self, *, ad_uid, framework_section, aspect, observation, inspection_method, start_tc=None,
                        end_tc=None, metric=None):
        if framework_section not in SECTIONS:
            raise ResearchError("BAD_FIELD", f"framework_section must be one of {SECTIONS}")
        ad = self.get("ad_records", ad_uid)
        allowed = OBS_METHOD[ad["inspection_level"]]
        if inspection_method not in METHOD_RANK or METHOD_RANK.index(inspection_method) > METHOD_RANK.index(allowed):
            raise ResearchError("INSPECTION_OVERSTATED",
                                f"ad was inspected at level '{ad['inspection_level']}'; an observation cannot claim "
                                f"'{inspection_method}'")
        if start_tc and inspection_method in ("metadata", "secondhand") and not metric:
            raise ResearchError("INSPECTION_OVERSTATED", "time-coded visual observations need frame or transcript access")
        if metric is not None:
            self._check_metric(metric)
        with db.transaction(self.conn):
            uid = self._insert("ad_observations", {
                "created_at": self.studio.now_iso(), "ad_uid": ad_uid, "framework_section": framework_section,
                "aspect": aspect, "start_tc": start_tc, "end_tc": end_tc, "observation": observation,
                "inspection_method": inspection_method, "metric_json": _j(metric) if metric else None})
        return self.get("ad_observations", uid)

    # ------------------------------------------------------------------ findings
    @staticmethod
    def _check_metric(metric):
        need = ("name", "value", "definition", "reported_by")
        missing = [k for k in need if metric.get(k) in (None, "")]
        if missing:
            raise ResearchError("UNSUPPORTED_METRIC",
                                f"a metric value needs {need}; missing {missing}. Unknown values must stay unknown")

    def add_finding(self, *, source_uid, statement, evidence_type, confidence, topics=(), excerpt=None, metric=None,
                    limitations=None, ad_uid=None, synthetic=False, actor="claude"):
        if evidence_type not in EVIDENCE_TYPES:
            raise ResearchError("BAD_FIELD", f"evidence_type must be one of {EVIDENCE_TYPES}")
        if confidence not in ("low", "medium", "high"):
            raise ResearchError("BAD_FIELD", "confidence must be low, medium or high")
        if not (statement or "").strip():
            raise ResearchError("MISSING_FIELD", "finding statement required")
        self._guard_synthetic(synthetic)
        src = self.get("research_sources", source_uid)
        if src["access_status"] not in READABLE + ("search_snippet_only",):
            raise ResearchError("SOURCE_NOT_ACCESSED",
                                f"source access is '{src['access_status']}': nothing can be reported from it")
        if src["access_status"] == "search_snippet_only" and confidence != "low":
            raise ResearchError("CONFIDENCE_OVERSTATED", "findings from a search snippet only are low confidence")
        if excerpt and len(excerpt.split()) > MAX_EXCERPT_WORDS:
            raise ResearchError("EXCERPT_TOO_LONG", f"excerpts are limited to {MAX_EXCERPT_WORDS} words; paraphrase")
        perf = guards.performance_assertion(statement)
        if perf and evidence_type not in guards.PERFORMANCE_EVIDENCE + ("regulation_or_policy",):
            raise ResearchError("UNSUPPORTED_PERFORMANCE_CLAIM",
                                f"'{perf}' asserts commercial performance but the evidence type is '{evidence_type}'")
        if metric is not None:
            self._check_metric(metric)
            if evidence_type not in guards.PERFORMANCE_EVIDENCE:
                raise ResearchError("UNSUPPORTED_METRIC", "metric values belong only to performance-type evidence")
        if evidence_type in ("creative_hypothesis", "unverified_assumption") and confidence == "high":
            raise ResearchError("CONFIDENCE_OVERSTATED", "hypotheses and assumptions cannot be high confidence")
        if evidence_type == "observed_creative" and not ad_uid:
            raise ResearchError("MISSING_FIELD", "an observed creative characteristic must reference the inspected ad")
        if ad_uid and evidence_type == "observed_creative":
            ad = self.get("ad_records", ad_uid)
            if ad["inspection_level"] in ("metadata_only", "secondhand_description"):
                raise ResearchError("INSPECTION_OVERSTATED",
                                    "cannot record 'observed' creative characteristics from metadata or secondhand text")
        fp = _fp(source_uid, statement)
        flagged = guards.suspicious_instructions(f"{statement} {excerpt or ''}")
        with db.transaction(self.conn):
            dup = self.conn.execute("SELECT uid FROM research_findings WHERE fingerprint = ?", (fp,)).fetchone()
            if dup:
                raise ResearchError("DUPLICATE_FINDING", f"already recorded as {dup['uid']}")
            now = self.studio.now_iso()
            uid = self._insert("research_findings", {
                "version": 1, "created_at": now, "updated_at": now, "synthetic": int(synthetic),
                "source_uid": source_uid, "ad_uid": ad_uid, "statement": statement, "evidence_type": evidence_type,
                "excerpt": excerpt, "metric_json": _j(metric) if metric else None, "topics": _j(sorted(set(topics))),
                "confidence": confidence, "limitations": limitations, "suspicious_instructions": int(flagged),
                "fingerprint": fp, "status": "active", "superseded_by": None}, actor)
            self._snapshot("research_findings", uid, "created", actor)
        return self.get("research_findings", uid)

    def update_finding(self, uid, changes, note, actor="claude"):
        allowed = {"statement", "confidence", "limitations", "topics", "excerpt"}
        if set(changes) - allowed:
            raise ResearchError("NOT_UPDATABLE", f"only {sorted(allowed)} can be edited")
        enc = dict(changes)
        if "topics" in enc:
            enc["topics"] = _j(sorted(set(enc["topics"])))
        with db.transaction(self.conn):
            f = self.get("research_findings", uid)
            if "statement" in changes:
                perf = guards.performance_assertion(changes["statement"])
                if perf and f["evidence_type"] not in guards.PERFORMANCE_EVIDENCE + ("regulation_or_policy",):
                    raise ResearchError("UNSUPPORTED_PERFORMANCE_CLAIM", f"'{perf}' needs performance evidence")
                enc["fingerprint"] = _fp(f["source_uid"], changes["statement"])
            self._bump("research_findings", uid, enc, note, actor)
        return self.get("research_findings", uid)

    def supersede_finding(self, old_uid, new_uid, reason, actor="claude"):
        with db.transaction(self.conn):
            self.get("research_findings", new_uid)
            self.conn.execute("INSERT OR IGNORE INTO research_links(from_uid, to_uid, relation, note, created_at) "
                              "VALUES (?,?,?,?,?)", (new_uid, old_uid, "supersedes", reason, self.studio.now_iso()))
            self._bump("research_findings", old_uid, {"status": "superseded", "superseded_by": new_uid},
                       f"superseded: {reason}", actor)

    def mark_contradiction(self, a, b, note, actor="claude"):
        """Two findings disagree: both become 'contested'; principles relying on them are flagged at retrieval."""
        with db.transaction(self.conn):
            for uid in (a, b):
                self.get("research_findings", uid)
            self.conn.execute("INSERT OR IGNORE INTO research_links(from_uid, to_uid, relation, note, created_at) "
                              "VALUES (?,?,?,?,?)", (a, b, "contradicts", note, self.studio.now_iso()))
            for uid in (a, b):
                if self.get("research_findings", uid)["status"] == "active":
                    self._bump("research_findings", uid, {"status": "contested"}, f"contradicted ({note})", actor)

    def mark_outdated(self, uid, reason, actor="claude"):
        table = {"SRC": "research_sources", "RF": "research_findings", "CP": "creative_principles"}[uid.split("-")[0]]
        with db.transaction(self.conn):
            if table == "research_sources":
                self.conn.execute("UPDATE research_sources SET status='needs_revalidation', notes=?, updated_at=? "
                                  "WHERE uid=?", (reason, self.studio.now_iso(), uid))
                self.learning._audit(table, uid, "needs_revalidation", {"reason": reason}, actor)
                for f in self.conn.execute("SELECT uid FROM research_findings WHERE source_uid=? AND status='active'",
                                           (uid,)).fetchall():
                    self._bump("research_findings", f["uid"], {"status": "needs_revalidation"},
                               f"source needs revalidation: {reason}", actor)
            else:
                self._bump(table, uid, {"status": "needs_revalidation"}, f"needs revalidation: {reason}", actor)

    # ------------------------------------------------------------------ principles
    def _evidence_quality(self, finding_uids):
        rows = [self.get("research_findings", f) for f in finding_uids]
        srcs = {r["source_uid"]: self.get("research_sources", r["source_uid"]) for r in rows}
        strong = [r for r in rows if r["evidence_type"] not in ("creative_hypothesis", "unverified_assumption")
                  and RELIABILITY_RANK[srcs[r["source_uid"]]["reliability"]] >= 1]
        return rows, srcs, strong

    def add_principle(self, *, playbook_area, title, technique, why_it_may_work, use_cases, avoid_when,
                      implementation_guidance, mega_context_application, qc_application, stages, tags=(),
                      emotional_effects=(), formats=(), scene_types=(), confidence, everwell_applicability,
                      everwell_note, generation_limitations, supporting_findings=(), contradicting_findings=(),
                      basis="research", basis_ref=None, synthetic=False, actor="claude"):
        """Create an actionable principle. Returns {'principle', 'warnings'}."""
        from ..learning.retrieval import STAGES
        if playbook_area not in PLAYBOOK_AREAS:
            raise ResearchError("BAD_FIELD", f"playbook_area must be one of {PLAYBOOK_AREAS}")
        fields = dict(title=title, technique=technique, why_it_may_work=why_it_may_work, use_cases=use_cases,
                      avoid_when=avoid_when, implementation_guidance=implementation_guidance,
                      mega_context_application=mega_context_application, qc_application=qc_application,
                      everwell_note=everwell_note, generation_limitations=generation_limitations)
        empty = [k for k in REQUIRED_PRINCIPLE_TEXT if not str(fields[k] or "").strip()]
        if empty:
            raise ResearchError("MISSING_FIELD", f"actionable principles need: {empty}")
        if not stages or any(s not in STAGES for s in stages):
            raise ResearchError("BAD_FIELD", "stages must be non-empty production stages")
        if confidence not in ("low", "medium", "high") or everwell_applicability not in ("high", "medium", "low",
                                                                                          "unknown"):
            raise ResearchError("BAD_FIELD", "invalid confidence or everwell_applicability")
        self._guard_synthetic(synthetic)
        text = " ".join(str(v) for v in fields.values())
        bad = guards.script_change(text)
        if bad:
            raise ResearchError("SCRIPT_CHANGE_NOT_ALLOWED",
                                f"research may change visual presentation only, never scripted dialogue ('{bad}')")
        claim = guards.claim_authorization(text)
        if claim:
            raise ResearchError("CLAIM_NOT_AUTHORIZED", f"research cannot authorize product or health claims ('{claim}')")
        if touches_protected(text):
            raise ResearchError("PROTECTED_CHANGE", "principles cannot alter the SOP, rules, budget, approvals or claims")
        warnings = []
        if basis == "research":
            if not supporting_findings:
                raise ResearchError("MISSING_EVIDENCE", "a research principle needs at least one supporting finding")
            rows, srcs, strong = self._evidence_quality(supporting_findings)
            if any(r["suspicious_instructions"] for r in rows) and len(strong) == len(
                    [r for r in rows if not r["suspicious_instructions"]]) == 0:
                raise ResearchError("INJECTION_SUSPECTED", "evidence consists only of instruction-like web text")
            if any(r["status"] in ("superseded", "retired") for r in rows):
                raise ResearchError("STALE_EVIDENCE", "a supporting finding is superseded or retired")
            if confidence == "high" and (len(strong) < 2 or len({r["source_uid"] for r in strong}) < 2):
                raise ResearchError("CONFIDENCE_OVERSTATED",
                                    "high confidence needs non-hypothesis findings from at least two reliable sources")
            if confidence == "medium" and not strong:
                raise ResearchError("CONFIDENCE_OVERSTATED", "only hypotheses/low-reliability sources: confidence low")
        elif basis == "owner_preference":
            if not basis_ref:
                raise ResearchError("MISSING_EVIDENCE", "an owner preference must link the owner's feedback (FB-…)")
            fb = self.learning.get("feedback", basis_ref)
            if fb["source"] != "owner":
                raise ResearchError("BAD_BASIS", "owner preferences must come from owner feedback")
        elif basis == "production_experience":
            if not basis_ref:
                raise ResearchError("MISSING_EVIDENCE", "production experience must link a validated lesson (LES-…)")
            lesson = self.learning.get("lessons", basis_ref)
            if lesson["status"] not in ("validated", "approved"):
                raise ResearchError("NOT_VALIDATED", "only validated/approved lessons can become playbook principles")
        else:
            raise ResearchError("BAD_FIELD", "basis must be research, owner_preference or production_experience")
        fp = _fp(playbook_area, technique)
        with db.transaction(self.conn):
            dup = self.conn.execute("SELECT uid FROM creative_principles WHERE fingerprint=? AND status NOT IN "
                                    "('superseded','retired')", (fp,)).fetchone()
            if dup:
                raise ResearchError("DUPLICATE_PRINCIPLE", f"already recorded as {dup['uid']}; add evidence instead")
            mine = tokens(f"{title} {technique}")
            for r in self.conn.execute("SELECT uid, title, technique FROM creative_principles WHERE playbook_area=? AND "
                                       "status NOT IN ('superseded','retired')", (playbook_area,)):
                other = tokens(f"{r['title']} {r['technique']}")
                if mine and other and len(mine & other) / len(mine | other) >= 0.6:
                    warnings.append(f"possible duplicate of {r['uid']}")
            now = self.studio.now_iso()
            uid = self._insert("creative_principles", {
                "version": 1, "created_at": now, "updated_at": now, "synthetic": int(synthetic),
                "playbook_area": playbook_area, **fields, "stages": _j(sorted(set(stages))),
                "tags": _j(sorted(set(tags))), "emotional_effects": _j(sorted(set(emotional_effects))),
                "formats": _j(sorted(set(formats))), "scene_types": _j(sorted(set(scene_types))),
                "confidence": confidence, "everwell_applicability": everwell_applicability, "basis": basis,
                "basis_ref": basis_ref, "fingerprint": fp,
                "status": "contested" if contradicting_findings else "active", "superseded_by": None}, actor)
            for f in supporting_findings:
                self.conn.execute("INSERT INTO principle_evidence(principle_uid, finding_uid, stance, created_at) "
                                  "VALUES (?,?,?,?)", (uid, f, "supports", now))
            for f in contradicting_findings:
                self.get("research_findings", f)
                self.conn.execute("INSERT INTO principle_evidence(principle_uid, finding_uid, stance, created_at) "
                                  "VALUES (?,?,?,?)", (uid, f, "contradicts", now))
            self._snapshot("creative_principles", uid, "created", actor)
        return {"principle": self.get("creative_principles", uid), "warnings": warnings}

    def add_principle_evidence(self, principle_uid, finding_uid, stance="supports", note=None, actor="claude"):
        with db.transaction(self.conn):
            p = self.get("creative_principles", principle_uid)
            self.get("research_findings", finding_uid)
            self.conn.execute("INSERT INTO principle_evidence(principle_uid, finding_uid, stance, note, created_at) "
                              "VALUES (?,?,?,?,?)", (principle_uid, finding_uid, stance, note, self.studio.now_iso()))
            if stance == "contradicts" and p["status"] == "active":
                self._bump("creative_principles", principle_uid, {"status": "contested"}, "contradicting evidence", actor)

    def update_principle(self, uid, changes, note, actor="claude"):
        allowed = set(REQUIRED_PRINCIPLE_TEXT) | {"confidence", "everwell_applicability", "tags", "stages",
                                                  "emotional_effects", "formats", "scene_types", "status"}
        if set(changes) - allowed:
            raise ResearchError("NOT_UPDATABLE", f"cannot change {sorted(set(changes) - allowed)}")
        if changes.get("status") in ("superseded",):
            raise ResearchError("USE_DEDICATED_PATH", "use supersede_principle()")
        text = " ".join(str(v) for k, v in changes.items() if k in REQUIRED_PRINCIPLE_TEXT)
        if guards.script_change(text):
            raise ResearchError("SCRIPT_CHANGE_NOT_ALLOWED", "principles cannot change scripted dialogue")
        if guards.claim_authorization(text):
            raise ResearchError("CLAIM_NOT_AUTHORIZED", "principles cannot authorize claims")
        enc = {k: (_j(sorted(set(v))) if isinstance(v, (list, tuple, set)) else v) for k, v in changes.items()}
        with db.transaction(self.conn):
            p = self.get("creative_principles", uid)
            if enc.get("confidence") == "high" and p["basis"] == "research":
                ids = [r["finding_uid"] for r in self.principle_evidence(uid) if r["stance"] == "supports"]
                _, _, strong = self._evidence_quality(ids)
                if len(strong) < 2 or len({r["source_uid"] for r in strong}) < 2:
                    raise ResearchError("CONFIDENCE_OVERSTATED", "high confidence needs two reliable sources")
            self._bump("creative_principles", uid, enc, note, actor)
        return self.get("creative_principles", uid)

    def supersede_principle(self, old_uid, new_uid, reason, actor="claude"):
        with db.transaction(self.conn):
            self.get("creative_principles", new_uid)
            self.conn.execute("INSERT OR IGNORE INTO research_links(from_uid, to_uid, relation, note, created_at) "
                              "VALUES (?,?,?,?,?)", (new_uid, old_uid, "supersedes", reason, self.studio.now_iso()))
            self._bump("creative_principles", old_uid, {"status": "superseded", "superseded_by": new_uid},
                       f"superseded: {reason}", actor)

    def principle_evidence(self, uid):
        return [dict(r) for r in self.conn.execute(
            "SELECT pe.*, f.statement, f.evidence_type, f.confidence AS finding_confidence, f.status AS finding_status, "
            "s.uid AS source_uid, s.title AS source_title, s.url, s.reliability FROM principle_evidence pe "
            "JOIN research_findings f ON f.uid = pe.finding_uid JOIN research_sources s ON s.uid = f.source_uid "
            "WHERE pe.principle_uid = ? ORDER BY pe.id", (uid,))]

    # ------------------------------------------------------------------ objectives, analytics, listing
    def open_objective(self, objective, questions=(), synthetic=False):
        self._guard_synthetic(synthetic)
        with db.transaction(self.conn):
            now = self.studio.now_iso()
            uid = self._insert("research_objectives", {"created_at": now, "updated_at": now,
                                                       "synthetic": int(synthetic), "objective": objective,
                                                       "questions": _j(list(questions)), "status": "open"})
        return uid

    def complete_objective(self, uid, summary, gaps=()):
        with db.transaction(self.conn):
            self.get("research_objectives", uid)
            self.conn.execute("UPDATE research_objectives SET status='completed', summary=?, gaps=?, updated_at=? "
                              "WHERE uid=?", (summary, _j(list(gaps)), self.studio.now_iso(), uid))
            self.learning._audit("research_objectives", uid, "completed", {"summary": summary, "gaps": gaps}, "claude")

    def import_campaign_metrics(self, rows, *, source_ref, authorized_by, synthetic=False):
        """Owner-supplied analytics -> Phase 4 performance_records. Every row needs a metric definition."""
        if not str(source_ref or "").strip() or not str(authorized_by or "").strip():
            raise ResearchError("UNSOURCED_METRIC", "campaign data needs its source and the owner's authorization")
        created = []
        for r in rows:
            if not r.get("metric") or not r.get("definition") or r.get("platform") in (None, "") or \
                    (r.get("value") is None and not r.get("series")):
                raise ResearchError("UNSUPPORTED_METRIC", "each row needs platform, metric, definition and a value/series")
            rec = self.learning.record_performance(
                platform=r["platform"], metric=r["metric"], value=r.get("value") if r.get("value") is not None else 0,
                unit=r.get("unit", "unknown"), period_start=r.get("period_start", "unknown"),
                period_end=r.get("period_end", "unknown"), source_ref=source_ref, authorized_by=authorized_by,
                project=r.get("project"), notes=r.get("notes"), synthetic=synthetic,
                metric_definition=r["definition"], series=r.get("series"), ad_ref=r.get("ad_ref"))
            created.append(rec["uid"])
        return created

    def list(self, table, where="1=1", params=()):
        syn = "" if not self.production else " AND synthetic = 0"
        return [dict(r) for r in self.conn.execute(f"SELECT * FROM {table} WHERE {where}{syn} ORDER BY id", params)]
