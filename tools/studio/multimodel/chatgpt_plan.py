"""Official "Sign in with ChatGPT" (SIWC) plan usage: the owner's ChatGPT Plus plan as the primary GPT connection.

Only the documented mechanisms are used (developers.openai.com/siwc; knowledge/models/chatgpt-siwc-research.md):
  * sign-in: OAuth authorization code + PKCE (S256) in the owner's NORMAL web browser on auth.openai.com, loopback
    redirect to http://127.0.0.1:1455/auth/callback, dynamic client registration (no client secret, no API key);
  * tokens: 1-hour access token + rotating 30-day refresh token, refreshed one at a time, stored in the git-ignored
    `secrets/chatgpt_plan.json` (Claude's direct access to secrets/ is denied); never logged, printed, put in URLs,
    bundles or prompts; logout revokes the refresh token and deletes the file;
  * inference: POST https://api.openai.com/v1/responses with `store:false` and `stream:true`; none of the documented
    rejected fields (no max_output_tokens, temperature, metadata ...); completion only on `response.completed`;
  * models: discovered from the signed-in account (GET /v1/models, visibility "list"); the owner's preferred model is
    used only if discovered: NEVER substituted;
  * usage limits: HTTP 429 `subscription_sharing_usage_limit_exceeded` pauses plan-funded GPT work (Claude continues);
    NEVER switches to paid API billing. No browser automation, no cookies, no ChatGPT session data, no desktop app,
    no Codex. Nothing here can create or read ChatGPT conversations/projects (documented); conversation records are
    kept locally (conversations.py).
STAGE A: implemented and tested offline only. No sign-in has happened.
"""

import base64
import hashlib
import json
import os
import secrets
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode

from ..errors import StudioError
from .providers import ProviderError, RawResponse, ReasoningProvider, parse_response

AUTH_HOSTS = ("auth.openai.com", "api.openai.com")


class PlanAuthError(StudioError):
    pass


def registry(root):
    p = Path(root) / "config" / "providers" / "chatgpt_plan.json"
    if not p.is_file():
        from .. import DEFAULT_ROOT
        p = Path(DEFAULT_ROOT) / "config" / "providers" / "chatgpt_plan.json"
    return json.loads(p.read_text(encoding="utf-8"))


def account_root(root):
    """Where the ChatGPT sign-in and account-level state live. Studios inside the main project folder (the real
    studio, examples/demo-studio, examples/smoke-studio) share ONE sign-in in the main project's secrets/ folder;
    an unrelated folder (tests) keeps its own."""
    from .. import DEFAULT_ROOT
    r, main = Path(root).resolve(), Path(DEFAULT_ROOT).resolve()
    return main if (r == main or main in r.parents) else r


def principal():
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    dom = os.environ.get("USERDOMAIN")
    return f"{dom}\\{user}" if dom and user else user


def harden(path, *, directory=False):
    """Restrict a credential file/folder to the current Windows user only: inheritance removed, a single
    full-control entry for this user (Administrators, SYSTEM and other users lose access). POSIX: 0600 / 0700.
    Raises if the protection cannot be applied (credentials are then not written)."""
    path = Path(path)
    if os.name != "nt":
        os.chmod(path, 0o700 if directory else 0o600)
        return
    import subprocess
    grant = f"{principal()}:(OI)(CI)F" if directory else f"{principal()}:F"
    r = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", grant], capture_output=True, text=True,
                       timeout=60)
    if r.returncode != 0:
        raise PlanAuthError("PERMISSIONS", "could not restrict access to the credential file; nothing was saved")
    for ln in acl_entries(path):        # explicit (non-inherited) entries for other accounts are removed too
        who = ln.split(":(")[0].strip()
        if who and principal().lower() not in ln.lower():
            subprocess.run(["icacls", str(path), "/remove:g", who], capture_output=True, text=True, timeout=60)
    extra = [ln for ln in acl_entries(path) if principal().lower() not in ln.lower()]
    if extra:
        raise PlanAuthError("PERMISSIONS", f"other accounts still have access: {extra}")


