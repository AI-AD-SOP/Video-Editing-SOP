"""Reasoning providers behind one interface (sections 2-3).

    ReasoningProvider.dispatch(bundle, ctx) -> RawResponse   (never called for disabled/unauthorized providers)

OpenAIResponsesProvider   the documented OpenAI Responses API (POST https://api.openai.com/v1/responses) through the
                          studio's single reviewed network module (revana/transport.HttpTransport): HTTPS, TLS verified,
                          credentials only to api.openai.com, no redirects, exact endpoint allow-list. The key comes from
                          OPENAI_API_KEY (separate from Revana); it is never logged, never shown to a model, never an
                          argument. Requests use `store: false` and strict JSON-schema output. Inline images only (no
                          file uploads, no remote file stores, no tools, no web search, no background mode).
                          STAGE A: implemented and tested offline with a fake transport; never connected live.
SimulatedReasoningProvider  tests/demos only; returns prepared outputs; marked synthetic.
Claude itself is not an API provider here: Claude Code is the controller, and Claude's own drafts and reviews are
recorded through the same validation path with source 'claude_local'.
"""

import json
import time
from dataclasses import dataclass, field

from .. import credentials
from ..errors import StudioError
from .bundle import image_data_url, user_text


class ProviderError(StudioError):
    def __init__(self, code, message, *, charged=None):
        super().__init__(code, message)
        self.charged = charged   # None = unknown (may have been charged), False = certainly not sent


@dataclass
class RawResponse:
    status: str                    # completed | incomplete | refused | failed
    output_text: str = None
    refusal: str = None
    usage: dict = field(default_factory=dict)
    model_snapshot: str = None
    response_id: str = None
    incomplete_reason: str = None
    latency_seconds: float = None


class ReasoningProvider:
    name = "base"
    synthetic = False

    def available(self, studio):
        return {"available": False, "why": "not implemented"}

    def dispatch(self, studio, bundle, ctx):  # pragma: no cover - interface
        raise NotImplementedError


class SimulatedReasoningProvider(ReasoningProvider):
    """TESTS ONLY. `outputs` maps role -> output dict (or a callable(bundle) -> dict / RawResponse)."""
    name = "simulated"
    synthetic = True

    def __init__(self, outputs, *, model="simulated-model"):
        self.outputs, self.model, self.calls = outputs, model, 0

    def available(self, studio):
        return {"available": True, "why": "synthetic"}

    def dispatch(self, studio, bundle, ctx):
        self.calls += 1
        o = self.outputs.get(bundle["role"])
        o = o(bundle) if callable(o) else o
        if isinstance(o, RawResponse):
            return o
        return RawResponse("completed", output_text=json.dumps(o), usage={"input_tokens": 0, "output_tokens": 0},
                           model_snapshot=self.model, response_id=f"sim-{self.calls}")


