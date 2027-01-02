"""Shared test helpers. Every test runs in its own temporary studio folder (never the real state/)."""

import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from studio import Studio  # noqa: E402
from studio.human import confirm_in_terminal  # noqa: E402
from studio.pipeline import generate_segment  # noqa: E402
from studio.providers import SimulatedProvider  # noqa: E402

SAFE_BUDGET = json.loads((ROOT / "config" / "budget.json").read_text(encoding="utf-8"))

TEST_LIMITS = {
    "paid_generation_enabled": True,
    "max_credits_per_request": 10,
    "max_credits_per_segment_including_retries": 30,
    "max_credits_per_project": 100,
    "max_credits_per_day": 100,
    "max_generation_attempts_per_segment": 5,
    "max_automatic_retries_per_segment": 2,
    "require_owner_confirmation_above_credits": 100,
}


class FakeTTY:
    """Pretends to be an interactive terminal. Used ONLY in tests to simulate the owner typing."""

    def isatty(self):
        return True


def simulate_owner(subject: str):
    """Simulate the owner reading the code on screen and typing it back."""
    shown = []

    def out(line=""):
        shown.append(str(line))

    def typed(_prompt):
        line = [l for l in shown if "type this code exactly:" in l][-1]
        return line.split("exactly:")[1].split()[0]

    return confirm_in_terminal(subject, "test", stdin=FakeTTY(), input_fn=typed, output_fn=out)


def install_synthetic_sop(root: Path, content: bytes = b"SYNTHETIC TEST SOP - not the real Everwell SOP\n"):
    """Write a fake SOP + registry into a temporary studio root (tests never touch the real SOP)."""
    import hashlib
    (root / "sop").mkdir(exist_ok=True)
    (root / "sop" / "test-sop.pdf").write_bytes(content)
    reg = {"schema_version": 1, "active": {"sop_id": "test-sop", "title": "Synthetic test SOP", "version": "0.0-test",
                                           "path": "sop/test-sop.pdf", "sha256": hashlib.sha256(content).hexdigest(),
                                           "adopted": True}}
    (root / "config" / "sop.json").write_text(json.dumps(reg), encoding="utf-8")
    return reg["active"]


QC_EVIDENCE = [{"type": "frame", "ref": "simulated-frame-0001"}]


def qc_report(content_hash, overrides=None, drop=(), overall=None):
    """A complete QC report where every category PASSes with evidence, unless overridden."""
    from studio.qc import POST_GENERATION_CATEGORIES
    overrides = overrides or {}
    checks = []
    for cat in POST_GENERATION_CATEGORIES:
        if cat in drop:
            continue
        c = {"check_id": f"QC-{cat}", "category": cat, "status": "PASS", "method": "deterministic",
             "evidence": list(QC_EVIDENCE), "notes": "simulated check"}
        if cat == "repair_boundaries":
            c.update(status="NOT_APPLICABLE", evidence=[], notes="no repair in this version")
        c.update(overrides.get(cat, {}))
        checks.append(c)
    rep = {"schema_version": 1, "content_sha256": content_hash, "reviewer": {"type": "test", "id": "simulated"},
           "checks": checks}
    if overall is not None:
        rep["overall"] = overall
    return rep


SYNTHETIC_SOP_BYTES = b"SYNTHETIC TEST SOP - not the real Everwell SOP\n"


def make_png(w, h, rgb=(128, 128, 128)):
    """A valid solid-colour PNG (stdlib only) for synthetic reference images."""
    import struct
    import zlib
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(t, data):
        return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
DEMO_PROJECT = ROOT / "examples" / "demo-studio" / "projects" / "synthetic-hearthstone-sunday"
_TEMPLATES = {}