def acl_entries(path):
    """The access entries of a file/folder as icacls reports them (Windows), for verification."""
    import subprocess
    out = subprocess.run(["icacls", str(path)], capture_output=True, text=True, timeout=60).stdout
    lines = [ln.strip() for ln in out.splitlines() if ln.strip() and not ln.startswith("Successfully")]
    if lines:
        lines[0] = lines[0][len(str(path)):].strip()
    return [ln for ln in lines if ln]


def _secrets(root):
    d = account_root(root) / "secrets"
    new = not d.exists()
    d.mkdir(exist_ok=True)
    if new or not (d / ".hardened").exists():
        harden(d, directory=True)
        (d / ".hardened").write_text("access restricted to the owner's Windows account\n", encoding="utf-8")
    return d


def _write_private(path, data):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    harden(tmp)
    os.replace(tmp, path)
    harden(path)


class TokenStore:
    """Owner-only credential file (never shown). Holds tokens, the issued client id and expiry times."""

    def __init__(self, root):
        self.path = _secrets(root) / "chatgpt_plan.json"
        self.host_path = _secrets(root) / "chatgpt_plan_install.json"
        self.lock = _secrets(root) / "chatgpt_plan.refresh.lock"

    def load(self):
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else None

    def save(self, data):
        _write_private(self.path, data)

    def clear(self):
        if self.path.is_file():
            self.path.unlink()

    def install_id(self):
        """Stable, distinct per-install identifier (documented `ext_agent_host_id`; not a credential)."""
        if self.host_path.is_file():
            return json.loads(self.host_path.read_text(encoding="utf-8"))["ext_agent_host_id"]
        hid = f"urn:uuid:{uuid.uuid4()}"
        _write_private(self.host_path, {"ext_agent_host_id": hid})
        return hid

    def status(self):
        d = self.load()
        if not d:
            return {"signed_in": False}
        return {"signed_in": True, "client_id_issued": bool(d.get("client_id")), "scope_ok": d.get("scope_ok"),
                "access_expires_in_s": int(d.get("expires_at", 0) - time.time()),
                "refresh_expires_in_days": round((d.get("refresh_expires_at", 0) - time.time()) / 86400, 1),
                "signed_in_at": d.get("signed_in_at")}