class OpenAIResponsesProvider(ReasoningProvider):
    name = "openai"
    HOST = "api.openai.com"

    def __init__(self, studio, registry, *, transport=None, key_loader=None, clock=time.monotonic):
        self.studio, self.reg = studio, registry
        self.endpoint = registry["endpoints"]["responses"]
        self._transport, self._key_loader, self._clock = transport, key_loader, clock

    def model_entry(self, model):
        m = self.reg["models"].get(model)
        if m is None:
            raise ProviderError("UNSUPPORTED_MODEL", f"{model} is not in config/providers/openai.json", charged=False)
        return m

    def available(self, studio):
        if not self.reg.get("enabled"):
            return {"available": False, "why": "OpenAI provider disabled (Stage B not authorized)"}
        if not self.reg.get("live_authorized_by_owner"):
            return {"available": False, "why": "live OpenAI use not authorized by the owner (Stage B)"}
        st = credentials.key_status(studio.root, studio.environ, credentials.OPENAI_KEY_NAME)
        if not st["configured"]:
            return {"available": False, "why": "no OPENAI_API_KEY configured"}
        return {"available": True, "why": "configured"}

    def body(self, bundle, model, *, max_output_tokens, effort=None):
        m = self.model_entry(model)
        if not m.get("authorized_for_use"):
            raise ProviderError("MODEL_NOT_AUTHORIZED", f"{model} is not authorized for use (owner decision; Stage B)",
                                charged=False)
        if bundle["images"] and "image" not in m.get("input_modalities", []):
            raise ProviderError("UNSUPPORTED_MODALITY", f"{model} does not accept image input (documented)",
                                charged=False)
        if len(bundle["images"]) > int(m.get("max_images_per_request") or self.reg.get("max_images_per_request") or 0):
            raise ProviderError("TOO_MANY_IMAGES", "more images than the documented/configured limit", charged=False)
        content = [{"type": "input_text", "text": user_text(bundle)}]
        for im in bundle["images"]:
            content.append({"type": "input_text", "text": f"Image {im['id']}" + (f" (t={im['t']}s)" if im["t"] is not
                                                                                   None else "")})
            content.append({"type": "input_image", "image_url": image_data_url(self.studio.root, im),
                            "detail": im.get("detail", "high")})
        b = {"model": model, "instructions": bundle["instructions"], "input": [{"role": "user", "content": content}],
             "max_output_tokens": int(max_output_tokens), "store": False,
             "text": {"format": {"type": "json_schema", "name": bundle["schema_name"], "schema": bundle["schema"],
                                 "strict": True}}}
        if effort and m.get("reasoning"):
            b["reasoning"] = {"effort": effort}
        return b

    def dispatch(self, studio, bundle, ctx):
        from ..revana.transport import HttpTransport, TransportError
        if not self.endpoint.startswith(f"https://{self.HOST}/"):
            raise ProviderError("ENDPOINT_NOT_ALLOWED", "endpoint outside the allow-list", charged=False)
        key = (self._key_loader or (lambda: credentials.load_key(studio.root, studio.environ,
                                                                   credentials.OPENAI_KEY_NAME)))()
        tr = self._transport or HttpTransport((self.HOST,), (), timeout=int(self.reg.get("timeout_seconds", 300)))
        body = self.body(bundle, ctx["model"], max_output_tokens=ctx["max_output_tokens"], effort=ctx.get("effort"))
        t0 = self._clock()
        try:
            status, data, prefix = tr.request_json("POST", self.endpoint, key=key, body=body)
        except TransportError as e:
            raise ProviderError("TRANSPORT", credentials.redact(str(e), [key]),
                                charged=False if e.sent is False else None) from None
        latency = round(self._clock() - t0, 2)
        if status == 429:
            raise ProviderError("RATE_LIMITED", "rate limited (HTTP 429); not retried automatically", charged=False)
        if status in (401, 403):
            raise ProviderError("AUTH", f"authentication/permission refused (HTTP {status})", charged=False)
        if status >= 500:
            raise ProviderError("SERVER", f"provider error HTTP {status}; outcome unknown", charged=None)
        if status >= 400 or not isinstance(data, dict):
            raise ProviderError("BAD_RESPONSE", credentials.redact(f"HTTP {status}: {prefix}", [key]), charged=None)
        return parse_response(data, latency)


def parse_response(data, latency=None):
    texts, refusal = [], None
    for item in data.get("output") or []:
        if item.get("type") != "message":
            continue
        for c in item.get("content") or []:
            if c.get("type") == "output_text":
                texts.append(c.get("text") or "")
            elif c.get("type") == "refusal":
                refusal = c.get("refusal") or "refused"
    st = data.get("status")
    status = "refused" if refusal else ("completed" if st == "completed" else "incomplete" if st == "incomplete"
                                        else "failed")
    return RawResponse(status, output_text="".join(texts) or None, refusal=refusal, usage=data.get("usage") or {},
                       model_snapshot=data.get("model"), response_id=data.get("id"),
                       incomplete_reason=(data.get("incomplete_details") or {}).get("reason"), latency_seconds=latency)


__all__ = ["ReasoningProvider", "SimulatedReasoningProvider", "OpenAIResponsesProvider", "RawResponse",
           "ProviderError", "parse_response"]
