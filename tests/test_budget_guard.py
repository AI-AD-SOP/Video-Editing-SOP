import json
import sqlite3
import unittest

from helpers import SAFE_BUDGET, StudioTestCase, simulate_owner

from studio.errors import BudgetBlocked, HumanConfirmationError
from studio.providers import GenerationRequest, SimulatedProvider


def reserve(studio, cost=1, segment=1, version=1, params=None, **kw):
    return studio.budget.reserve(
        project=kw.pop("project", "demo"), segment_index=segment, target_version=version, provider="simulated",
        model="sim-model", params=params or {"prompt": f"p{segment}-{version}"}, estimated_cost=cost, **kw)


class ShippedConfig(StudioTestCase):
    def test_shipped_budget_is_disabled_and_zero(self):
        self.assertFalse(SAFE_BUDGET["paid_generation_enabled"])
        for k in ("max_credits_per_request", "max_credits_per_segment_including_retries",
                  "max_credits_per_project", "max_credits_per_day"):
            self.assertEqual(SAFE_BUDGET[k], 0, k)

    def test_paid_generation_disabled_blocks_everything(self):
        self.assertBlocked(BudgetBlocked, "PAID_DISABLED", reserve, self.studio, cost=0.01)
        self.assertEqual(self.tx_count(), 0)

    def test_blocked_decisions_are_logged(self):
        with self.assertRaises(BudgetBlocked):
            reserve(self.studio)
        row = self.studio.conn.execute("SELECT * FROM budget_decisions ORDER BY id DESC").fetchone()
        self.assertEqual((row["allowed"], row["code"]), (0, "PAID_DISABLED"))

    def test_decision_log_is_append_only(self):
        with self.assertRaises(BudgetBlocked):
            reserve(self.studio)
        with self.assertRaises(sqlite3.DatabaseError):
            self.studio.conn.execute("UPDATE budget_decisions SET allowed = 1")
        with self.assertRaises(sqlite3.DatabaseError):
            self.studio.conn.execute("DELETE FROM budget_decisions")

    def test_invalid_config_blocks(self):
        bad = dict(SAFE_BUDGET, max_credits_per_request=-5)
        self.write_budget(bad)
        self.assertBlocked(BudgetBlocked, "CONFIG_INVALID", reserve, self.studio)
        (self.root / "config" / "budget.json").write_text("{not json", encoding="utf-8")
        self.assertBlocked(BudgetBlocked, "CONFIG_INVALID", reserve, self.studio)


class SpendingAuthorization(StudioTestCase):
    def test_loosening_without_owner_is_blocked(self):
        reserve_fail = lambda: reserve(self.studio)  # noqa: E731
        with self.assertRaises(BudgetBlocked):
            reserve_fail()  # records the safe baseline
        loosened = dict(SAFE_BUDGET, paid_generation_enabled=True, max_credits_per_request=50,
                        max_credits_per_segment_including_retries=50, max_credits_per_project=50,
                        max_credits_per_day=50, require_owner_confirmation_above_credits=50)
        self.write_budget(loosened)  # e.g. someone edits the file directly
        self.assertBlocked(BudgetBlocked, "CONFIG_UNAUTHORIZED", reserve_fail)

    def test_permissive_config_with_no_history_is_blocked(self):
        self.write_budget(dict(SAFE_BUDGET, paid_generation_enabled=True, max_credits_per_request=5))
        self.assertBlocked(BudgetBlocked, "CONFIG_UNAUTHORIZED", reserve, self.studio)

    def test_owner_authorization_unlocks_and_tightening_is_automatic(self):
        cfg = self.enable_budget()
        reserve(self.studio, cost=2)
        tighter = dict(cfg, max_credits_per_request=1)
        self.write_budget(tighter)
        self.assertBlocked(BudgetBlocked, "OVER_REQUEST_LIMIT", reserve, self.studio, cost=2, segment=2)
        # going back up to the old value is a loosening relative to the tightened config -> needs owner
        self.write_budget(cfg)
        self.assertBlocked(BudgetBlocked, "CONFIG_UNAUTHORIZED", reserve, self.studio, cost=2, segment=3)

    def test_authorization_requires_matching_confirmation(self):
        cfg = dict(SAFE_BUDGET, paid_generation_enabled=True, max_credits_per_request=5)
        self.write_budget(cfg)
        wrong = simulate_owner("budget:somethingelse")
        self.assertBlocked(HumanConfirmationError, "WRONG_SUBJECT", self.studio.budget.authorize_current_config, wrong)
        self.assertBlocked(HumanConfirmationError, "MISSING", self.studio.budget.authorize_current_config, None)
        good = simulate_owner(self.studio.budget.authorization_subject(cfg))
        self.studio.budget.authorize_current_config(good)
        self.assertBlocked(HumanConfirmationError, "REUSED", self.studio.budget.authorize_current_config, good)