def pkce():
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class ChatGPTPlanAuth:
    def __init__(self, root, *, transport=None, clock=time.time, open_browser=None, callback=None, reg=None):
        self.root, self.reg = Path(root), reg or registry(root)
        self.a = self.reg["auth"]
        self.store = TokenStore(root)
        self.clock = clock
        if transport is None:
            from ..revana.transport import HttpTransport
            transport = HttpTransport(AUTH_HOSTS, (), timeout=120)
        self.t = transport
        self._open = open_browser
        self._callback = callback

    # ------------------------------------------------------------- sign-in (owner, normal web browser)
    def authorize_url(self, *, state, challenge, client_id):
        q = {"response_type": "code", "client_id": client_id, "redirect_uri": self.a["redirect_uri"],
             "scope": " ".join(self.a["scopes"]), "code_challenge": challenge, "code_challenge_method": "S256",
             "state": state, "resource": self.a["resource"]}
        if client_id == self.a["dynamic_client_id"]:
            q.update(agent_name_hint=self.a["agent_name_hint"], ext_agent_host_id=self.store.install_id())
        return self.a["authorize_url"] + "?" + urlencode(q)

    def login(self, *, timeout=300, output=print):
        prev = self.store.load() or {}
        client_id = prev.get("client_id") or self.a["dynamic_client_id"]
        verifier, challenge = pkce()
        state = secrets.token_urlsafe(24)
        url = self.authorize_url(state=state, challenge=challenge, client_id=client_id)
        output("Opening the official ChatGPT sign-in page (auth.openai.com) in your normal web browser. Sign in there "
               "and approve 'AI Ad Studio (local)'. Nothing is typed into this window.")
        opener = self._open
        if opener is None:
            import webbrowser
            opener = webbrowser.open
        opener(url)
        redirect = self.a["redirect_uri"]
        port = int(redirect.split(":")[2].split("/")[0])
        path = "/" + redirect.split("/", 3)[3]
        if self._callback is None:
            from ..revana.transport import loopback_callback
            params = loopback_callback(port, path, timeout=timeout)
        else:
            params = self._callback(port, path, timeout)
        if params.get("state") != state:
            raise PlanAuthError("STATE_MISMATCH", "the sign-in response did not match this request; nothing was saved")
        if params.get("error"):
            raise PlanAuthError("SIGN_IN_REFUSED", f"sign-in was not completed ({params.get('error')})")
        if not params.get("code"):
            raise PlanAuthError("NO_CODE", "the sign-in response had no authorization code")
        issued = params.get("client_id") or (client_id if client_id != self.a["dynamic_client_id"] else None)
        st, data, _ = self.t.request_form(self.a["token_url"], {
            "grant_type": "authorization_code", "code": params["code"], "redirect_uri": redirect,
            "client_id": issued or client_id, "code_verifier": verifier, "resource": self.a["resource"]})
        return self._save_tokens(st, data, issued or client_id, signed_in=True)

    def _save_tokens(self, status, data, client_id, signed_in=False):
        if status != 200 or not isinstance(data, dict) or not data.get("access_token"):
            err = (data or {}).get("error") if isinstance(data, dict) else None
            raise PlanAuthError("TOKEN_ERROR", f"token request failed (HTTP {status}{', ' + err if err else ''}); "
                                "nothing was saved")
        scopes = set(str(data.get("scope", "")).split())
        now = self.clock()
        prev = self.store.load() or {}
        rec = {"client_id": client_id, "access_token": data["access_token"],
               "refresh_token": data.get("refresh_token") or prev.get("refresh_token"),
               "expires_at": now + int(data.get("expires_in") or 3600),
               "earliest_refresh_at": data.get("earliest_refresh_at"),
               "refresh_expires_at": now + 30 * 86400,
               "scope_ok": self.a["required_scope"] in scopes,
               "signed_in_at": prev.get("signed_in_at") if not signed_in else time.strftime("%Y-%m-%dT%H:%M:%S")}
        self.store.save(rec)
        if not rec["scope_ok"]:
            raise PlanAuthError("SCOPE_NOT_GRANTED", "ChatGPT plan usage (chatgpt.tokens.use.direct) was not granted; "
                                "GPT will not be used through this connection")
        return self.store.status()

    # ------------------------------------------------------------- tokens
    def access_token(self):
        d = self.store.load()
        if not d:
            raise PlanAuthError("SIGNED_OUT", "not signed in to ChatGPT (the owner runs `studio reasoning "
                                "chatgpt-login`)")
        if not d.get("scope_ok"):
            raise PlanAuthError("SCOPE_NOT_GRANTED", "plan usage scope was not granted at sign-in")
        if self.clock() < d["expires_at"] - 60:
            return d["access_token"]
        return self.refresh()["access_token"]

    def refresh(self, force=False):
        """One refresh at a time (the refresh token rotates); a lost race re-reads the stored result."""
        lock = self.store.lock
        for _ in range(50):
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                break
            except FileExistsError:
                if self.clock() - lock.stat().st_mtime > 60:
                    lock.unlink(missing_ok=True)
                time.sleep(0.1)
        try:
            d = self.store.load()
            if not d or not d.get("refresh_token"):
                raise PlanAuthError("SIGNED_OUT", "no refresh token; sign in again")
            if not force and self.clock() < d["expires_at"] - 60:   # another process refreshed meanwhile
                return d
            st, data, _ = self.t.request_form(self.a["token_url"], {
                "grant_type": "refresh_token", "client_id": d["client_id"], "refresh_token": d["refresh_token"],
                "resource": self.a["resource"]})
            if st in (400, 401) and isinstance(data, dict) and data.get("error") in ("invalid_grant", "invalid_token",
                                                                                     "unauthorized_client"):
                self.store.clear()
                raise PlanAuthError("SESSION_EXPIRED", "the ChatGPT sign-in expired or was revoked; the owner signs in "
                                    "again (`studio reasoning chatgpt-login`)")
            self._save_tokens(st, data, d["client_id"])
            return self.store.load()
        finally:
            lock.unlink(missing_ok=True)

    def logout(self):
        d = self.store.load()
        revoked = None
        if d and d.get("refresh_token"):
            st, conf, _ = self.t.request_json("GET", self.a["openid_configuration"])
            endpoint = (conf or {}).get("revocation_endpoint") if st == 200 else None
            if endpoint and endpoint.startswith("https://auth.openai.com/"):
                st2, _, _ = self.t.request_form(endpoint, {"token": d["refresh_token"],
                                                           "token_type_hint": "refresh_token",
                                                           "client_id": d["client_id"]})
                revoked = st2 == 200
        self.store.clear()
        return {"signed_out": True, "revoked_at_openai": revoked,
                "note": "you can also disconnect the app in ChatGPT Settings"}

    # ------------------------------------------------------------- model discovery
    def discover_models(self):
        key = self.access_token()
        st, data, _ = self.t.request_json("GET", registry(self.root)["endpoints"]["models"], key=key)
        if st == 401:
            raise PlanAuthError("SESSION_EXPIRED", "sign-in no longer valid; sign in again")
        if st != 200 or not isinstance(data, dict):
            raise PlanAuthError("MODELS_UNAVAILABLE", f"model list request failed (HTTP {st})")
        # documented list shape: {"data": [{"id", "visibility"}]}; live (2026-11-24) the plan endpoint returned
        # {"models": [{"slug", "visibility", "supported_reasoning_levels", "input_modalities", ...}]}. Both are read.
        items = data.get("data") or data.get("models") or []
        listed = [m for m in items if isinstance(m, dict) and m.get("visibility", "list") == "list"
                  and (m.get("id") or m.get("slug"))]
        models = sorted(m.get("id") or m.get("slug") for m in listed)
        details = {}
        for m in listed:
            mid = m.get("id") or m.get("slug")
            details[mid] = {k: m.get(k) for k in ("display_name", "input_modalities", "supported_reasoning_levels",
                                                  "default_reasoning_level", "context_window", "max_context_window",
                                                  "supported_in_api") if k in m}
        path = account_root(self.root) / "state" / "chatgpt_plan_models.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"discovered_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "models": models,
                                    "details": details, "list_shape": "data" if data.get("data") else "models"},
                                   indent=1), encoding="utf-8")
        return models


