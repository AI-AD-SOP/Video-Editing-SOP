from datetime import datetime, timedelta
"""Official Sign in with ChatGPT plan usage: offline tests with a fake transport (no sign-in, no network, no charges).

Covers authentication, token refresh/rotation, expired sessions, revoked access, logout/revocation, model discovery,
no model substitution, streaming (complete, malformed, interrupted), usage-limit pause, unsupported parameters,
structured-output validation, privacy gates (data grants + commercial-use confirmation), call caps, local
conversation records, routing, and that nothing ever falls back to the paid API."""

import io
import json
import shutil
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

from helpers import ROOT, StudioTestCase, simulate_owner
from studio.multimodel import chatgpt_plan as C
from studio.multimodel import conversations, data_policy, integrations as I, runner
from studio.multimodel.consult import consult
from studio.multimodel.providers import ProviderError

ACCESS, REFRESH, REFRESH2 = "at-AAAAAAAAAAAAAAAAAAAAAAAA", "rt-BBBBBBBBBBBBBBBBBBBBBBBB", "rt-CCCCCCCCCCCCCCCCCCCCCCCC"
CRITIQUE = {"summary": "ok", "findings": [], "evidence_requests": []}
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"


def completed(output):
    return [{"type": "response.created"},
            {"type": "response.output_text.delta", "delta": "{"},
            {"type": "response.completed", "response": {
                "id": "resp_1", "model": "gpt-6.2-sol", "status": "completed",
                "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(output)}]}],
                "usage": {"input_tokens": 900, "output_tokens": 300}}}]


class Fake:
    def __init__(self):
        self.forms, self.streams, self.gets = [], [], []
        self.token_resp = (200, {"access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 3600, "scope": SCOPE,
                                 "token_type": "Bearer"})
        self.refresh_resp = (200, {"access_token": ACCESS + "2", "refresh_token": REFRESH2, "expires_in": 3600,
                                   "scope": SCOPE})
        self.stream_resp = [(200, completed(CRITIQUE))]
        self.models = {"data": [{"id": "gpt-6.2-sol", "visibility": "list"}, {"id": "gpt-6.1-terra"},
                                {"id": "internal-x", "visibility": "hidden"}]}

    def request_form(self, url, fields, timeout=None):
        self.forms.append((url, dict(fields)))
        if url.endswith("/oauth/token"):
            return (*(self.refresh_resp if fields.get("grant_type") == "refresh_token" else self.token_resp), "")
        if "revoke" in url:
            return 200, {}, ""
        return 404, None, ""

    def request_json(self, method, url, *, key=None, body=None, timeout=None):
        self.gets.append((method, url, key))
        if url.endswith("openid-configuration"):
            return 200, {"revocation_endpoint": "https://auth.openai.com/oauth/revoke"}, ""
        if url.endswith("/v1/models"):
            return 200, self.models, ""
        return 404, None, ""

    def request_stream(self, url, *, key, body, timeout=None):
        self.streams.append({"url": url, "key": key, "body": body})
        assert ACCESS not in json.dumps(body) and REFRESH not in json.dumps(body)
        r = self.stream_resp.pop(0) if len(self.stream_resp) > 1 else self.stream_resp[0]
        if isinstance(r, Exception):
            raise r
        return r[0], r[1], ""


