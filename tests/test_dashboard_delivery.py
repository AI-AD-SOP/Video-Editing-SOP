"""Phase 12 dashboard tests: final review, browser final approval, export download, production control, observation
acceptance and delivery media routes, over real HTTP on 127.0.0.1 with isolated synthetic studios. Owner actions are
simulated only here (synthetic owner session). No network beyond loopback, no credits, no models."""

import json
import uuid

from test_dashboard import Client, DashboardBase
from test_delivery import Base as DeliveryBase
from studio.dashboard import tasks as T
from studio.delivery import assemble as A


class FinalReview(DeliveryBase, DashboardBase):
    def setUp(self):
        DeliveryBase.setUp(self)
        self.start_server()

    def tearDown(self):
        DashboardBase.tearDown(self)

    def draft(self):
        self.all_approved()
        return self.assemble(make_previews=True)

    def test_final_view_and_production_control(self):
        self.produce(1)
        c = self.signed_in()
        st, f = c.get(f"/api/projects/{self.p}/final")
        self.assertEqual(st, 200, f)
        self.assertEqual(f["production"]["state"], "stopped")
        self.assertFalse(f["timeline"]["ready"])
        st, out = c.post(f"/api/projects/{self.p}/production", {"state": "running"})
        self.assertEqual(out["outcome"], "ok", out)
        self.assertEqual(out["state"], "running")
        st, out = c.post(f"/api/projects/{self.p}/production", {"state": "bogus"})
        self.assertEqual(out["outcome"], "refused:BAD_STATE")

    def test_browser_final_approval_export_and_download(self):
        asm = self.draft()
        self.assertEqual(asm["state"], "ready_for_owner_review", asm["qc"]["blocking"])
        c = self.signed_in()
        f = c.get(f"/api/projects/{self.p}/final")[1]
        a = f["assemblies"][0]
        st, h, body = c.req("GET", a["media"], headers={"Range": "bytes=0-99"})
        self.assertEqual((st, len(body)), (206, 100))
        self.assertTrue(a["previews"])
        self.assertEqual(c.req("GET", a["previews"][0]["media"])[0], 200)
        pkg = a["package"]
        url = f"/api/projects/{self.p}/final/{asm['uid']}/approve"
        self.assertEqual(c.post(url, {"displayed_subject": "final-approve:old", "attest": {}})[1]["outcome"],
                         "refused:STALE_PAGE")
        self.assertEqual(c.post(url, {"displayed_subject": pkg["subject"], "attest": {}})[1]["outcome"],
                         "refused:CHECKS_NOT_CONFIRMED")
        key = uuid.uuid4().hex
        att = {x["check"]: True for x in pkg["attest"]}
        ok = c.post(url, {"displayed_subject": pkg["subject"], "attest": att, "action_key": key})[1]
        self.assertEqual(ok["outcome"], "ok", ok)
        self.assertTrue(c.post(url, {"displayed_subject": pkg["subject"], "attest": att, "action_key": key})[1]["replayed"])
        n = self.studio.conn.execute("SELECT COUNT(*) n FROM final_decisions WHERE decision='approved'").fetchone()["n"]
        self.assertEqual(n, 1)
        ex = c.post(f"/api/projects/{self.p}/final/{asm['uid']}/export")[1]
        self.assertEqual(ex["outcome"], "ok", ex)
        f = c.get(f"/api/projects/{self.p}/final")[1]
        st, h, body = c.req("GET", f["exports"][0]["media"])
        self.assertEqual(st, 200)
        self.assertIn("attachment", h["Content-Disposition"])
        from studio.inspection import media
        self.assertEqual(media.sha256(self.root / ex["file_ref"]), A.get(self.studio, asm["uid"])["output_sha256"])

    def test_view_only_cannot_approve_export_or_start_production(self):
        asm = self.draft()
        self.state.owner = False
        c = Client(self.port)
        c.launch(f"http://127.0.0.1:{self.port}/launch?t={self.state.new_launch_token()}")
        pkg = c.get(f"/api/projects/{self.p}/final")[1]["assemblies"][0]["package"]
        for path, body in ((f"/api/projects/{self.p}/final/{asm['uid']}/approve", {"displayed_subject": pkg["subject"]}),
                           (f"/api/projects/{self.p}/final/{asm['uid']}/export", {}),
                           (f"/api/projects/{self.p}/production", {"state": "running"}),
                           (f"/api/projects/{self.p}/assemble", {"kind": "assemble"})):
            self.assertEqual(c.post(path, body)[1]["outcome"], "refused:VIEW_ONLY", path)
        self.assertEqual(A.get(self.studio, asm["uid"])["state"], "ready_for_owner_review")

    def test_delivery_media_routes_refuse_unregistered_paths(self):
        asm = self.draft()
        c = self.signed_in()
        for path in (f"/media/assembly/{self.p}/ASM-999999", f"/media/assembly/{self.p}/..%2F..%2Fstate",
                     f"/media/join/{self.p}/{asm['uid']}/..%2F..%2Fdraft.mp4", f"/media/export/{self.p}/EXP-000001",
                     f"/media/export/{self.p}/../../secrets", f"/media/assembly/other-project/{asm['uid']}"):
            self.assertIn(c.get(path)[0], (400, 404), path)
        self.assertEqual(c.post(f"/api/projects/{self.p}/final/{asm['uid']}/approve", {}, origin="http://evil.example")[0],
                         403)

    def test_assemble_endpoint_queues_local_task_once(self):
        self.all_approved()
        c = self.signed_in()
        r1 = c.post(f"/api/projects/{self.p}/assemble", {"kind": "assemble"})[1]
        r2 = c.post(f"/api/projects/{self.p}/assemble", {"kind": "assemble"})[1]
        self.assertEqual(r1["task"], r2["task"])
        self.assertTrue(r2["duplicate"])
        self.assertEqual(T.get(self.studio, r1["task"])["executor"], "worker")
        self.assertEqual(c.post(f"/api/projects/{self.p}/assemble", {"kind": "generate_segment"})[0], 400)

    def test_accept_recorded_observation_in_browser(self):
        from helpers import observe_and_accept
        self.produce(1)
        observe_and_accept(self, self.p, 1, accept=False)
        c = self.signed_in()
        o = c.get(f"/api/projects/{self.p}/segments/1")[1]["observation"]
        self.assertTrue(o["recorded"] and not o["accepted"])
        url = f"/api/projects/{self.p}/segments/1/accept-observation"
        self.assertEqual(c.post(url, {"displayed_subject": "old"})[1]["outcome"], "refused:STALE_PAGE")
        r = c.post(url, {"displayed_subject": o["subject"]})[1]
        self.assertEqual(r["outcome"], "ok", r)
        self.assertTrue(c.get(f"/api/projects/{self.p}/segments/1")[1]["observation"]["accepted"])
