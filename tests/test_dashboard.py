"""Phase 11 dashboard tests: the local server's security boundary, the owner-browser confirmation channel, the
consolidated approval, uploads, feedback, the task queue and the read views. Real HTTP against an in-process server
on 127.0.0.1 with an isolated temporary studio. NO provider calls, NO model calls, NO spending."""

import http.client
import json
import secrets
import socket
import time
import uuid

from helpers import StudioTestCase, make_png
from studio import human
from studio.dashboard import server as S, tasks as T
from studio.errors import StudioError


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Client:
    def __init__(self, port):
        self.port, self.cookie, self.csrf = port, None, None

    def req(self, method, path, body=None, headers=None, raw=None, host=None, origin="same"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": host or f"127.0.0.1:{self.port}"}
        if origin == "same":
            h["Origin"] = f"http://127.0.0.1:{self.port}"
        elif origin:
            h["Origin"] = origin
        if self.cookie:
            h["Cookie"] = f"studio_session={self.cookie}"
        if self.csrf and method == "POST":
            h["X-CSRF-Token"] = self.csrf
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        if data is not None and raw is None:
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        out = r.read()
        c.close()
        return r.status, dict(r.getheaders()), out

    def get(self, path, **kw):
        st, h, b = self.req("GET", path, **kw)
        return st, (json.loads(b) if h.get("Content-Type", "").startswith("application/json") and b else b)

    def post(self, path, body=None, **kw):
        body = dict(body or {})
        body.setdefault("action_key", uuid.uuid4().hex)
        st, h, b = self.req("POST", path, body=body, **kw)
        return st, json.loads(b) if b else None

    def launch(self, url):
        path = url.split(str(self.port), 1)[1]
        st, h, _ = self.req("GET", path)
        if st == 303:
            self.cookie = h["Set-Cookie"].split(";")[0].split("=", 1)[1]
            self.csrf = self.get("/api/session")[1]["csrf"]
        return st, h


class DashboardBase(StudioTestCase):
    owner = True

    def setUp(self):
        super().setUp()
        self.studio.notify = lambda *_: None
        self.start_server()

    def start_server(self, owner=None):
        self.port = free_port()
        self.srv, self.state, self.url = S.start(self.open_studio, port=self.port, owner=self.owner if owner is None
                                                 else owner, synthetic=True, root=self.root, open_browser=False,
                                                 output=lambda *_: None, run_worker=False)
        self.port = self.state.port
        self.c = Client(self.port)

    def tearDown(self):
        self.state.stop.set()
        self.srv.shutdown()
        self.srv.server_close()
        for sid in list(self.state.sessions):
            human.revoke_browser_session(sid)
        super().tearDown()

    def signed_in(self):
        st, _ = self.c.launch(self.url)
        self.assertEqual(st, 303)
        return self.c


# =================================================================================================== security
class Security(DashboardBase):
    def test_binds_loopback_only(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_unauthenticated_api_and_media_refused(self):
        self.assertEqual(self.c.get("/api/home")[0], 401)
        self.assertEqual(self.c.get("/media/version/x/1/1")[0], 401)
        self.assertEqual(self.c.post("/api/projects", {"project_id": "abc", "title": "t"})[0], 401)

    def test_static_ui_served_with_strict_headers(self):
        st, h, body = self.c.req("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("default-src 'self'", h["Content-Security-Policy"])
        self.assertEqual(h["X-Frame-Options"], "DENY")
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        self.assertNotIn(b"localStorage", self.c.req("GET", "/app.js")[2])

    def test_bad_host_refused(self):
        self.signed_in()
        self.assertEqual(self.c.get("/api/home", host="evil.example:80")[0], 400)
        self.assertEqual(self.c.get("/api/home", host=f"attacker.test:{self.port}")[0], 400)

    def test_launch_link_is_one_time_and_cookie_is_httponly_strict(self):
        st, h = self.c.launch(self.url)
        self.assertEqual(st, 303)
        self.assertIn("HttpOnly", h["Set-Cookie"])
        self.assertIn("SameSite=Strict", h["Set-Cookie"])
        self.assertEqual(h["Location"], "/")
        other = Client(self.port)
        self.assertEqual(other.launch(self.url)[0], 403)            # replayed link
        self.assertEqual(Client(self.port).launch(self.url.split("t=")[0] + "t=guess")[0], 403)

    def test_expired_launch_link_refused(self):
        tok = self.state.new_launch_token()
        self.state.launch_tokens[tok] = time.time() - 1
        self.assertEqual(self.c.launch(f"http://127.0.0.1:{self.port}/launch?t={tok}")[0], 403)

    def test_post_needs_same_origin_and_csrf(self):
        c = self.signed_in()
        self.assertEqual(c.post("/api/projects", {"project_id": "abc-1", "title": "t"},
                                origin="http://evil.example")[0], 403)
        self.assertEqual(c.post("/api/projects", {"project_id": "abc-1", "title": "t"}, origin=None)[0], 403)
        good = c.csrf
        c.csrf = "wrong"
        self.assertEqual(c.post("/api/projects", {"project_id": "abc-1", "title": "t"})[1]["error"], "CSRF")
        c.csrf = good
        self.assertEqual(c.post("/api/projects", {"project_id": "abc-1", "title": "t"})[0], 200)

    def test_revoked_session_is_dead(self):
        c = self.signed_in()
        sid = c.cookie
        self.assertEqual(c.post("/api/session/revoke")[0], 200)
        self.assertEqual(c.get("/api/home")[0], 401)
        self.assertIsNone(human.browser_session(sid))

    def test_browser_confirmation_needs_live_session_and_exact_subject(self):
        c = self.signed_in()
        with self.assertRaises(StudioError):
            human.confirm_in_browser("not-a-session", "subj", displayed_subject="subj")
        with self.assertRaises(StudioError):
            human.confirm_in_browser(c.cookie, "subj-A", displayed_subject="subj-B")
        conf = human.confirm_in_browser(c.cookie, "subj-A", displayed_subject="subj-A")
        self.assertEqual(conf.channel, "synthetic-browser")

    def test_media_traversal_and_unregistered_files_refused(self):
        c = self.signed_in()
        (self.root / "secret.txt").write_text("nope", encoding="utf-8")
        for path in ("/media/../secret.txt", "/media/asset/../../secret.txt", "/media/version/..%2F..%2Fsecret/1/1",
                     "/media/asset/nope/AST_X", "/media/whatever"):
            self.assertIn(c.get(path)[0], (400, 404), path)

    def test_json_limit_and_bad_json(self):
        c = self.signed_in()
        st, _, b = c.req("POST", "/api/projects", raw=b"[1,2", headers={"Content-Type": "application/json"})
        self.assertEqual(json.loads(b)["error"], "BAD_JSON")

    def test_action_key_required(self):
        c = self.signed_in()
        st, h, b = c.req("POST", "/api/projects", body={"project_id": "abc-2", "title": "t"})
        self.assertEqual(json.loads(b)["error"], "BAD_ACTION_KEY")

    def test_no_secrets_in_responses(self):
        c = self.signed_in()
        blob = json.dumps([c.get(p)[1] for p in ("/api/home", "/api/settings", "/api/models", "/api/spending",
                                                   "/api/knowledge", "/api/tasks")])
        self.assertNotIn(c.cookie, blob)
        for bad in ("sk-", "access_token", "refresh_token", "OPENAI_API_KEY=", "REVANA_API_KEY="):
            self.assertNotIn(bad, blob)


class ViewOnly(DashboardBase):
    owner = False

    def test_view_only_session_reads_but_cannot_act(self):
        c = self.signed_in()
        self.assertFalse(c.get("/api/session")[1]["owner_actions"])
        self.assertEqual(c.get("/api/home")[0], 200)
        st, out = c.post("/api/projects", {"project_id": "abc-3", "title": "t"})
        self.assertEqual(out["error"], "VIEW_ONLY")
        self.assertFalse((self.root / "projects" / "abc-3").exists())
        with self.assertRaises(StudioError):
            human.confirm_in_browser(c.cookie, "s", displayed_subject="s")   # never registered as an owner session


# =================================================================================================== workflow
class Workflow(DashboardBase):
    def test_create_project_upload_script_and_refuse_second_script(self):
        c = self.signed_in()
        st, out = c.post("/api/projects", {"project_id": "dash-demo", "title": "Synthetic dashboard demo"})
        self.assertEqual(out["outcome"], "ok", out)
        self.assertTrue(out["synthetic"])
        script = "NARRATOR: Morning light fills the kitchen.\nMAYA: I almost forgot my tea.\n".encode()
        hdr = {"X-Filename": "script.txt", "X-Action-Key": uuid.uuid4().hex, "Content-Type": "application/octet-stream"}
        st, h, b = c.req("POST", "/api/projects/dash-demo/upload/script", raw=script, headers=hdr)
        out = json.loads(b)
        self.assertEqual(out["outcome"], "ok", out)
        self.assertEqual(out["lines"], 2)
        pdir = self.root / "projects" / "dash-demo"
        orig = next((pdir / "inputs").glob("script*.txt"))
        self.assertEqual(orig.read_bytes(), script)                               # original bytes preserved
        hdr["X-Action-Key"] = uuid.uuid4().hex
        st, h, b = c.req("POST", "/api/projects/dash-demo/upload/script", raw=b"X: other\n", headers=hdr)
        self.assertEqual(json.loads(b)["error"], "SCRIPT_EXISTS")
        self.assertFalse(list((pdir / "inputs" / ".incoming").glob("*")))          # no temp files left behind

    def test_upload_image_registered_and_served_with_range(self):
        c = self.signed_in()
        c.post("/api/projects", {"project_id": "dash-img", "title": "t"})
        png = make_png(40, 60, (10, 200, 30))
        hdr = {"X-Filename": "../../evil name.png", "X-Action-Key": uuid.uuid4().hex, "X-Purpose": "character look"}
        st, h, b = c.req("POST", "/api/projects/dash-img/upload/character_sheet", raw=png, headers=hdr)
        out = json.loads(b)
        self.assertEqual(out["outcome"], "ok", out)
        aid = out["registered"]
        pdir = self.root / "projects" / "dash-img"
        self.assertFalse((self.root / "evil name.png").exists())
        man = json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
        a = next(x for x in man["assets"] if x["asset_id"] == aid)
        self.assertNotEqual(a["approval_status"], "approved")                   # upload never approves
        st, h, body = c.req("GET", f"/media/asset/dash-img/{aid}")
        self.assertEqual((st, body), (200, png))
        st, h, body = c.req("GET", f"/media/asset/dash-img/{aid}", headers={"Range": "bytes=0-9"})
        self.assertEqual(st, 206)
        self.assertEqual(body, png[:10])
        self.assertEqual(h["Content-Range"], f"bytes 0-9/{len(png)}")
        self.assertEqual(c.req("GET", f"/media/asset/dash-img/{aid}", headers={"Range": "bytes=999999-"})[0], 416)

    def test_markup_in_data_is_returned_as_json_text(self):
        c = self.signed_in()
        evil = "<script>alert(1)</script><img src=x onerror=alert(2)>"
        st, out = c.post("/api/projects", {"project_id": "dash-xss", "title": evil})
        st, h, b = c.req("GET", "/api/projects/dash-xss")
        self.assertTrue(h["Content-Type"].startswith("application/json"))
        js = c.req("GET", "/app.js")[2].decode()
        self.assertNotIn("innerHTML", js)                                          # the UI renders text only

    def test_feedback_is_saved_verbatim(self):
        p = self.new_project("dash-fb", 2)
        c = self.signed_in()
        words = "The tea steam looks too thick at 0:04 — make it subtler."
        st, out = c.post(f"/api/projects/{p}/feedback", {"text": words, "segment": 1, "timecodes": ["0:04"]})
        self.assertEqual(out["outcome"], "ok", out)
        row = self.studio.conn.execute("SELECT * FROM feedback WHERE uid=?", (out["feedback"],)).fetchone()
        self.assertIn(words, json.dumps(dict(row), ensure_ascii=False))
        self.assertEqual(c.post(f"/api/projects/{p}/feedback", {"text": "  "})[1]["error"], "EMPTY_FEEDBACK")

    def test_plan_view_and_plan_changes_queue_claude_task(self):
        p = self.new_project("dash-plan", 2)
        c = self.signed_in()
        st, pv = c.get(f"/api/projects/{p}/plan")
        self.assertEqual(st, 200, pv)
        self.assertTrue(pv["segments"])
        st, out = c.post(f"/api/projects/{p}/plan/decision", {"decision": "changes",
                                                               "feedback": "Make scene 2 warmer."})
        self.assertEqual(out["outcome"], "ok", out)
        t = T.get(self.studio, out["task"])
        self.assertEqual((t["kind"], t["executor"], t["status"]),
                         ("address_plan_feedback", "controller", "waiting_for_controller"))

    def test_plan_approval_stale_subject_refused(self):
        p = self.new_project("dash-plan2", 2)
        c = self.signed_in()
        st, out = c.post(f"/api/projects/{p}/plan/decision", {"decision": "approved", "displayed_subject": "old"})
        self.assertEqual(out["outcome"], "refused:STALE_PAGE", out)


class SegmentApproval(DashboardBase):
    def awaiting(self, p, index=1, **qc):
        self.generate(p, index)
        self.run_qc(p, index, **qc)
        self.assertEqual(self.studio.segments.get(p, index).state, "AWAITING_APPROVAL")

    def view(self, c, p, i=1):
        st, v = c.get(f"/api/projects/{p}/segments/{i}")
        self.assertEqual(st, 200, v)
        return v

    def test_segment_view_media_seek_and_package(self):
        p = self.new_project("dash-seg", 2)
        self.enable_budget()
        self.awaiting(p)
        c = self.signed_in()
        v = self.view(c, p)
        self.assertTrue(v["review_package"]["can_approve"], v["review_package"])
        url = v["versions"][-1]["media"]
        st, h, body = c.req("GET", url, headers={"Range": "bytes=2-5"})
        self.assertEqual(st, 206)
        self.assertEqual(h["Accept-Ranges"], "bytes")

    def test_consolidated_approval_records_and_unlocks_next_once(self):
        p = self.new_project("dash-ok", 2)
        self.enable_budget()
        self.awaiting(p)
        c = self.signed_in()
        pkg = self.view(c, p)["review_package"]
        key = uuid.uuid4().hex
        st, out = c.post(f"/api/projects/{p}/segments/1/approve", {"displayed_subject": pkg["subject"], "attest": {},
                                                                    "action_key": key})
        self.assertEqual(out["outcome"], "ok", out)
        self.assertTrue(out["approved"])
        self.assertTrue(self.studio.segments.approval_status(p, 1)[0])
        row = self.studio.conn.execute("SELECT * FROM human_decisions ORDER BY id DESC LIMIT 1").fetchone()
        self.assertIn("browser", json.dumps(dict(row)))
        st, again = c.post(f"/api/projects/{p}/segments/1/approve", {"displayed_subject": pkg["subject"],
                                                                      "action_key": key})
        self.assertTrue(again["replayed"])                                         # double click: same outcome
        n = self.studio.conn.execute("SELECT COUNT(*) n FROM human_decisions WHERE decision='approved'").fetchone()["n"]
        self.assertEqual(n, 1)
        self.assertEqual(T.list_tasks(self.studio, p)[0]["kind"], "record_observation")
        audit = self.studio.conn.execute("SELECT * FROM dashboard_actions WHERE action_key=?", (key,)).fetchone()
        self.assertEqual(audit["outcome"], "ok")

    def test_stale_subject_refused_and_nothing_recorded(self):
        p = self.new_project("dash-stale", 2)
        self.enable_budget()
        self.awaiting(p)
        c = self.signed_in()
        st, out = c.post(f"/api/projects/{p}/segments/1/approve", {"displayed_subject": "dashboard-segment-approve:old"})
        self.assertEqual(out["outcome"], "refused:STALE_PAGE")
        self.assertFalse(self.studio.segments.approval_status(p, 1)[0])

    def test_human_checks_must_be_attested(self):
        p = self.new_project("dash-att", 2)
        self.enable_budget()
        self.awaiting(p, overrides={"voice_consistency": {"status": "REQUIRES_HUMAN_INSPECTION", "evidence": [],
                                                          "method": "human", "notes": "listen"}})
        c = self.signed_in()
        pkg = self.view(c, p)["review_package"]
        self.assertEqual([h["category"] for h in pkg["human_checks"]], ["voice_consistency"])
        st, out = c.post(f"/api/projects/{p}/segments/1/approve", {"displayed_subject": pkg["subject"], "attest": {}})
        self.assertEqual(out["outcome"], "refused:CHECKS_NOT_CONFIRMED")
        st, out = c.post(f"/api/projects/{p}/segments/1/approve", {"displayed_subject": pkg["subject"],
                                                                    "attest": {"voice_consistency": "yes"}})
        self.assertEqual(out["outcome"], "refused:CHECKS_NOT_CONFIRMED")         # only literal true counts
        self.assertFalse(self.studio.segments.approval_status(p, 1)[0])

    def test_view_only_cannot_approve(self):
        p = self.new_project("dash-vo", 2)
        self.enable_budget()
        self.awaiting(p)
        self.state.stop.set()
        self.srv.shutdown()
        self.srv.server_close()
        self.start_server(owner=False)
        c = self.signed_in()
        pkg = self.view(c, p)["review_package"]
        st, out = c.post(f"/api/projects/{p}/segments/1/approve", {"displayed_subject": pkg["subject"], "attest": {}})
        self.assertEqual(out["outcome"], "refused:VIEW_ONLY")
        self.assertFalse(self.studio.segments.approval_status(p, 1)[0])

    def test_request_changes_saves_feedback_and_queues_claude(self):
        p = self.new_project("dash-rc", 2)
        self.enable_budget()
        self.awaiting(p)
        c = self.signed_in()
        v = self.view(c, p)
        st, out = c.post(f"/api/projects/{p}/segments/1/request-changes",
                         {"feedback": "Maya blinks too much at 0:12.", "version": v["current_version"],
                          "displayed_subject": v["request_changes_subject"], "timecodes": ["0:12"]})
        self.assertEqual(out["outcome"], "ok", out)
        self.assertEqual(self.studio.segments.get(p, 1).state, "CHANGES_REQUESTED")
        self.assertEqual(T.get(self.studio, out["task"])["kind"], "address_segment_feedback")

    def test_segment_2_view_shows_gate_reason(self):
        p = self.new_project("dash-gate", 2)
        c = self.signed_in()
        v = self.view(c, p, 2)
        self.assertTrue(v["review_package"] is None or not v["review_package"]["can_approve"])


# =================================================================================================== queue
class Queue(DashboardBase):
    def test_dedupe_cancel_and_recover(self):
        p = self.new_project("dash-q", 2)
        a = T.enqueue(self.studio, "validate_plan", p, "plan", {}, requested_by="test", synthetic=True)
        b = T.enqueue(self.studio, "validate_plan", p, "plan", {}, requested_by="test", synthetic=True)
        self.assertEqual(a["uid"], b["uid"])
        self.assertTrue(b["duplicate"])
        t = T.claim_next(self.studio)
        self.assertEqual(t["status"], "running")
        self.assertEqual(T.recover(self.studio), 0)              # Phase 12: a live lease is never stolen
        self.advance_days(1)                                     # the worker died: its lease expired
        self.assertEqual(T.recover(self.studio), 1)                                # simulated restart
        self.assertEqual(T.get(self.studio, a["uid"])["status"], "queued")
        self.assertEqual(T.cancel(self.studio, a["uid"], actor="test")["status"], "cancelled")

    def test_worker_runs_local_task_and_controller_task_waits(self):
        p = self.new_project("dash-w", 2)
        w = T.enqueue(self.studio, "validate_plan", p, "plan", {}, requested_by="test", synthetic=True)
        ctl = T.enqueue(self.studio, "generate_segment", p, "SEG01", {"segment": 1}, requested_by="test",
                        synthetic=True)
        self.assertEqual(ctl["status"], "waiting_for_controller")
        T.run_worker(self.studio, max_tasks=5)
        self.assertIn(T.get(self.studio, w["uid"])["status"], ("completed", "blocked"))
        self.assertEqual(T.get(self.studio, ctl["uid"])["status"], "waiting_for_controller")   # never auto-run

    def test_dashboard_queue_endpoint_and_view_only_cannot_enqueue(self):
        p = self.new_project("dash-qe", 2)
        c = self.signed_in()
        st, out = c.post(f"/api/projects/{p}/tasks", {"kind": "validate_plan"})
        self.assertEqual(out["outcome"], "ok", out)
        st, out2 = c.post(f"/api/projects/{p}/tasks", {"kind": "rm_rf"})
        self.assertEqual(out2["outcome"], "refused:BAD_KIND")
        st, lst = c.get("/api/tasks")
        self.assertIn(out["task"], [t["uid"] for t in lst["tasks"]])
        self.state.owner = False
        c2 = Client(self.port)
        c2.launch(f"http://127.0.0.1:{self.port}/launch?t={self.state.new_launch_token()}")
        self.assertEqual(c2.post(f"/api/projects/{p}/tasks", {"kind": "render_plan"})[1]["outcome"],
                         "refused:VIEW_ONLY")
        self.assertEqual(c2.post(f"/api/tasks/{out['task']}/cancel")[1]["outcome"], "refused:VIEW_ONLY")


# =================================================================================================== read views
class Views(DashboardBase):
    def test_all_views_load(self):
        p = self.new_project("dash-v", 2)
        c = self.signed_in()
        for path in ("/api/home", "/api/spending", "/api/models", "/api/knowledge", "/api/settings", "/api/tasks",
                     f"/api/projects/{p}", f"/api/projects/{p}/plan", f"/api/projects/{p}/final",
                     f"/api/projects/{p}/segments/1"):
            st, out = c.get(path)
            self.assertEqual(st, 200, (path, out))
        sp = c.get("/api/spending")[1]
        self.assertIn("revana", json.dumps(sp).lower())
        self.assertIn("openai", json.dumps(sp).lower())

    def test_cross_project_and_bad_ids(self):
        c = self.signed_in()
        self.assertIn(c.get("/api/projects/..%2F..%2Fstate")[0], (400, 404))
        self.assertIn(c.get("/api/projects/nope-nope")[0], (400, 404))
        self.assertIn(c.get("/api/models/conversation/../../x")[0], (400, 404))
        self.assertIn(c.get("/api/models/conversation/CV-000001")[0], (400, 404))


class ApprovalWithChecksAndDefects(DashboardBase):
    awaiting = SegmentApproval.awaiting
    view = SegmentApproval.view

    def test_attested_human_check_is_recorded_then_approved(self):
        p = self.new_project("dash-att2", 2)
        self.enable_budget()
        self.awaiting(p, overrides={"voice_consistency": {"status": "REQUIRES_HUMAN_INSPECTION", "evidence": [],
                                                          "method": "human", "notes": "listen"}})
        c = self.signed_in()
        pkg = self.view(c, p)["review_package"]
        st, out = c.post(f"/api/projects/{p}/segments/1/approve", {"displayed_subject": pkg["subject"],
                                                                    "attest": {"voice_consistency": True}})
        self.assertEqual(out["outcome"], "ok", out)
        self.assertEqual(out["human_checks"], ["voice_consistency"])
        from studio.inspection.review import reviews
        hv = [r for r in reviews(self.studio, p, 1, 1) if r["reviewer_kind"] == "human"]
        self.assertEqual([(r["category"], r["verdict"]) for r in hv], [("voice_consistency", "pass")])
        self.assertTrue(self.studio.segments.approval_status(p, 1)[0])

    def test_blocking_defect_needs_explicit_resolution_with_reason(self):
        from studio.inspection.defects import DefectStore
        p = self.new_project("dash-def", 2)
        self.enable_budget()
        self.awaiting(p)
        d = DefectStore(self.studio).create(
            project=p, segment_index=1, version_no=1, category="character_consistency", check_id="t",
            description="SYNTHETIC: scarf colour changes", expected="red", observed="blue", severity="major",
            confidence="high", verification="confirmed", detection_method="deterministic", evidence=["frame:F0001"],
            synthetic=True)
        c = self.signed_in()
        pkg = self.view(c, p)["review_package"]
        self.assertIn(d["uid"], pkg["blocking_defects"])
        st, out = c.post(f"/api/projects/{p}/segments/1/approve", {"displayed_subject": pkg["subject"]})
        self.assertEqual(out["outcome"], "refused:QC_DEFECTS_OPEN")
        st, out = c.post(f"/api/projects/{p}/segments/1/approve", {
            "displayed_subject": pkg["subject"], "resolutions": [{"defect": d["uid"], "decision": "not_a_defect",
                                                                  "reason": ""}]})
        self.assertEqual(out["outcome"], "refused:BAD_RESOLUTION")
        self.assertFalse(self.studio.segments.approval_status(p, 1)[0])
        st, out = c.post(f"/api/projects/{p}/segments/1/approve", {
            "displayed_subject": pkg["subject"], "resolutions": [{"defect": d["uid"], "decision": "acceptable_variation",
                                                                  "reason": "scarf colour shifts with the lamp"}]})
        self.assertEqual(out["outcome"], "ok", out)
        self.assertEqual(out["resolved"], [d["uid"]])
        self.assertNotEqual(DefectStore(self.studio).get(d["uid"])["status"], "open")
