import hashlib
import json
import unittest

from helpers import ROOT, StudioTestCase

from studio import sop
from studio.sop import SopIntegrityError

OFFICIAL_SHA256 = "e779f955eb0eb0f7f101a2099009e9e3231f172f29ea91aa3a25e569f990482d"


class OfficialSop(unittest.TestCase):
    """Checks the REAL repository SOP (read-only)."""

    def test_official_sop_is_discoverable_and_unchanged(self):
        active = sop.verify_active(ROOT)
        self.assertEqual(active["version"], "2.0")
        self.assertEqual(active["sha256"], OFFICIAL_SHA256)
        self.assertTrue((ROOT / active["path"]).is_file())
        self.assertTrue(active["adopted"])

    def test_no_conflicting_sop_copies(self):
        registered = json.loads((ROOT / "config" / "sop.json").read_text(encoding="utf-8"))["active"]["path"]
        files = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "sop").iterdir() if p.is_file())
        self.assertEqual(files, sorted([registered, "sop/README.md"]))


class SopIntegrity(StudioTestCase):
    def test_changed_sop_is_detected(self):
        (self.root / "sop" / "test-sop.pdf").write_bytes(b"edited")
        self.assertBlocked(SopIntegrityError, "SOP_CHANGED", sop.verify_active, self.root)

    def test_missing_sop_is_detected(self):
        (self.root / "sop" / "test-sop.pdf").unlink()
        self.assertBlocked(SopIntegrityError, "SOP_MISSING", sop.verify_active, self.root)

    def test_unadopted_or_unregistered_sop_blocks(self):
        reg = json.loads((self.root / "config" / "sop.json").read_text(encoding="utf-8"))
        reg["active"]["adopted"] = False
        (self.root / "config" / "sop.json").write_text(json.dumps(reg), encoding="utf-8")
        self.assertBlocked(SopIntegrityError, "SOP_NOT_ADOPTED", sop.verify_active, self.root)
        (self.root / "config" / "sop.json").unlink()
        self.assertBlocked(SopIntegrityError, "SOP_UNREGISTERED", sop.verify_active, self.root)

    def test_generation_blocked_when_sop_changed(self):
        self.enable_budget()
        p = self.new_project("demo", 1)
        (self.root / "sop" / "test-sop.pdf").write_bytes(b"tampered")
        self.assertBlocked(SopIntegrityError, "SOP_CHANGED", self.generate, p, 1)
        self.assertEqual(self.tx_count(), 0, "no credits may be reserved")

    def test_hash_helper_matches_hashlib(self):
        data = (self.root / "sop" / "test-sop.pdf").read_bytes()
        self.assertEqual(sop._sha256(self.root / "sop" / "test-sop.pdf"), hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    unittest.main()
