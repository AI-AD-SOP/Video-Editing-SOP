import io
import unittest

from helpers import StudioTestCase, simulate_owner

from studio import segments as S
from studio.errors import (ApprovedFootageProtected, GateBlocked, GenerationFailed, HumanConfirmationError,
                           InvalidTransition)
from studio.human import HumanConfirmation, confirm_in_terminal
from studio.providers import SimulatedProvider


class Gate(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.enable_budget()
        self.p = self.new_project("demo", 3)

    def state(self, i):
        return self.studio.segments.get(self.p, i).state

    # ---------------------------------------------------------------- ordering
    def test_segment_2_blocked_until_segment_1_approved(self):
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 2)
        self.generate(self.p, 1)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 2)
        self.assertEqual(self.tx_count("segment_index = 2"), 0, "no credits may be reserved for a locked segment")

    def test_rule_applies_to_every_later_segment(self):
        self.produce_and_approve(self.p, 1)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 3)
        self.produce_and_approve(self.p, 2)
        self.generate(self.p, 3)
        self.assertEqual(self.state(3), S.GENERATED)

    def test_approving_segment_unlocks_next(self):
        self.produce_and_approve(self.p, 1)
        self.assertEqual(self.state(1), S.APPROVED)
        self.assertEqual(self.studio.segments.approval_status(self.p, 1), (True, "approved"))
        self.generate(self.p, 2)
        self.assertEqual(self.state(2), S.GENERATED)

    # ---------------------------------------------------------------- QC is not approval
    def test_passing_qc_is_not_approval(self):
        self.generate(self.p, 1)
        self.assertEqual(self.pass_qc(self.p, 1), "ready_for_owner")
        self.assertEqual(self.state(1), S.AWAITING_APPROVAL)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 2)

    def test_failed_qc_goes_to_changes_requested(self):
        self.generate(self.p, 1)
        self.run_qc(self.p, 1, overrides={"physical_realism": {
            "status": "FAIL", "severity": "MAJOR", "notes": "hand has six fingers"}})
        self.assertEqual(self.state(1), S.CHANGES_REQUESTED)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 2)

    # ---------------------------------------------------------------- bypass attempts
    def _awaiting(self):
        self.generate(self.p, 1)
        self.pass_qc(self.p, 1)
        return self.studio.segments.review_target(self.p, 1)

    def test_cannot_approve_without_confirmation(self):
        seg, ver = self._awaiting()
        self.assertBlocked(HumanConfirmationError, "MISSING", self.studio.segments.approve,
                           self.p, 1, ver["version_no"], ver["content_hash"], None)
        self.assertEqual(self.state(1), S.AWAITING_APPROVAL)

    def test_cannot_forge_a_confirmation_object(self):
        with self.assertRaises(HumanConfirmationError):
            HumanConfirmation("approve:x", "owner-terminal", "me", "nonce", "now")

    def test_confirmation_requires_interactive_terminal(self):
        seg, ver = self._awaiting()
        subject = self.studio.segments.decision_subject("approve", self.p, 1, ver["version_no"], ver["content_hash"])
        self.assertBlocked(HumanConfirmationError, "NOT_INTERACTIVE", confirm_in_terminal, subject, "x",
                           stdin=io.StringIO("ABC123\n"), input_fn=lambda _: "ABC123", output_fn=lambda *a: None)

    def test_null_device_is_not_treated_as_a_terminal(self):
        """Windows reports NUL as a TTY; Claude's command tool reads from NUL. Must be refused."""
        import os
        from studio.human import is_interactive
        with open(os.devnull, "r") as nul:
            self.assertFalse(is_interactive(nul))
        self.assertFalse(is_interactive(io.StringIO("x")))
        self.assertFalse(is_interactive(None))

    def test_wrong_code_is_rejected(self):
        from helpers import FakeTTY
        self.assertBlocked(HumanConfirmationError, "CODE_MISMATCH", confirm_in_terminal, "s", "x",
                           stdin=FakeTTY(), input_fn=lambda _: "000000", output_fn=lambda *a: None)

    def test_confirmation_for_other_segment_or_action_is_rejected(self):
        seg, ver = self._awaiting()
        other = simulate_owner(self.studio.segments.decision_subject("approve", self.p, 2, 1, ver["content_hash"]))
        self.assertBlocked(HumanConfirmationError, "WRONG_SUBJECT", self.studio.segments.approve,
                           self.p, 1, ver["version_no"], ver["content_hash"], other)
        reject_conf = simulate_owner(self.studio.segments.decision_subject(
            "request-changes", self.p, 1, ver["version_no"], ver["content_hash"]))
        self.assertBlocked(HumanConfirmationError, "WRONG_SUBJECT", self.studio.segments.approve,
                           self.p, 1, ver["version_no"], ver["content_hash"], reject_conf)

    def test_automated_code_cannot_set_approved_state(self):
        seg, _ = self._awaiting()
        with self.assertRaises(InvalidTransition):
            self.studio.segments._set_state(seg, S.APPROVED, "claude")

    def test_editing_state_column_directly_does_not_unlock(self):
        self._awaiting()
        self.studio.conn.execute("UPDATE segments SET state = 'APPROVED' WHERE idx = 1")
        ok, why = self.studio.segments.approval_status(self.p, 1)
        self.assertFalse(ok)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 2)

    def test_confirmation_cannot_be_reused(self):
        seg, ver = self._awaiting()
        conf = self.owner_decides("approve", self.p, 1)
        self.owner_decides("reopen", self.p, 1)
        self.generate(self.p, 1)
        self.pass_qc(self.p, 1)
        _, v2 = self.studio.segments.review_target(self.p, 1)
        with self.assertRaises(HumanConfirmationError):
            self.studio.segments.approve(self.p, 1, v2["version_no"], v2["content_hash"], conf)

    # ---------------------------------------------------------------- rejection
    def test_rejected_segment_keeps_next_locked_and_repair_needs_new_approval(self):
        seg, v1 = self._awaiting()
        self.owner_decides("request-changes", self.p, 1, notes="character's jacket changed colour")
        self.assertEqual(self.state(1), S.CHANGES_REQUESTED)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 2)
        self.generate(self.p, 1, reason="repair", params={"prompt": "segment 1, red jacket throughout"})
        self.assertEqual(self.studio.segments.get(self.p, 1).current_version, 2)
        self.pass_qc(self.p, 1)
        # an approval of the OLD version must not apply to the new one
        old = simulate_owner(self.studio.segments.decision_subject("approve", self.p, 1, 1, v1["content_hash"]))
        self.assertBlocked(HumanConfirmationError, "STALE_VERSION", self.studio.segments.approve,
                           self.p, 1, 1, v1["content_hash"], old)
        self.owner_decides("approve", self.p, 1)
        self.generate(self.p, 2)

    def test_failed_generation_does_not_unlock_next(self):
        with self.assertRaises(GenerationFailed):
            self.generate(self.p, 1, provider=SimulatedProvider(cost=1, fail=True))
        self.assertEqual(self.state(1), S.FAILED)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 2)
        tx = self.studio.conn.execute("SELECT status FROM budget_transactions").fetchone()
        self.assertEqual(tx["status"], "failed")
        self.generate(self.p, 1, reason="auto_retry")  # retry allowed, counted
        self.assertEqual(self.state(1), S.GENERATED)

    def test_failed_generation_after_approval_of_segment_1_keeps_segment_3_locked(self):
        self.produce_and_approve(self.p, 1)
        with self.assertRaises(GenerationFailed):
            self.generate(self.p, 2, provider=SimulatedProvider(cost=1, fail=True))
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 3)

    # ---------------------------------------------------------------- protecting approved footage
    def test_approved_footage_cannot_be_regenerated_or_replaced(self):
        self.produce_and_approve(self.p, 1)
        self.assertBlocked(ApprovedFootageProtected, "APPROVED_FOOTAGE_PROTECTED", self.generate, self.p, 1)
        fake = self.root / "other.mp4"
        fake.write_bytes(b"x")
        self.assertBlocked(ApprovedFootageProtected, "APPROVED_FOOTAGE_PROTECTED",
                           self.studio.segments.register_generated_version, self.p, 1, fake)
        self.assertEqual(self.tx_count("segment_index = 1"), 1, "no credits spent on approved segment")

    def test_approved_file_is_read_only_on_disk(self):
        self.produce_and_approve(self.p, 1)
        _, ver = self.studio.segments.review_target(self.p, 1)
        path = self.studio.segments.abs_path(ver["file_path"])
        with self.assertRaises(PermissionError):
            path.write_bytes(b"overwrite attempt")

    def test_tampered_approved_file_relocks_next_segment(self):
        self.produce_and_approve(self.p, 1)
        _, ver = self.studio.segments.review_target(self.p, 1)
        path = self.studio.segments.abs_path(ver["file_path"])
        S.make_writable(path)
        path.write_bytes(b"silently replaced footage")
        ok, why = self.studio.segments.approval_status(self.p, 1)
        self.assertFalse(ok)
        self.assertIn("modified on disk", why)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 2)

    def test_new_footage_never_overwrites_old_versions(self):
        self.generate(self.p, 1)
        self.pass_qc(self.p, 1)
        self.owner_decides("request-changes", self.p, 1)
        self.generate(self.p, 1, reason="repair", params={"prompt": "take 2"})
        h = self.studio.segments.history(self.p, 1)
        paths = [v["file_path"] for v in h["versions"]]
        self.assertEqual(len(set(paths)), 2)
        for p in paths:
            self.assertTrue(self.studio.segments.abs_path(p).is_file())

    # ---------------------------------------------------------------- modifying approved footage
    def test_modifying_approved_segment_requires_reopen_and_renewed_approval(self):
        self.produce_and_approve(self.p, 1)
        self.produce_and_approve(self.p, 2)
        _, ver = self.studio.segments.review_target(self.p, 1)
        self.assertBlocked(HumanConfirmationError, "MISSING", self.studio.segments.reopen_approved,
                           self.p, 1, ver["version_no"], ver["content_hash"], None, "x")
        self.owner_decides("reopen", self.p, 1, reason="change the opening shot")
        self.assertEqual(self.state(1), S.CHANGES_REQUESTED)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 3)
        self.generate(self.p, 1, reason="repair", params={"prompt": "new opening"})
        self.pass_qc(self.p, 1)
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 3)
        self.owner_decides("approve", self.p, 1)
        # SOP 12: segment 2's approval predates the new segment 1, so the boundary must be revalidated
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, self.p, 3)
        self.assertTrue(self.studio.segments.needs_revalidation(self.p, 2))
        self.owner_decides("approve", self.p, 2)
        self.generate(self.p, 3)
        decisions = [d["decision"] for d in self.studio.segments.history(self.p, 1)["decisions"]]
        self.assertEqual(decisions, ["approved", "reopened", "approved"])

    def test_reopen_many_and_revalidate_all_need_one_owner_code_each(self):
        import types
        from studio import cli
        from helpers import FakeTTY
        for i in (1, 2, 3):
            self.produce_and_approve(self.p, i)

        def owner_types_code(fn, args):
            shown = []
            import studio.human as H
            orig = H.confirm_in_terminal
            H.confirm_in_terminal = lambda subj, desc, **kw: orig(subj, desc, stdin=FakeTTY(), output_fn=shown.append,
                                                                 input_fn=lambda _p: [l for l in shown if "exactly:" in l][-1]
                                                                 .split("exactly:")[1].split()[0])
            try:
                fn(self.studio, args)
            finally:
                H.confirm_in_terminal = orig
            return shown
        with self.assertRaises(HumanConfirmationError):           # not an interactive terminal: nothing changes
            cli.cmd_reopen_many(self.studio, types.SimpleNamespace(project=self.p, segments=[1, 3], reason="x"))
        self.assertEqual((self.state(1), self.state(3)), (S.APPROVED, S.APPROVED))
        owner_types_code(cli.cmd_reopen_many, types.SimpleNamespace(project=self.p, segments=[3, 1], reason="fix"))
        self.assertEqual((self.state(1), self.state(2), self.state(3)), (S.CHANGES_REQUESTED, S.APPROVED, S.CHANGES_REQUESTED))
        self.generate(self.p, 1, reason="repair", params={"prompt": "new opening"})
        self.pass_qc(self.p, 1)
        self.owner_decides("approve", self.p, 1)
        self.assertTrue(self.studio.segments.needs_revalidation(self.p, 2))
        owner_types_code(cli.cmd_revalidate_all, types.SimpleNamespace(project=self.p))
        self.assertFalse(self.studio.segments.needs_revalidation(self.p, 2))
        self.generate(self.p, 3, reason="repair", params={"prompt": "new end"})

    def test_delegated_revalidation_needs_its_own_owner_message_and_keeps_the_footage(self):
        import json
        from studio import owner_chat
        from studio import chat_review as R
        for i in (1, 2):
            self.produce_and_approve(self.p, i)
        v2 = self.studio.segments.get(self.p, 2).approved_version
        self.owner_decides("reopen", self.p, 1)
        self.generate(self.p, 1, reason="repair", params={"prompt": "new opening"})
        self.pass_qc(self.p, 1)
        self.owner_decides("approve", self.p, 1)
        self.assertTrue(self.studio.segments.needs_revalidation(self.p, 2))
        e = owner_chat.append_entry(self.root, "approve the segments yourself")
        cfg = self.root / "config" / "owner_decisions.json"
        ds = json.loads(cfg.read_text(encoding="utf-8-sig")) if cfg.exists() else {"decisions": []}
        d = {"id": "OD-T", "topic": "segment_approval_delegation", "status": "active", "project": self.p,
             "chat_entry_id": e["id"]}
        ds["decisions"].append(d)
        cfg.write_text(json.dumps(ds), encoding="utf-8")
        self.assertBlocked(HumanConfirmationError, "NO_CHAT_ENTRY", R.revalidate_delegated, self.studio, self.p)
        d["revalidation_chat_entry_id"] = owner_chat.append_entry(self.root, "Let Claude re-approve")["id"]
        cfg.write_text(json.dumps(ds), encoding="utf-8")
        out = R.revalidate_delegated(self.studio, self.p)
        self.assertEqual([(x["segment"], x["version"]) for x in out["revalidated"]], [(2, v2)])
        self.assertFalse(self.studio.segments.needs_revalidation(self.p, 2))
        self.assertEqual(self.studio.conn.execute("SELECT channel FROM human_decisions ORDER BY id DESC LIMIT 1")
                         .fetchone()["channel"], "owner-delegated")

    def test_human_decision_log_is_append_only(self):
        self.produce_and_approve(self.p, 1)
        import sqlite3
        with self.assertRaises(sqlite3.DatabaseError):
            self.studio.conn.execute("DELETE FROM human_decisions")


if __name__ == "__main__":
    unittest.main()
