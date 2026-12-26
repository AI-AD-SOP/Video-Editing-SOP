"""Phase 12 offline tests: controller adapters (manual / mock / official CLI with a FAKE process runner), queue leases
and restart recovery, production control. No live `claude` process is ever started here; no credits; no models."""

import json

from helpers import StudioTestCase, observe_and_accept
from studio.controller import adapter as C, production as P
from studio.dashboard import tasks as T


def authorize_cli(root, **live):
    cfg = {"mode": "claude_cli", "live_cli": {"enabled": True, "authorized_by_owner": {"words": "SYNTHETIC TEST"},
                                              "executable": "claude", "max_turns": 5, "timeout_seconds": 60, **live}}
    (root / "config" / "controller.json").write_text(json.dumps(cfg), encoding="utf-8")


class FakeRunner:
    def __init__(self, rc=0, out=None, err=""):
        self.rc, self.out, self.err, self.calls = rc, out, err, []

    def __call__(self, argv, *, env, cwd, timeout):
        self.calls.append({"argv": argv, "env": env, "cwd": cwd})
        return self.rc, json.dumps(self.out if self.out is not None else
                                   {"type": "result", "subtype": "success", "is_error": False, "result": "done"}), self.err


class Base(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.studio.notify = lambda *_: None
        self.p = self.new_project("ctl", 3)

    def ctask(self, kind="record_observation", scope="SEG01", payload=None):
        return T.enqueue(self.studio, kind, self.p, scope, payload or {"segment": 1}, requested_by="test", synthetic=True)


class Command(Base):
    def test_command_is_locked_down_and_never_bare_or_bypass(self):
        t = self.ctask()
        argv = C.build_command(C.load_config(self.root), T.get(self.studio, t["uid"]))
        self.assertEqual(argv[:2], ["claude", "-p"])
        for bad in ("--bare", "--dangerously-skip-permissions", "bypassPermissions"):
            self.assertNotIn(bad, argv)
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(argv[argv.index("--output-format") + 1], "json")
        dis = argv[argv.index("--disallowedTools") + 1]
        for owner_only in ("studio.cmd approve", "budget authorize", "final approve", "provider reconcile"):
            self.assertIn(owner_only, dis)
        self.assertIn("WebFetch", dis)
        self.assertIn("Read(./secrets/**)", dis)
        self.assertIn("TASK-DATA-", argv[2])                                  # task data fenced as untrusted

    def test_unknown_kind_has_no_prompt(self):
        with self.assertRaises(C.ControllerError):
            C.build_prompt({"uid": "DT-1", "kind": "rm -rf", "project": "x", "scope": "s", "payload": {}})

    def test_environment_is_sanitized_of_api_keys_and_tokens(self):
        env = C.sanitized_env({"ANTHROPIC_API_KEY": "sk-x", "ANTHROPIC_AUTH_TOKEN": "t", "CLAUDE_CODE_OAUTH_TOKEN": "o",
                               "CLAUDE_CODE_USE_BEDROCK": "1", "REVANA_API_KEY": "k", "MY_SECRET": "s", "PATH": "C:\\x",
                               "USERPROFILE": "C:\\Users\\o"})
        self.assertEqual(set(env), {"PATH", "USERPROFILE"})

    def test_manual_queue_is_the_default_and_live_cli_is_not_authorized(self):
        self.assertIsInstance(C.get_adapter(self.studio), C.ManualQueueController)
        ok, why = C.ClaudeCLIController(self.root).available(self.studio)
        self.assertFalse(ok)
        self.assertIn("NOT authorized", why)
        self.assertEqual(C.status(self.studio)["live_runs"], 0)

    def test_api_key_helper_refused(self):
        authorize_cli(self.root)
        (self.root / ".claude").mkdir(exist_ok=True)
        (self.root / ".claude" / "settings.json").write_text(json.dumps({"apiKeyHelper": "x.cmd"}), encoding="utf-8")
        ok, why = C.ClaudeCLIController(self.root).available(self.studio)
        self.assertFalse(ok)
        self.assertIn("apiKeyHelper", why)


class Processing(Base):
    def test_fake_cli_success_is_recorded_as_mock_not_live(self):
        authorize_cli(self.root)
        t = self.ctask()
        fr = FakeRunner()
        out = C.ClaudeCLIController(self.root, runner=fr).process_next(self.studio, worker_id="w1")
        self.assertEqual(out["uid"], t["uid"])
        self.assertEqual(out["status"], "completed")
        self.assertNotIn("ANTHROPIC_API_KEY", fr.calls[0]["env"])
        row = self.studio.conn.execute("SELECT mode, status FROM controller_runs").fetchone()
        self.assertEqual((row["mode"], row["status"]), ("mock", "success"))
        self.assertEqual(C.status(self.studio)["live_runs"], 0)

    def test_usage_limit_pauses_and_returns_task_to_queue(self):
        authorize_cli(self.root)
        t = self.ctask()
        fr = FakeRunner(rc=1, out={"type": "result", "subtype": "error_during_execution", "is_error": True,
                                   "result": "You've hit your session limit · resets 3:45pm"})
        C.ClaudeCLIController(self.root, runner=fr).process_next(self.studio)
        self.assertEqual(T.get(self.studio, t["uid"])["status"], "waiting_for_controller")
        self.assertTrue(P.is_paused_by_limit(self.studio))
        self.assertIsNone(C.ClaudeCLIController(self.root, runner=fr).process_next(self.studio))
        self.assertEqual(len(fr.calls), 1)                                    # nothing runs while paused

    def test_paid_task_ending_ambiguously_becomes_uncertain_never_retried(self):
        authorize_cli(self.root)
        t = self.ctask("generate_segment", payload={"segment": 1})
        fr = FakeRunner(rc=1, out={"type": "result", "subtype": "error_during_execution", "is_error": True,
                                   "result": "connection lost"})
        C.ClaudeCLIController(self.root, runner=fr).process_next(self.studio)
        self.assertEqual(T.get(self.studio, t["uid"])["status"], "uncertain")
        self.assertIsNone(C.ClaudeCLIController(self.root, runner=fr).process_next(self.studio))
        self.assertEqual(len(fr.calls), 1)

    def test_permission_denial_blocks(self):
        authorize_cli(self.root)
        t = self.ctask()
        fr = FakeRunner(out={"type": "result", "subtype": "success", "is_error": False, "result": "x",
                             "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "studio approve"}}]})
        C.ClaudeCLIController(self.root, runner=fr).process_next(self.studio)
        self.assertEqual(T.get(self.studio, t["uid"])["status"], "blocked")

    def test_mock_controller(self):
        t = self.ctask()
        C.MockController(lambda s, task: {"outcome": "success", "detail": "ok", "json": {}}).process_next(self.studio)
        self.assertEqual(T.get(self.studio, t["uid"])["status"], "completed")


class Leases(Base):
    def test_two_workers_never_claim_the_same_task_and_live_leases_survive_recovery(self):
        a = T.enqueue(self.studio, "validate_plan", self.p, "plan", {}, requested_by="t", synthetic=True)
        b = T.enqueue(self.studio, "render_plan", self.p, "plan", {}, requested_by="t", synthetic=True)
        c1 = T.claim_next(self.studio, worker_id="w1")
        c2 = T.claim_next(self.studio, worker_id="w2")             # same project+scope: must wait
        self.assertEqual(c1["uid"], a["uid"])
        self.assertIsNone(c2)
        self.assertEqual(T.recover(self.studio), 0)                 # w1's lease is live: untouched
        self.assertTrue(T.heartbeat(self.studio, a["uid"], "w1"))
        self.assertFalse(T.heartbeat(self.studio, a["uid"], "w2"))
        self.advance_days(1)                                        # lease expired (worker died)
        self.assertEqual(T.recover(self.studio), 1)
        self.assertEqual(T.get(self.studio, a["uid"])["status"], "queued")
        del b

    def test_interrupted_paid_controller_task_becomes_uncertain(self):
        t = self.ctask("generate_segment", payload={"segment": 1})
        T.claim_next(self.studio, "controller", worker_id="w1")
        self.advance_days(1)
        T.recover(self.studio)
        self.assertEqual(T.get(self.studio, t["uid"])["status"], "uncertain")

    def test_duplicate_generation_requests_merge(self):
        a = self.ctask("generate_segment", payload={"segment": 1})
        b = self.ctask("generate_segment", payload={"segment": 1})
        self.assertEqual(a["uid"], b["uid"])
        self.assertTrue(b["duplicate"])


class Production(Base):
    def test_stopped_by_default_and_one_task_at_a_time(self):
        self.assertEqual(P.advance(self.studio, self.p)["action"], "idle")
        P.set_state(self.studio, self.p, "running", actor="test")
        d = P.advance(self.studio, self.p)
        self.assertEqual(d["action"], "queue")
        self.assertEqual(T.get(self.studio, d["queued"])["kind"], "generate_segment")
        self.assertEqual(T.get(self.studio, d["queued"])["executor"], "controller")
        self.assertEqual(P.advance(self.studio, self.p)["action"], "wait")     # no second task

    def test_full_chain_approval_observation_then_next_segment(self):
        P.set_state(self.studio, self.p, "running", actor="test")
        g = P.advance(self.studio, self.p)
        T.transition(self.studio, g["queued"], "running", actor="claude")
        self.enable_budget()
        self.generate(self.p, 1)                                     # what Claude does for the task
        T.transition(self.studio, g["queued"], "completed", actor="claude")
        self.assertEqual(T.get(self.studio, P.advance(self.studio, self.p)["queued"])["kind"], "inspect_segment")
        for t in T.list_tasks(self.studio, self.p, status="queued"):
            T.transition(self.studio, t["uid"], "cancelled", actor="test")
        self.pass_qc(self.p, 1)
        self.assertEqual(P.next_step(self.studio, self.p)["action"], "owner_review")   # never auto-approved
        self.owner_decides("approve", self.p, 1)
        d = P.advance(self.studio, self.p)
        self.assertEqual(T.get(self.studio, d["queued"])["kind"], "record_observation")
        T.transition(self.studio, d["queued"], "cancelled", actor="test")
        observe_and_accept(self, self.p, 1, accept=False)
        self.assertEqual(P.next_step(self.studio, self.p)["action"], "owner_accept_observation")
        from studio.continuity.observations import accept_observation, acceptance_subject, assess, get_observation, sha
        from helpers import simulate_owner
        row = self.studio.conn.execute("SELECT uid FROM continuity_observations ORDER BY id DESC LIMIT 1").fetchone()
        pdir = self.root / "projects" / self.p
        plan = json.loads((pdir / "plan" / "shot-plan.json").read_text(encoding="utf-8"))
        ledger = json.loads((pdir / "script" / "ledger.json").read_text(encoding="utf-8"))
        r, rec = get_observation(self.studio, row["uid"])
        conf = simulate_owner(acceptance_subject(self.p, 1, r["version_no"], r["record_sha256"],
                                                 sha(assess(plan, ledger, rec)["adjustments"])))
        accept_observation(self.studio, self.p, row["uid"], conf, plan=plan, ledger=ledger)
        d = P.advance(self.studio, self.p)
        t = T.get(self.studio, d["queued"])
        self.assertEqual((t["kind"], t["scope"]), ("generate_segment", "SEG02"))

    def test_pending_paid_request_blocks_new_work(self):
        P.set_state(self.studio, self.p, "running", actor="test")
        from unittest import mock
        with mock.patch.object(type(self.studio.budget), "summary", return_value={"pending_count": 1}):
            self.assertEqual(P.advance(self.studio, self.p)["action"], "reconcile")

    def test_all_approved_queues_local_assembly(self):
        self.enable_budget()
        for i in (1, 2, 3):
            self.produce_and_approve(self.p, i)
        P.set_state(self.studio, self.p, "running", actor="test")
        d = P.advance(self.studio, self.p)
        self.assertEqual(T.get(self.studio, d["queued"])["kind"], "assemble")
        self.assertEqual(T.get(self.studio, d["queued"])["executor"], "worker")