class PaidSwitchOff(StudioTestCase):
    paid_switch = "false"

    def test_env_switch_off_blocks_even_when_config_enabled(self):
        self.enable_budget()
        self.assertBlocked(BudgetBlocked, "PAID_SWITCH_OFF", reserve, self.studio)


class Limits(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.enable_budget()

    def test_unknown_cost_blocked(self):
        for bad in (None, "abc", -1, float("nan"), float("inf"), True):
            self.assertBlocked(BudgetBlocked, "UNKNOWN_COST", reserve, self.studio, cost=bad)
        self.assertEqual(self.tx_count(), 0)

    def test_request_over_per_request_limit(self):
        self.assertBlocked(BudgetBlocked, "OVER_REQUEST_LIMIT", reserve, self.studio, cost=10.01)
        reserve(self.studio, cost=10)

    def test_segment_limit_includes_retries(self):
        for v in (1, 2, 3):
            reserve(self.studio, cost=10, version=v)  # 30 of 30
        self.assertBlocked(BudgetBlocked, "OVER_SEGMENT_LIMIT", reserve, self.studio, cost=1, version=4)

    def test_project_limit(self):
        self.enable_budget(max_credits_per_project=15)
        reserve(self.studio, cost=10, segment=1)
        self.assertBlocked(BudgetBlocked, "OVER_PROJECT_LIMIT", reserve, self.studio, cost=6, segment=2)
        reserve(self.studio, cost=6, segment=2, project="other")  # other project unaffected

    def test_daily_limit_and_rollover(self):
        self.enable_budget(max_credits_per_day=12)
        reserve(self.studio, cost=10, segment=1)
        self.assertBlocked(BudgetBlocked, "OVER_DAILY_LIMIT", reserve, self.studio, cost=3, segment=2)
        self.advance_days(1)
        reserve(self.studio, cost=3, segment=2)

    def test_pending_reservations_hold_credits(self):
        self.enable_budget(max_credits_per_project=15)
        first = reserve(self.studio, cost=10, segment=1)
        self.assertEqual(self.studio.budget.summary()["pending_count"], 1)
        self.assertBlocked(BudgetBlocked, "OVER_PROJECT_LIMIT", reserve, self.studio, cost=6, segment=2)
        self.studio.budget.cancel(first.id)  # never sent -> credits released
        reserve(self.studio, cost=6, segment=2)

    def test_submitted_requests_cannot_be_cancelled(self):
        r = reserve(self.studio, cost=1)
        self.studio.budget.mark_submitted(r.id)
        self.assertBlocked(BudgetBlocked, "BAD_TRANSACTION_STATE", self.studio.budget.cancel, r.id)

    def test_duplicate_pending_and_completed(self):
        r = reserve(self.studio, cost=1)
        self.assertBlocked(BudgetBlocked, "DUPLICATE_PENDING", reserve, self.studio, cost=1)
        self.studio.budget.mark_submitted(r.id)
        self.studio.budget.mark_completed(r.id, actual_cost=1)
        self.assertBlocked(BudgetBlocked, "DUPLICATE_COMPLETED", reserve, self.studio, cost=1)

    def test_same_request_after_failure_is_a_counted_retry(self):
        r = reserve(self.studio, cost=1)
        self.studio.budget.mark_failed(r.id, error="boom")
        reserve(self.studio, cost=1, reason="auto_retry")

    def test_max_automatic_retries(self):
        for _ in range(2):
            r = reserve(self.studio, cost=1, reason="auto_retry")
            self.studio.budget.mark_failed(r.id, error="boom")
        self.assertBlocked(BudgetBlocked, "MAX_AUTO_RETRIES", reserve, self.studio, cost=1, reason="auto_retry")

    def test_max_attempts_per_segment(self):
        self.enable_budget(max_generation_attempts_per_segment=2)
        reserve(self.studio, cost=1, version=1)
        reserve(self.studio, cost=1, version=2)
        self.assertBlocked(BudgetBlocked, "MAX_ATTEMPTS", reserve, self.studio, cost=1, version=3)

    def test_ai_defect_decisions_need_owner_delegation(self):
        # OD-015: without the owner's active delegation an AI judgment alone never confirms a defect
        from studio.inspection.defects import DELEGATED, delegation_active
        import json as _json
        self.assertFalse(delegation_active(self.root))
        p = self.root / "config" / "owner_decisions.json"
        d = _json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {"decisions": []}
        d.setdefault("decisions", []).append({"id": "OD-T", "topic": "ai_qc_defect_decisions", "status": "active"})
        p.write_text(_json.dumps(d), encoding="utf-8")
        self.assertTrue(delegation_active(self.root))
        self.assertEqual(DELEGATED, "ai_owner_delegated")

    def test_prompt_never_reverses_keep_rules(self):
        # a 'prohibited' rule worded as the state to keep must not get 'do not' put in front of it
        from studio.revana.prompt import _prohibition
        self.assertEqual(_prohibition("glasses stay on"), "keep: glasses stay on")
        self.assertEqual(_prohibition("Robert not in frame"), "keep: Robert not in frame")
        self.assertEqual(_prohibition("no captions"), "no captions")
        self.assertEqual(_prohibition("Never smile"), "Never smile")

    def test_reference_asset_attempts_count_per_asset(self):
        # segment 0 = reference assets: one character sheet's attempts never use up another's
        self.enable_budget(max_generation_attempts_per_segment=2)
        for v in (1, 2):
            reserve(self.studio, cost=1, segment=0, version=v, purpose="character sheet A",
                    params={"prompt": f"a{v}"})
        self.assertBlocked(BudgetBlocked, "MAX_ATTEMPTS", reserve, self.studio, cost=1, segment=0, version=3,
                           purpose="character sheet A", params={"prompt": "a3"})
        reserve(self.studio, cost=1, segment=0, version=1, purpose="character sheet B", params={"prompt": "b1"})
        # regular segments are unchanged: purpose does not split them
        reserve(self.studio, cost=1, segment=1, version=1, purpose="x", params={"prompt": "s1"})
        reserve(self.studio, cost=1, segment=1, version=2, purpose="y", params={"prompt": "s2"})
        self.assertBlocked(BudgetBlocked, "MAX_ATTEMPTS", reserve, self.studio, cost=1, segment=1, version=3,
                           purpose="z", params={"prompt": "s3"})

    def test_owner_confirmation_above_threshold(self):
        self.enable_budget(require_owner_confirmation_above_credits=5)
        self.assertBlocked(BudgetBlocked, "OWNER_CONFIRMATION_REQUIRED", reserve, self.studio, cost=6)
        wrong = simulate_owner("spend:not-this-request:6000000")
        self.assertBlocked(BudgetBlocked, "OWNER_CONFIRMATION_REQUIRED", reserve, self.studio, cost=6,
                           owner_confirmation=wrong)
        from studio.budget import request_fingerprint
        fp = request_fingerprint("demo", 1, 1, "simulated", "sim-model", {"prompt": "p1-1"})
        good = simulate_owner(self.studio.budget.spend_confirmation_subject(fp, 6))
        r = reserve(self.studio, cost=6, owner_confirmation=good)
        self.studio.budget.mark_failed(r.id)
        self.assertBlocked(BudgetBlocked, "OWNER_CONFIRMATION_REQUIRED", reserve, self.studio, cost=6,
                           reason="auto_retry", owner_confirmation=good)  # reuse refused

    def test_reconciliation_uses_actual_cost(self):
        r = reserve(self.studio, cost=2)
        self.studio.budget.mark_submitted(r.id)
        self.studio.budget.mark_completed(r.id)  # API did not report a cost -> estimate counts
        self.assertEqual(self.studio.budget.summary()["total_committed"], "2")
        diff = self.studio.budget.reconcile(r.id, 2.5)
        self.assertEqual(diff, "0.5")
        self.assertEqual(self.studio.budget.summary()["total_committed"], "2.5")
        rec = self.studio.conn.execute("SELECT COUNT(*) FROM reconciliations").fetchone()[0]
        self.assertEqual(rec, 1)
        self.assertBlocked(BudgetBlocked, "UNKNOWN_COST", self.studio.budget.reconcile, r.id, None)

    def test_failed_request_that_still_charged_is_counted(self):
        r = reserve(self.studio, cost=2)
        self.studio.budget.mark_failed(r.id, actual_cost=1.25, error="provider error")
        self.assertEqual(self.studio.budget.summary()["total_committed"], "1.25")

    def test_provider_refuses_to_send_without_valid_reservation(self):
        p = SimulatedProvider(cost=1)
        req = GenerationRequest("demo", 1, 1, "sim-model", {"prompt": "x"})
        out = self.root / "x.mp4"
        self.assertBlocked(BudgetBlocked, "NO_RESERVATION", p.submit, self.studio, None, req, out)
        other = reserve(self.studio, cost=1, params={"prompt": "different"})
        self.assertBlocked(BudgetBlocked, "RESERVATION_MISMATCH", p.submit, self.studio, other, req, out)
        self.studio.budget.cancel(other.id)
        good = reserve(self.studio, cost=1, params={"prompt": "x"})
        self.studio.budget.cancel(good.id)
        self.assertBlocked(BudgetBlocked, "RESERVATION_NOT_LIVE", p.submit, self.studio, good, req, out)
        self.assertEqual(p.calls, 0)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