class Base(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.studio.notify = lambda *_: None
        self.p = self.new_project("plan", 3)
        reg = json.loads((ROOT / "config" / "providers" / "chatgpt_plan.json").read_text(encoding="utf-8"))
        reg.update(enabled=True, live_authorized_by_owner=True)
        (self.root / "config" / "providers").mkdir(parents=True, exist_ok=True)
        (self.root / "config" / "providers" / "chatgpt_plan.json").write_text(json.dumps(reg), encoding="utf-8")
        self.reg = reg
        self.fake = Fake()
        self.now = 1_000_000.0
        self.urls = []

    def auth(self, callback=None):
        def cb(port, path, timeout):
            q = parse_qs(urlparse(self.urls[-1]).query)
            return {"code": "code-123", "state": q["state"][0], "client_id": "oaiapp_test"}
        return C.ChatGPTPlanAuth(self.root, transport=self.fake, clock=lambda: self.now,
                                 open_browser=self.urls.append, callback=callback or cb, reg=self.reg)

    def sign_in(self):
        a = self.auth()
        with redirect_stdout(io.StringIO()) as out:
            a.login(output=print)
        self.assertNotIn(ACCESS, out.getvalue())
        return a

    def provider(self):
        a = self.sign_in()
        a.discover_models()
        return C.ChatGPTPlanProvider(self.studio, auth=a, transport=self.fake, reg=self.reg)

    def grant(self, *cats, project=None, provider="openai_plan"):
        for c in cats:
            data_policy.record(self.studio, project or self.p, provider, c, "grant", purpose="SYNTHETIC test",
                               retention_note="test",
                               confirmation=simulate_owner(data_policy.subject(project or self.p, provider, c, "grant")))


class Authentication(Base):
    def test_browser_sign_in_pkce_and_token_storage(self):
        a = self.sign_in()
        q = parse_qs(urlparse(self.urls[0]).query)
        self.assertTrue(self.urls[0].startswith("https://auth.openai.com/api/accounts/authorize?"))
        self.assertEqual(q["redirect_uri"][0], "http://127.0.0.1:1455/auth/callback")
        self.assertEqual(q["code_challenge_method"][0], "S256")
        self.assertEqual(q["client_id"][0], "dynamic_agent_client")
        self.assertTrue(q["ext_agent_host_id"][0].startswith("urn:uuid:"))
        self.assertIn("chatgpt.tokens.use.direct", q["scope"][0])
        tok = self.fake.forms[0][1]
        import base64
        import hashlib
        self.assertEqual(base64.urlsafe_b64encode(hashlib.sha256(tok["code_verifier"].encode()).digest())
                         .rstrip(b"=").decode(), q["code_challenge"][0])
        self.assertEqual(tok["client_id"], "oaiapp_test")
        st = a.store.status()
        self.assertTrue(st["signed_in"] and st["scope_ok"])
        self.assertNotIn(ACCESS, json.dumps(st))
        self.assertTrue((self.root / "secrets" / "chatgpt_plan.json").is_file())
        self.urls.clear()
        a2 = self.auth()
        a2.login(output=lambda *_: None)
        q2 = parse_qs(urlparse(self.urls[0]).query)
        self.assertEqual(q2["client_id"][0], "oaiapp_test")                       # issued client id reused
        self.assertNotIn("ext_agent_host_id", q2)

    def test_state_mismatch_and_missing_scope(self):
        bad = self.auth(callback=lambda port, path, timeout: {"code": "x", "state": "forged"})
        with self.assertRaises(C.PlanAuthError) as cm:
            bad.login(output=lambda *_: None)
        self.assertEqual(cm.exception.code, "STATE_MISMATCH")
        self.assertFalse(bad.store.load())
        self.fake.token_resp = (200, {"access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 3600,
                                      "scope": "openid profile email"})
        with self.assertRaises(C.PlanAuthError) as cm:
            self.auth().login(output=lambda *_: None)
        self.assertEqual(cm.exception.code, "SCOPE_NOT_GRANTED")
        self.assertFalse(C.ChatGPTPlanProvider(self.studio, auth=self.auth(), reg=self.reg).available(self.studio)
                         ["available"])

    def test_refresh_rotation_expiry_and_logout(self):
        a = self.sign_in()
        self.assertEqual(a.access_token(), ACCESS)
        self.now += 3600
        self.assertEqual(a.access_token(), ACCESS + "2")
        self.assertEqual(self.fake.forms[-1][1]["refresh_token"], REFRESH)
        self.assertEqual(a.store.load()["refresh_token"], REFRESH2)                # rotated token saved
        n = len(self.fake.forms)
        a.access_token()
        self.assertEqual(len(self.fake.forms), n)                                 # still valid: no refresh
        out = a.logout()
        self.assertTrue(out["revoked_at_openai"])
        self.assertEqual(self.fake.forms[-1][1]["token"], REFRESH2)
        self.assertFalse(a.store.load())
        b = self.sign_in()
        self.now += 3600
        self.fake.refresh_resp = (400, {"error": "invalid_grant"})
        with self.assertRaises(C.PlanAuthError) as cm:
            b.access_token()
        self.assertEqual(cm.exception.code, "SESSION_EXPIRED")
        self.assertFalse(b.store.load())


class Inference(Base):
    def task(self, prov, factors=None):
        return I.build_plan_task(self.studio, self.p, "plan_reviewer", provider=prov, model="gpt-6.2-sol",
                                 factors=factors or {"hero_shot": True, "complex_dialogue": True})

    def test_request_shape_and_validated_result_with_conversation_record(self):
        prov = self.provider()
        self.grant("script", "plan")
        out = consult(self.studio, "plan_reviewer", self.p, provider=prov,
                      factors={"hero_shot": True, "complex_dialogue": True})
        self.assertTrue(out["result"]["schema_valid"], out)
        body = self.fake.streams[-1]["body"]
        self.assertEqual((body["store"], body["stream"]), (False, True))
        self.assertEqual(body["model"], "gpt-6.2-sol")
        self.assertEqual(body["reasoning"], {"effort": "medium"})
        self.assertTrue(body["text"]["format"]["strict"])
        for f in self.reg["request_rules"]["rejected_fields"]:
            self.assertNotIn(f, body)
        self.assertNotIn("system", json.dumps(body["input"]))
        self.assertEqual(self.fake.streams[-1]["url"], "https://api.openai.com/v1/responses")
        caps = C.observed_capabilities(self.root)
        self.assertEqual(caps["reasoning_effort"]["value"], "accepted_by_endpoint")
        v = conversations.view(self.studio, out["conversation"])
        e = v["entries"][0]
        self.assertIn("creative plan", v["title"])
        self.assertEqual((e["dispatches"][0]["model"], e["dispatches"][0]["reasoning_effort"]), ("gpt-6.2-sol", "medium"))
        self.assertTrue(e["context_submitted"]["items"] and e["response"][0]["valid"])
        I.decide(self.studio, out["result"]["uid"], "accepted", "no issues found")
        self.assertEqual(conversations.view(self.studio, out["conversation"])["entries"][0]["decisions"][0]["decision"],
                         "accepted")
        self.assertIn("gpt-6.2-sol", conversations.markdown(self.studio, out["conversation"]))
        tx = self.studio.conn.execute("SELECT provider, estimated_max_micro_usd, status FROM model_budget_transactions"
                                      ).fetchall()
        self.assertEqual([tuple(r) for r in tx], [("openai_plan", 0, "completed")])

    def test_no_model_substitution(self):
        prov = self.provider()
        self.fake.models = {"data": [{"id": "gpt-6.1-terra", "visibility": "list"}]}
        prov.auth.discover_models()
        self.grant("script", "plan")
        t = self.task(prov)
        with self.assertRaises(ProviderError) as cm:
            runner.dispatch(self.studio, t["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None, effort="medium")
        self.assertEqual(cm.exception.code, "UNSUPPORTED_MODEL")
        self.assertEqual(self.fake.streams, [])                                    # nothing sent, nothing swapped

    def test_malformed_interrupted_and_invalid_output(self):
        from studio.revana.transport import TransportError
        prov = self.provider()
        self.grant("script", "plan")
        for resp, status in (((200, [{"type": "response.created"}]), "uncertain"),
                             (TransportError("STREAM_INTERRUPTED", "cut", sent=True), "uncertain")):
            self.fake.stream_resp = [resp]
            t = self.task(prov)
            with self.assertRaises(ProviderError):
                runner.dispatch(self.studio, t["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None)
            self.assertEqual(runner.get_task(self.studio, t["uid"])["status"], status)
            self.studio.conn.execute("UPDATE model_budget_transactions SET status='failed' WHERE status='uncertain'")
        self.fake.stream_resp = [(200, completed({"summary": "x"}))]                 # schema-invalid answer
        t = I.build_plan_task(self.studio, self.p, "continuity_reviewer", provider=prov, model="gpt-6.2-sol",
                              factors={"hero_shot": True, "complex_dialogue": True})
        r = runner.dispatch(self.studio, t["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None)
        self.assertEqual(r["schema_valid"], 0)

    def test_expired_and_revoked_access_during_inference(self):
        prov = self.provider()
        self.grant("script", "plan")
        self.fake.stream_resp = [(401, [{"error": {"code": "invalid_token"}}])]
        t = self.task(prov)
        with self.assertRaises(ProviderError) as cm:
            runner.dispatch(self.studio, t["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None)
        self.assertEqual(cm.exception.code, "SESSION_REVOKED")
        self.assertTrue(any(f[1].get("grant_type") == "refresh_token" for f in self.fake.forms))   # refreshed once
        self.assertFalse(prov.available(self.studio)["available"])

    def test_usage_limit_pauses_gpt_and_never_uses_paid_api(self):
        prov = self.provider()
        self.grant("script", "plan")
        self.fake.stream_resp = [(429, [{"error": {"code": "subscription_sharing_usage_limit_exceeded"}}])]
        with mock.patch("studio.multimodel.providers.OpenAIResponsesProvider.dispatch",
                        side_effect=AssertionError("paid API must never be used automatically")):
            out = consult(self.studio, "plan_reviewer", self.p, provider=prov,
                          factors={"hero_shot": True, "complex_dialogue": True})
            self.assertEqual(out["error"], "PLAN_USAGE_LIMIT")
            self.assertIn("Claude path", out["next"])
            self.assertIn("usage limit", prov.available(self.studio)["why"])
            out2 = consult(self.studio, "continuity_reviewer", self.p, provider=prov,
                           factors={"hero_shot": True, "complex_dialogue": True})
            self.assertEqual(out2["route"]["mode"], "claude_only")                 # paused: Claude continues
        self.assertFalse(self.studio.conn.execute("SELECT 1 FROM model_budget_transactions WHERE provider='openai'"
                                                  ).fetchone())
        C.resume(self.root)
        self.assertTrue(prov.available(self.studio)["available"])

    def test_rejected_settings_schema_omitted_but_reasoning_preference_never_dropped(self):
        prov = self.provider()
        self.grant("script", "plan")
        self.fake.stream_resp = [(400, [{"error": {"code": "subscription_sharing_unsupported_capability",
                                                   "param": "text.format"}}]), (200, completed(CRITIQUE))]
        t = self.task(prov)
        with self.assertRaises(ProviderError) as cm:
            runner.dispatch(self.studio, t["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None, effort="medium")
        self.assertEqual(cm.exception.code, "UNSUPPORTED_PARAMETER")
        t2 = I.build_plan_task(self.studio, self.p, "continuity_reviewer", provider=prov, model="gpt-6.2-sol",
                               factors={"hero_shot": True, "complex_dialogue": True})
        r = runner.dispatch(self.studio, t2["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None, effort="medium")
        self.assertNotIn("text", self.fake.streams[-1]["body"])                    # schema omitted ...
        self.assertEqual(self.fake.streams[-1]["body"]["reasoning"], {"effort": "medium"})
        self.assertEqual(r["schema_valid"], 1)                                     # ... answer still validated locally
        self.fake.stream_resp = [(400, [{"error": {"code": "subscription_sharing_unsupported_capability",
                                                   "param": "reasoning.effort"}}])]
        t3 = I.build_plan_task(self.studio, self.p, "plan_reviewer", provider=prov, model="gpt-6.2-sol",
                               factors={"hero_shot": True, "complex_dialogue": True, "first_plan_version": True})
        with self.assertRaises(ProviderError):
            runner.dispatch(self.studio, t3["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None, effort="medium")
        n = len(self.fake.streams)
        self.grant("research")
        t4 = I.build_plan_task(self.studio, self.p, "creative_director", provider=prov, model="gpt-6.2-sol",
                               factors={"hero_shot": True, "complex_dialogue": True})
        with self.assertRaises(ProviderError) as cm:
            runner.dispatch(self.studio, t4["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None, effort="medium")
        self.assertEqual(cm.exception.code, "PREFERRED_SETTING_UNSUPPORTED")       # preference never changed silently
        self.assertEqual(len(self.fake.streams), n)

    def test_credentials_protected_by_windows_permissions(self):
        import os
        a = self.sign_in()
        if os.name != "nt":
            self.skipTest("Windows ACL check")
        for path in (a.store.path, a.store.path.parent):
            entries = C.acl_entries(path)
            self.assertTrue(entries)
            self.assertTrue(all(C.principal().lower() in e.lower() for e in entries), entries)
            self.assertFalse(any("Administrators" in e or "SYSTEM" in e or "Users" in e for e in entries), entries)

    def test_derived_confirmation_needs_a_genuine_parent(self):
        from studio import human
        from studio.errors import HumanConfirmationError
        parent = simulate_owner("synthetic-tests:x:openai_plan")
        d = human.derive(parent, "synthetic-tests:x:openai_plan", "data-share:x:openai_plan:plan:grant")
        human.require(d, "data-share:x:openai_plan:plan:grant")
        with self.assertRaises(HumanConfirmationError):
            human.derive(parent, "something-else", "data-share:x:openai_plan:plan:grant")

    def test_privacy_gates_and_call_caps(self):
        prov = self.provider()
        t = self.task(prov)
        with self.assertRaises(data_policy.DataPolicyError):                         # default deny
            runner.dispatch(self.studio, t["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None)
        self.assertEqual(self.fake.streams, [])
        pj = self.root / "projects" / self.p / "project.json"
        d = json.loads(pj.read_text(encoding="utf-8"))
        d["synthetic"] = False
        pj.write_text(json.dumps(d), encoding="utf-8")
        self.grant("script", "plan")
        with self.assertRaises(data_policy.DataPolicyError) as cm:
            runner.dispatch(self.studio, t["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None)
        self.assertEqual(cm.exception.code, "COMMERCIAL_USE_NOT_CONFIRMED")
        self.grant("commercial_use_confirmed")
        d["synthetic"] = True
        pj.write_text(json.dumps(d), encoding="utf-8")
        prov.reg["usage_policy"]["max_calls_per_project_per_day"] = 1
        runner.dispatch(self.studio, t["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None)
        t2 = I.build_plan_task(self.studio, self.p, "continuity_reviewer", provider=prov, model="gpt-6.2-sol",
                               factors={"hero_shot": True, "complex_dialogue": True})
        from studio.multimodel.budget import ReasoningBudgetBlocked
        with mock.patch("studio.multimodel.chatgpt_plan.registry", return_value=prov.reg):
            with self.assertRaises(ReasoningBudgetBlocked) as cm:
                runner.dispatch(self.studio, t2["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None)
        self.assertEqual(cm.exception.code, "PLAN_PROJECT_CAP")

    def test_abandoned_plan_call_stops_blocking_after_the_stale_window(self):
        from studio.multimodel.budget import ReasoningBudgetBlocked
        prov = self.provider()
        self.grant("script", "plan")
        self.grant("commercial_use_confirmed")
        t = self.task(prov)
        old = (datetime.fromisoformat(self.studio.now_iso()) - timedelta(minutes=runner.PLAN_STALE_MINUTES + 1)).isoformat()
        for created, fp in ((self.studio.now_iso(), "fresh"), (old, "dead")):
            self.studio.conn.execute("INSERT INTO model_budget_transactions(created_at, updated_at, task_uid, project, "
                                     "provider, model, fingerprint, estimated_max_micro_usd, status, pricing_json, "
                                     "synthetic) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                     (created, created, "MT-X", self.p, "openai_plan", "gpt-6.2-sol", fp, 0,
                                      "submitted", "{}", 1))
        with self.assertRaises(ReasoningBudgetBlocked) as cm:         # a recent call in flight still blocks
            runner.dispatch(self.studio, t["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None)
        self.assertEqual(cm.exception.code, "CONCURRENCY")
        st = dict(self.studio.conn.execute("SELECT fingerprint, status FROM model_budget_transactions "
                                           "WHERE fingerprint IN ('fresh','dead')").fetchall())
        self.assertEqual(st, {"fresh": "submitted", "dead": "uncertain"})  # the abandoned one is held, never resent
        self.studio.conn.execute("UPDATE model_budget_transactions SET status='completed' WHERE fingerprint='fresh'")
        t2 = self.task(prov)
        runner.dispatch(self.studio, t2["uid"], prov, model="gpt-6.2-sol", max_output_tokens=None)

    def test_low_risk_tasks_do_not_consult_gpt(self):
        prov = self.provider()
        out = consult(self.studio, "plan_reviewer", self.p, provider=prov)
        self.assertEqual(out["route"]["mode"], "claude_only")
        self.assertEqual(self.fake.streams, [])
        self.assertTrue(conversations.list_conversations(self.studio, self.p))     # still recorded locally

    def test_real_registry_state_and_preferences(self):
        reg = json.loads((ROOT / "config" / "providers" / "chatgpt_plan.json").read_text(encoding="utf-8"))
        if reg["enabled"] or reg["live_authorized_by_owner"]:           # on only with the owner's recorded decision
            self.assertTrue(reg.get("live_authorization", {}).get("owner_decision"))
        self.assertTrue(reg["primary_gpt_connection"])
        self.assertEqual(reg["owner_preferences"], {**reg["owner_preferences"], "model": "gpt-6.2-sol",
                                                   "reasoning_effort": "medium"})
        shutil.rmtree(self.root / "config" / "providers")
        self.assertFalse(C.ChatGPTPlanProvider(self.studio).available(self.studio)["available"])