def discovered_models(root):
    p = account_root(root) / "state" / "chatgpt_plan_models.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def _pause_file(root):
    return account_root(root) / "state" / "chatgpt_plan_paused.json"


def paused(root):
    p = _pause_file(root)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def pause(root, reason):
    p = _pause_file(root)
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps({"paused_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "reason": reason}), encoding="utf-8")


def resume(root):
    _pause_file(root).unlink(missing_ok=True)


def _capabilities_file(root):
    return account_root(root) / "state" / "chatgpt_plan_capabilities.json"


def observed_capabilities(root):
    p = _capabilities_file(root)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def record_capability(root, name, value, evidence):
    caps = observed_capabilities(root)
    caps[name] = {"value": value, "evidence": evidence, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    p = _capabilities_file(root)
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(caps, indent=1), encoding="utf-8")


class ChatGPTPlanProvider(ReasoningProvider):
    """The owner's ChatGPT plan as a reasoning provider. Plan-funded: no USD budget, but studio call caps apply."""
    name = "openai_plan"
    plan_funded = True

    def __init__(self, studio, *, auth=None, transport=None, reg=None):
        self.studio = studio
        self.reg = reg or registry(studio.root)
        self.auth = auth or ChatGPTPlanAuth(studio.root, transport=transport, reg=self.reg)
        self.t = transport or self.auth.t

    def available(self, studio):
        if not self.reg.get("enabled"):
            return {"available": False, "why": "ChatGPT plan connection disabled (live use not yet authorized)"}
        if not self.reg.get("live_authorized_by_owner"):
            return {"available": False, "why": "live ChatGPT plan use not authorized by the owner"}
        st = self.auth.store.status()
        if not st["signed_in"]:
            return {"available": False, "why": "not signed in to ChatGPT"}
        if not st.get("scope_ok"):
            return {"available": False, "why": "plan usage scope not granted"}
        p = paused(studio.root)
        if p:
            return {"available": False, "why": f"ChatGPT plan usage limit reached at {p['paused_at']}; GPT paused "
                                               "(Claude continues; `studio reasoning chatgpt-resume` to try again)"}
        return {"available": True, "why": "signed in"}

    def model_entry(self, model):
        disc = discovered_models(self.studio.root)
        if not disc:
            raise ProviderError("MODELS_NOT_DISCOVERED", "the account's models are unknown; run `studio reasoning "
                                "chatgpt-models` after sign-in", charged=False)
        if model not in disc["models"]:
            raise ProviderError("UNSUPPORTED_MODEL", f"{model} is not available to this ChatGPT account "
                                f"(available: {disc['models']}); no other model is substituted", charged=False)
        return {"plan_funded": True}

    def body(self, bundle, model, *, effort=None):
        from .bundle import image_data_url, user_text
        caps = observed_capabilities(self.studio.root)
        content = [{"type": "input_text", "text": user_text(bundle)}]
        for im in bundle["images"]:
            content.append({"type": "input_text", "text": f"Image {im['id']}" + (f" (t={im['t']}s)" if im["t"] is not
                                                                                   None else "")})
            content.append({"type": "input_image", "image_url": image_data_url(self.studio.root, im),
                            "detail": im.get("detail", "high")})
        schema_text = ("\n\nAnswer with ONE JSON object only, exactly matching this JSON schema (no prose, no code "
                       "fences):\n" + json.dumps(bundle["schema"]))
        b = {"model": model, "instructions": bundle["instructions"] + schema_text,
             "input": [{"role": "user", "content": content}], "store": False, "stream": True}
        if self.reg["send"].get("json_schema") and (caps.get("json_schema_output") or {}).get("value") != "rejected":
            b["text"] = {"format": {"type": "json_schema", "name": bundle["schema_name"], "schema": bundle["schema"],
                                    "strict": True}}
        if effort and self.reg["send"].get("reasoning_effort"):
            if (caps.get("reasoning_effort") or {}).get("value") == "rejected":
                raise ProviderError("PREFERRED_SETTING_UNSUPPORTED", f"this ChatGPT connection rejected reasoning effort "
                                    f"'{effort}' earlier ({caps['reasoning_effort']['evidence']}). Your preference is "
                                    "NOT changed automatically: decide whether to drop the setting (edit "
                                    "owner_preferences in config/providers/chatgpt_plan.json). Claude continues.",
                                    charged=False)
            b["reasoning"] = {"effort": effort}
        bad = [k for k in b if k in self.reg["request_rules"]["rejected_fields"]]
        if bad:
            raise ProviderError("REJECTED_FIELDS", f"refusing to send documented-unsupported fields {bad}", charged=False)
        return b

    def dispatch(self, studio, bundle, ctx):
        from ..revana.transport import TransportError
        model = ctx["model"]
        self.model_entry(model)
        url = self.reg["endpoints"]["responses"]
        if not url.startswith("https://api.openai.com/"):
            raise ProviderError("ENDPOINT_NOT_ALLOWED", "endpoint outside the allow-list", charged=False)
        body = self.body(bundle, model, effort=ctx.get("effort"))
        attempt_auth = 0
        while True:
            try:
                key = self.auth.access_token()
            except PlanAuthError as e:
                raise ProviderError(e.code, str(e), charged=False) from None
            t0 = time.monotonic()
            try:
                status, events, prefix = self.t.request_stream(url, key=key, body=body)
            except TransportError as e:
                from .. import credentials
                charged = False if e.sent is False else None
                raise ProviderError("STREAM_INTERRUPTED" if e.code == "STREAM_INTERRUPTED" else "TRANSPORT",
                                    credentials.redact(str(e), [key]) + " (plan allowance may have been used; the "
                                    "answer was not received, so nothing was accepted)", charged=charged) from None
            if status == 401 and attempt_auth == 0:
                attempt_auth += 1
                try:
                    self.auth.refresh(force=True)
                except PlanAuthError as e:
                    raise ProviderError(e.code, str(e), charged=False) from None
                continue
            break
        latency = round(time.monotonic() - t0, 2)
        if status != 200:
            err = (events[0].get("error") if events and isinstance(events[0], dict) else None) or {}
            code = err.get("code") or err.get("type") or ""
            if status == 401:
                self.auth.store.clear()
                raise ProviderError("SESSION_REVOKED", "ChatGPT access was revoked or expired; sign in again",
                                    charged=False)
            if status == 429 and code == "subscription_sharing_usage_limit_exceeded":
                pause(studio.root, "subscription_sharing_usage_limit_exceeded")
                raise ProviderError("PLAN_USAGE_LIMIT", "the ChatGPT plan usage limit was reached: GPT work is paused "
                                    "and Claude continues. No paid API fallback is used.", charged=False)
            if status == 429:
                raise ProviderError("RATE_LIMITED", "rate limited (HTTP 429); not retried automatically", charged=False)
            if code == "subscription_sharing_unsupported_capability" or status == 400:
                param = err.get("param") or ""
                if "reasoning" in param:
                    record_capability(studio.root, "reasoning_effort", "rejected", f"HTTP {status} {code} {param}")
                if "text" in param or "format" in param or "schema" in param:
                    record_capability(studio.root, "json_schema_output", "rejected", f"HTTP {status} {code} {param}")
                raise ProviderError("UNSUPPORTED_PARAMETER", f"the plan connection rejected a parameter ({code} "
                                    f"{param}); recorded. Strict JSON-schema output may be omitted on the next request "
                                    "(answers are always validated locally); a rejected reasoning effort is NOT "
                                    "dropped automatically", charged=False)
            raise ProviderError("BAD_RESPONSE", f"HTTP {status} {code}".strip(), charged=None)
        final = next((e for e in reversed(events) if isinstance(e, dict) and e.get("type") == "response.completed"),
                     None)
        if final is None:
            failed = next((e for e in events if isinstance(e, dict) and e.get("type") in ("response.failed",
                                                                                          "response.incomplete")), None)
            if failed:
                resp = failed.get("response") or {}
                return parse_response({**resp, "status": resp.get("status", "failed")}, latency)
            raise ProviderError("STREAM_INCOMPLETE", "the stream ended without response.completed; the answer is not "
                                "used", charged=None)
        raw = parse_response(final.get("response") or {}, latency)
        req = body.get("reasoning", {}).get("effort")
        if req:
            record_capability(studio.root, "reasoning_effort", "accepted_by_endpoint",
                              f"a response with effort={req} completed (the effect itself is not measurable)")
        if "text" in body:
            record_capability(studio.root, "json_schema_output", "accepted_by_endpoint",
                              "a response with a strict json_schema completed")
        return raw


__all__ = ["ChatGPTPlanAuth", "ChatGPTPlanProvider", "TokenStore", "PlanAuthError", "registry", "discovered_models",
           "paused", "pause", "resume", "observed_capabilities", "pkce"]
