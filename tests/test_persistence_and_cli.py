import ast
import os
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import ROOT, StudioTestCase

from studio import segments as S
from studio.errors import BudgetBlocked, GateBlocked


class Persistence(StudioTestCase):
    def test_state_survives_restart(self):
        self.enable_budget()
        p = self.new_project("demo", 2)
        self.produce_and_approve(p, 1)
        self.restart()  # like closing Claude Code / rebooting
        self.assertEqual(self.studio.segments.get(p, 1).state, S.APPROVED)
        self.assertTrue(self.studio.segments.approval_status(p, 1)[0])
        self.generate(p, 2)
        self.assertEqual(self.tx_count(), 2)

    def test_locks_survive_restart(self):
        self.enable_budget()
        p = self.new_project("demo", 2)
        self.generate(p, 1)
        self.pass_qc(p, 1)
        self.restart()
        self.assertBlocked(GateBlocked, "PREVIOUS_NOT_APPROVED", self.generate, p, 2)

    def test_pending_reservation_survives_restart(self):
        self.enable_budget(max_credits_per_project=15)
        self.studio.budget.reserve(project="demo", segment_index=1, target_version=1, provider="simulated",
                                   model="m", params={"a": 1}, estimated_cost=10)
        self.restart()
        self.assertEqual(self.studio.budget.summary()["pending_count"], 1)
        self.assertBlocked(BudgetBlocked, "OVER_PROJECT_LIMIT", self.studio.budget.reserve, project="demo",
                           segment_index=2, target_version=1, provider="simulated", model="m", params={"a": 2},
                           estimated_cost=6)

    def test_budget_authorization_survives_restart(self):
        self.enable_budget()
        self.restart()
        r = self.studio.budget.reserve(project="demo", segment_index=1, target_version=1, provider="simulated",
                                       model="m", params={}, estimated_cost=1)
        self.assertIsNotNone(r.id)

    def test_backup(self):
        dest = self.studio.backup()
        self.assertTrue(Path(dest).is_file())


class CommandLine(StudioTestCase):
    def run_cli(self, *args):
        env = dict(os.environ, STUDIO_HOME=str(self.root), PYTHONPATH=str(ROOT / "tools"))
        return subprocess.run([sys.executable, "-m", "studio", *args], env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60)

    def test_owner_commands_refuse_non_interactive_use(self):
        """This is how Claude's command tool runs: no interactive terminal -> refused."""
        self.enable_budget()
        p = self.new_project("demo", 2)
        self.generate(p, 1)
        self.pass_qc(p, 1)
        self.studio.close()
        r = self.run_cli("approve", "demo", "1")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT_INTERACTIVE", r.stderr)
        self.studio = self.open_studio()
        self.assertEqual(self.studio.segments.get(p, 1).state, S.AWAITING_APPROVAL)

    def test_budget_authorize_refuses_non_interactive_use(self):
        self.write_budget(dict(json_safe(), paid_generation_enabled=True, max_credits_per_request=5))
        r = self.run_cli("budget", "authorize")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT_INTERACTIVE", r.stderr)

    def test_status_and_budget_show(self):
        r = self.run_cli("budget", "show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("DISABLED", r.stdout)
        self.assertEqual(self.run_cli("status").returncode, 0)


def json_safe():
    from helpers import SAFE_BUDGET
    return dict(SAFE_BUDGET)


class EntryPoints(unittest.TestCase):
    """Static checks that keep the guards as the only route to paid APIs."""

    NETWORK_MODULES = {"urllib", "http", "socket", "requests", "httpx", "aiohttp", "urllib3"}
    PURE_PARSING = {"urllib.parse"}  # string parsing only; opens no connection (reviewed Phase 5)
    # Phase 8 (reviewed, owner informed): the ONLY network module is tools/studio/revana/transport.py (HTTPS, host allow-lists,
    # no credentials to non-provider hosts, no redirects on authenticated calls).
    # Phase 11 (reviewed, owner informed): the local dashboard server listens on 127.0.0.1 only (no outbound calls).
    ALLOWED_NETWORK_FILES = {"tools/studio/revana/transport.py", "tools/studio/dashboard/server.py"}

    def test_no_unreviewed_network_code_in_tools(self):
        offenders = []
        for path in (ROOT / "tools").rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                for n in names:
                    if n in self.PURE_PARSING:
                        continue
                    if n.split(".")[0] in self.NETWORK_MODULES and path.relative_to(ROOT).as_posix() not in self.ALLOWED_NETWORK_FILES:
                        offenders.append(f"{path.relative_to(ROOT)} imports {n}")
        self.assertEqual(offenders, [])

    def test_providers_do_not_override_submit(self):
        from studio import providers
        for obj in vars(providers).values():
            if isinstance(obj, type) and issubclass(obj, providers.GenerationProvider):
                if obj is not providers.GenerationProvider:
                    self.assertNotIn("submit", vars(obj), f"{obj.__name__} must not override submit()")

    def test_shipped_state_is_safe(self):
        import json
        cfg = json.loads((ROOT / "config" / "budget.json").read_text(encoding="utf-8"))
        self.assertFalse(cfg["paid_generation_enabled"])
        if not (ROOT / ".env.example").is_file():
            self.skipTest("the shared GitHub copy ships without any .env file")
        example = (ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertIn("ALLOW_PAID_REQUESTS=false", example)


if __name__ == "__main__":
    unittest.main()
