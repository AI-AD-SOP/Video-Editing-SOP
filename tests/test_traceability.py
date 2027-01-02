import unittest

from helpers import ROOT

from studio import traceability as T


class Traceability(unittest.TestCase):
    def test_requirements_register_is_complete_and_honest(self):
        """Every SOP section covered; any claim of enforcement points at tests that really exist."""
        problems = T.check(T.load())
        self.assertEqual(problems, [], "\n".join(problems))

    def test_enforced_claims_cannot_be_documentation_only(self):
        reg = T.load()
        fake = dict(reg["requirements"][0], id="X-1", status="enforced", tests=[])
        problems = T.check({"requirements": reg["requirements"] + [fake]})
        self.assertTrue(any("X-1" in p for p in problems))
        ghost = dict(reg["requirements"][0], id="X-2", status="validator_ready", tests=["test_nowhere.py::test_ghost"])
        problems = T.check({"requirements": reg["requirements"] + [ghost]})
        self.assertTrue(any("does not exist" in p for p in problems))

    def test_rendered_markdown_is_current(self):
        rendered = (ROOT / "docs" / "sop" / "REQUIREMENTS_TRACEABILITY.md").read_text(encoding="utf-8")
        self.assertEqual(rendered, T.render(T.load()), "run: python -m studio.traceability")


if __name__ == "__main__":
    unittest.main()