def _fixture_template(name):
    """Build (once per process) a production-ready SYNTHETIC project folder from the Hearthstone demo: project id
    renamed, bound to the synthetic test SOP, an approved-able style reference registered, claims register clean,
    renders and Phase 6 briefs regenerated. Owner approvals are added per test (they live in the test database)."""
    import hashlib
    if name in _TEMPLATES:
        return _TEMPLATES[name]
    from studio.planning.compiler import compile_all
    from studio.planning.render import render_all
    base = Path(tempfile.mkdtemp(prefix="studio-fixture-"))
    pdir = base / name
    shutil.copytree(DEMO_PROJECT, pdir, ignore=shutil.ignore_patterns("reviews", "briefs", "continuity", "derived"))
    for p in pdir.rglob("*"):
        if p.is_file():
            os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
    def rw(rel, fn):
        f = pdir / rel
        d = json.loads(f.read_text(encoding="utf-8"))
        fn(d)
        f.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    sop_sha = hashlib.sha256(SYNTHETIC_SOP_BYTES).hexdigest()
    rw("project.json", lambda d: d.update(project_id=name, sop_id="test-sop", sop_version="0.0-test", sop_sha256=sop_sha))
    # real, dimension-valid PNG placeholders (provider upload validation reads the headers)
    for rel in ("inputs/SYNTHETIC-character-sheet-placeholder.png", "inputs/SYNTHETIC-hearthstone-tin-placeholder.png"):
        f = pdir / rel
        if f.exists():
            os.chmod(f, stat.S_IREAD | stat.S_IWRITE)
            f.write_bytes(make_png(600, 800, (200, 120, 60)))
    def fix_hashes(d):
        for a in d["assets"]:
            f = pdir / a["path"]
            if f.is_file():
                a["sha256"] = hashlib.sha256(f.read_bytes()).hexdigest()
    rw("assets/manifest.json", fix_hashes)
    style = pdir / "inputs" / "SYNTHETIC-style-reference.mp4"
    style.write_bytes(b"SYNTHETIC STYLE REFERENCE (test fixture, not a real video)")
    def man(d):
        d["project_id"] = name
        d["assets"].append({"asset_id": "AST_STYLE_V1", "type": "style_reference_video",
                            "path": "inputs/SYNTHETIC-style-reference.mp4",
                            "sha256": hashlib.sha256(style.read_bytes()).hexdigest(), "version": 1, "source": "owner",
                            "permission_to_use": "granted", "approval_status": "approved",
                            "purpose": "SYNTHETIC style reference (animation style only)", "derived_from": None,
                            "role": "style_only"})
    rw("assets/manifest.json", man)
    rw("claims/register.json", lambda d: d.update(project_id=name, claims=[]))
    # one voice sample per speaking character (owner OD-023: a returning speaker without one blocks the brief)
    import wave
    plan0 = json.loads((pdir / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
    talkers = sorted({l.get("speaker") for s in plan0.get("shots", []) for l in (s.get("audio") or {}).get("lines") or []
                      if l.get("speaker")})
    voice_ids = {}
    for n, cid in enumerate(talkers):
        rel = f"inputs/SYNTHETIC-voice-{cid}.wav"
        with wave.open(str(pdir / rel), "wb") as w:          # distinct bytes per character (uploads dedupe by hash)
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes(bytes([n + 1, 0]) * 24000 * 3)
        voice_ids[cid] = f"AST_VOICE_SYN_{cid}"
        def addv(d, cid=cid, rel=rel):
            d["assets"].append({"asset_id": voice_ids[cid], "type": "voice_sample", "path": rel,
                                "sha256": hashlib.sha256((pdir / rel).read_bytes()).hexdigest(), "version": 1,
                                "source": "owner", "permission_to_use": "granted", "approval_status": "approved",
                                "purpose": f"SYNTHETIC voice sample for {cid} (test fixture)", "derived_from": None,
                                "role": None, "duration_seconds": 3.0})
        rw("assets/manifest.json", addv)
    # an environment frame for the kitchen, which returns in later segments (a returning location without an approved
    # frame of the place blocks the brief: owner OD-044, environment drift between segments)
    env_rel = "inputs/SYNTHETIC-env-kitchen.png"
    (pdir / env_rel).write_bytes(make_png(600, 800, (90, 140, 200)))
    rw("assets/manifest.json", lambda d: d["assets"].append({
        "asset_id": "AST_ENV_SYN_KITCHEN", "type": "environment_reference", "path": env_rel,
        "sha256": hashlib.sha256((pdir / env_rel).read_bytes()).hexdigest(), "version": 1, "source": "owner",
        "permission_to_use": "granted", "approval_status": "approved",
        "purpose": "SYNTHETIC kitchen frame (test fixture)", "derived_from": None, "role": None}))

    def pl(d):
        d["project_id"], d["plan_version"] = name, 1
        for e in d.get("environments", []):
            if e["location_id"] == "LOC_KITCHEN":
                e["reference_asset_ids"] = ["AST_ENV_SYN_KITCHEN"]
        for s in d["shots"]:   # every kitchen shot (some tests regroup shots into other segments)
            if s["location_id"] == "LOC_KITCHEN":
                s.setdefault("generation", {})["env_refs_only"] = ["AST_ENV_SYN_KITCHEN"]
        d["style_bible"]["reference_asset_id"] = "AST_STYLE_V1"
        have = {v.get("character_id") for v in d.setdefault("voices", [])}
        for v in d["voices"]:
            if v.get("character_id") in voice_ids and not v.get("sample_asset_ids"):
                v["sample_asset_ids"] = [voice_ids[v["character_id"]]]
        for cid in voice_ids:
            if cid not in have:
                d["voices"].append({"voice_id": f"V_{cid}", "character_id": cid, "description": "synthetic",
                                    "sample_asset_ids": [voice_ids[cid]]})
    rw("plan/shot-plan.json", pl)
    if (pdir / "script" / "ledger.json").is_file():
        rw("script/ledger.json", lambda d: d.update(project_id=name) if "project_id" in d else None)
    (pdir / "plan" / "briefs").mkdir(exist_ok=True)
    render_all(pdir, "test fixture")
    compile_all(pdir)
    _TEMPLATES[name] = pdir
    return pdir


def install_ready_project(test, name, segments=3, plan_approval=True):
    """Copy the fixture into the test studio and record, AS THE SIMULATED OWNER (tests only), the plan version,
    passing reviews A-G, asset approvals and the creative plan approval. Returns the project name."""
    from studio.continuity.approvals import asset_subject, decide_asset
    from studio.planning.state import (approve_plan, current_approval_subject, record_plan_version, record_review)
    if segments > 3:
        raise ValueError("the synthetic production fixture has 3 segments")
    src = _fixture_template(name)
    dst = test.root / "projects" / name
    shutil.copytree(src, dst)
    s = test.studio
    record_plan_version(s, name, note="fixture", authored_by="test", synthetic=True)
    for p in "ABCDEFG":
        record_review(s, name, review_pass=p, reviewer_type="deterministic" if p == "A" else "ai_independent",
                      reviewer_id="test-fixture", result="pass", findings=[])
    man = json.loads((dst / "assets" / "manifest.json").read_text(encoding="utf-8"))
    for a in man["assets"]:
        if a["type"] != "script":
            decide_asset(s, name, a["asset_id"], simulate_owner(asset_subject(name, a["asset_id"], a["sha256"], "approved")))
    if plan_approval:
        approve_plan(s, name, simulate_owner(current_approval_subject(s, name)))
    else:                       # OD-012: internal production-readiness decision instead of an owner plan approval
        from studio.planning.state import record_production_readiness
        record_production_readiness(s, name, decided_by="test")
    record_passing_continuity_review(test, name)
    return name


def record_passing_continuity_review(test, name):
    """SYNTHETIC: an independent continuity review of the current plan with no MAJOR findings (tests only)."""
    from studio.continuity.reviews import record_continuity_review
    from studio.planning.state import plan_fingerprint
    plan = json.loads((test.root / "projects" / name / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
    return record_continuity_review(test.studio, name, subject="plan", subject_sha256=plan_fingerprint(plan),
                                    reviewer_type="ai_independent", reviewer_id="test-fixture", result="pass",
                                    findings={"findings": []}, synthetic=True)


def observe_and_accept(test, project, index, ending_values=None, accept=True):
    """SYNTHETIC: record an observation of the approved version of `index` (values default to the planned ending),
    then accept it as the simulated owner. Returns the observation uid."""
    from studio.continuity.observations import (SyntheticObservationSource, accept_observation, acceptance_subject,
                                                as_planned_values, assess, draft, get_observation,
                                                record_observation, sha)
    pdir = test.root / "projects" / project
    plan = json.loads((pdir / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
    ledger = json.loads((pdir / "script" / "ledger.json").read_text(encoding="utf-8"))
    seg = test.studio.segments.get(project, index)
    vals = as_planned_values(plan, ledger, index)
    vals.update(ending_values or {})
    rec = draft(plan, ledger, index, seg.approved_version or seg.current_version,
                seg.approved_hash or test.current_hash(project, index), project_id=project, synthetic=True)
    rec = SyntheticObservationSource(vals).inspect(None, rec)
    uid = record_observation(test.studio, project, rec, recorded_by="test")
    if accept:
        row, stored = get_observation(test.studio, uid)
        adj = assess(plan, ledger, stored)["adjustments"]
        conf = simulate_owner(acceptance_subject(project, index, row["version_no"], row["record_sha256"], sha(adj)))
        accept_observation(test.studio, project, uid, conf, plan=plan, ledger=ledger)
    return uid


def _force_remove(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)
    func(path)


class StudioTestCase(unittest.TestCase):
    paid_switch = "true"

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="studio-test-")
        self.root = Path(self._tmp)
        (self.root / "config").mkdir()
        self.write_budget(SAFE_BUDGET)
        install_synthetic_sop(self.root)
        self.clock_time = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)
        self.studio = self.open_studio()

    def tearDown(self):
        self.studio.close()
        shutil.rmtree(self._tmp, onerror=_force_remove)

    # ---- environment
    def open_studio(self):
        return Studio(self.root, environ={"ALLOW_PAID_REQUESTS": self.paid_switch}, clock=lambda: self.clock_time)

    def restart(self):
        self.studio.close()
        self.studio = self.open_studio()

    def advance_days(self, n=1):
        self.clock_time += timedelta(days=n)

    def write_budget(self, cfg):
        (self.root / "config" / "budget.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    def enable_budget(self, **overrides):
        """Write a permissive test budget and authorize it as the (simulated) owner."""
        cfg = {**SAFE_BUDGET, **TEST_LIMITS, **overrides}
        self.write_budget(cfg)
        conf = simulate_owner(self.studio.budget.authorization_subject(cfg))
        self.studio.budget.authorize_current_config(conf)
        return cfg

    # ---- production shortcuts
    def new_project(self, name="demo", segments=3, ready=True, plan_approval=True):
        """A project whose records pass the Phase 7 pre-generation gate (synthetic fixture), unless ready=False."""
        if ready:
            install_ready_project(self, name, segments, plan_approval=plan_approval)
        self.studio.segments.create_project(name)
        self.studio.segments.add_segments(name, segments)
        for i in range(1, segments + 1):
            self.studio.segments.mark_planned(name, i)
        return name

    def prepare_brief(self, project, index, provider=None):
        from studio.continuity.brief import compile_brief
        provider = provider or SimulatedProvider(cost=1)
        return compile_brief(self.studio, project, index, profile=provider.capability_profile())

    def generate(self, project, index, provider=None, auto_observe=True, **kw):
        """Normal pipeline call. Test convenience: if the previous segment is approved but has no accepted
        observation, a PERFECT synthetic observation is recorded and accepted first (auto_observe=False disables)."""
        provider = provider or SimulatedProvider(cost=1)
        kw.setdefault("model", "sim-model")
        kw.setdefault("params", {"prompt": f"segment {index}"})
        if (self.root / "projects" / project / "project.json").is_file():
            if auto_observe and index > 1:
                from studio.continuity.observations import current_accepted
                ok, _ = self.studio.segments.approval_status(project, index - 1)
                if ok and current_accepted(self.studio, project, index - 1)[0] is None:
                    observe_and_accept(self, project, index - 1)
            if "brief_sha256" not in kw["params"]:
                b = self.prepare_brief(project, index, provider)
                kw["params"] = {**kw["params"], "brief_sha256": b["brief_sha256"]}
        return generate_segment(self.studio, provider, project, index, **kw)

    def current_hash(self, project, index):
        _, ver = self.studio.segments.review_target(project, index)
        return ver["content_hash"]

    def pass_qc(self, project, index):
        self.studio.segments.start_qc(project, index)
        return self.studio.segments.record_qc(project, index, qc_report(self.current_hash(project, index))).result

    def run_qc(self, project, index, **kw):
        self.studio.segments.start_qc(project, index)
        return self.studio.segments.record_qc(project, index, qc_report(self.current_hash(project, index), **kw))

    def owner_decides(self, action, project, index, **kw):
        seg, ver = self.studio.segments.review_target(project, index)
        subject = self.studio.segments.decision_subject(action, project, index, ver["version_no"], ver["content_hash"])
        conf = simulate_owner(subject)
        fn = {"approve": self.studio.segments.approve,
              "request-changes": self.studio.segments.request_changes,
              "reopen": self.studio.segments.reopen_approved}[action]
        args = [project, index, ver["version_no"], ver["content_hash"], conf]
        if action == "request-changes":
            args.append(kw.get("notes", "please fix"))
        if action == "reopen":
            args.append(kw.get("reason", "owner wants a change"))
        fn(*args)
        return conf

    def produce_and_approve(self, project, index):
        self.generate(project, index)
        self.pass_qc(project, index)
        self.owner_decides("approve", project, index)

    def tx_count(self, where="1=1", params=()):
        return self.studio.conn.execute(f"SELECT COUNT(*) FROM budget_transactions WHERE {where}", params).fetchone()[0]

    def assertBlocked(self, exc_type, code, fn, *a, **kw):
        with self.assertRaises(exc_type) as cm:
            fn(*a, **kw)
        self.assertEqual(cm.exception.code, code, msg=str(cm.exception))
        return cm.exception
