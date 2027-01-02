"""OD-011 (2026-11-24): automatic spending within owner-set standing limits, with an informational cost notice.

Verifies the NEW authorized behaviour: no terminal budget authorization when the config matches an active owner
decision exactly; still blocked when looser, unknown or over limits; notices printed and stored; balance checked.
"""

import json
import shutil

from helpers import ROOT, SAFE_BUDGET, StudioTestCase, TEST_LIMITS
from studio.budget import BudgetBlocked
from studio.errors import GenerationFailed

LIMITS = {**{k: SAFE_BUDGET[k] for k in ("paid_generation_enabled", "max_credits_per_request",
                                         "max_credits_per_segment_including_retries", "max_credits_per_project",
                                         "max_credits_per_day", "max_generation_attempts_per_segment",
                                         "max_automatic_retries_per_segment", "require_owner_confirmation_above_credits")},
          **{k: v for k, v in TEST_LIMITS.items()}}


class StandingLimits(StudioTestCase):
    def decide(self, limits, status="active", topic="standing_spending_limits"):
        (self.root / "config" / "owner_decisions.json").write_text(json.dumps({"schema_version": 1, "decisions": [
            {"id": "OD-T1", "topic": topic, "status": status, "decision": "SYNTHETIC test limits",
             "limits": limits}]}), encoding="utf-8")

    def use(self, limits):
        self.write_budget({**SAFE_BUDGET, **limits})

    def setUp(self):
        super().setUp()
        self.notices = []
        self.studio.notify = self.notices.append

    def test_matching_owner_decision_authorizes_without_terminal(self):
        self.decide(LIMITS)
        self.use(LIMITS)
        p = self.new_project("auto", 3)
        self.studio.notify = self.notices.append
        self.generate(p, 1)
        row = self.studio.conn.execute("SELECT channel FROM budget_authorizations ORDER BY id DESC").fetchone()
        self.assertEqual(row["channel"], "owner-decision:OD-T1")
        self.assertTrue(any(n.startswith("[cost notice] Generating") for n in self.notices))
        n = self.studio.conn.execute("SELECT * FROM spending_notices ORDER BY id DESC").fetchone()
        self.assertEqual(n["outcome"], "proceeding")
        body = json.loads(n["notice_json"])
        for k in ("what", "why", "model", "estimated_credits", "kind", "project_spent_credits"):
            self.assertIn(k, body)
        self.assertEqual(body["kind"], "initial generation")

    def test_looser_than_the_decision_is_still_blocked(self):
        self.decide(LIMITS)
        self.use({**LIMITS, "max_credits_per_request": LIMITS["max_credits_per_request"] + 1})
        p = self.new_project("loose", 3)
        self.assertBlocked(BudgetBlocked, "CONFIG_UNAUTHORIZED", self.generate, p, 1)
        n = self.studio.conn.execute("SELECT outcome FROM spending_notices ORDER BY id DESC").fetchone()
        self.assertEqual(n["outcome"], "blocked:CONFIG_UNAUTHORIZED")

    def test_inactive_or_wrong_topic_decisions_do_not_authorize(self):
        for kw in ({"status": "superseded"}, {"topic": "something_else"}):
            self.decide(LIMITS, **kw)
            self.use(LIMITS)
            p = self.new_project(f"x{len(kw)}{list(kw)[0]}", 3)
            self.assertBlocked(BudgetBlocked, "CONFIG_UNAUTHORIZED", self.generate, p, 1)

    def test_limits_and_unknown_cost_still_apply(self):
        self.decide(LIMITS)
        self.use(LIMITS)
        p = self.new_project("lim", 3)
        from studio.providers import SimulatedProvider
        self.assertBlocked(BudgetBlocked, "OVER_REQUEST_LIMIT", self.generate, p, 1,
                           provider=SimulatedProvider(cost=LIMITS["max_credits_per_request"] + 1))
        self.assertBlocked(BudgetBlocked, "UNKNOWN_COST", self.generate, p, 1, provider=SimulatedProvider(cost=None))

    def test_tightening_back_to_zero_needs_no_authorization(self):
        self.decide(LIMITS)
        self.use(LIMITS)
        p = self.new_project("tight", 3)
        self.generate(p, 1)
        self.write_budget(SAFE_BUDGET)   # restore zero: a tightening, accepted with no authorization
        q = self.new_project("tight2", 3)
        self.assertBlocked(BudgetBlocked, "PAID_DISABLED", self.generate, q, 1)
        row = self.studio.conn.execute("SELECT channel FROM budget_authorizations ORDER BY id DESC").fetchone()
        self.assertEqual(row["channel"], "auto-tightening")

    def test_real_studio_has_no_standing_limits(self):
        d = json.loads((ROOT / "config" / "owner_decisions.json").read_text(encoding="utf-8"))
        self.assertFalse([x for x in d["decisions"] if x.get("topic") == "standing_spending_limits"],
                         "real Everwell production must stay disabled until the owner sets standing limits")
        b = json.loads((ROOT / "config" / "budget.json").read_text(encoding="utf-8"))
        self.assertFalse(b["paid_generation_enabled"])
        self.assertEqual(b["max_credits_per_request"], 0)


class BalanceCheck(StudioTestCase):
    def test_insufficient_balance_stops_before_upload_or_submission(self):
        from test_media_provider import FakeRevana, KEY
        from test_continuity_engine import split_seg01
        from studio.revana.provider import RevanaVideoProvider
        from studio.pipeline import generate_segment
        (self.root / "config" / "providers").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "config" / "providers" / "revana.json", self.root / "config" / "providers" / "revana.json")
        self.enable_budget(max_credits_per_request=1000, max_credits_per_segment_including_retries=3000,
                           max_credits_per_project=5000, max_credits_per_day=5000,
                           require_owner_confirmation_above_credits=5000)
        p = self.new_project("bal", 3)
        split_seg01(self, p)
        fake = FakeRevana(self.root, credits=10.0)
        prov = RevanaVideoProvider(self.studio, transport=fake, key_loader=lambda: KEY, sleep=lambda s: None,
                                clock=lambda: 0.0)
        b = self.prepare_brief(p, 1, prov)
        self.assertBlocked(GenerationFailed, "GENERATION_FAILED", generate_segment, self.studio, prov, p, 1,
                           model="seedance-2.5", params={"brief_sha256": b["brief_sha256"]})
        self.assertEqual((fake.creates, fake.uploads), (0, 0))
        tx = self.studio.conn.execute("SELECT status, actual_micro FROM budget_transactions").fetchone()
        self.assertEqual((tx["status"], tx["actual_micro"]), ("failed", 0))
