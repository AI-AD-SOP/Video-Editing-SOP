"""Revana (revana.si) API client: a FIXED set of documented endpoints (no generic endpoint execution).

A create-task call is classified as:
    created        2xx with an id
    rejected       a documented refusal (NOT_CREATED below): nothing was made or charged
    uncertain      anything else (timeout after sending, 5xx, malformed or missing id): it MAY exist
Status queries and balance checks are harmless to retry; create-task is NEVER retried automatically.
`to_wire` translates the studio's internal field names into Revana's. Money is in the ledger's unit ($0.005).
"""

import json
import math
import time
from collections import deque

from ..credentials import redact
from ..errors import StudioError
from .transport import TransportError, host_allowed

USD = 0.005                                     # dollars per ledger credit
STATE = {"queued": "queuing", "running": "generating", "succeeded": "success", "failed": "fail"}
NOT_CREATED = {400, 401, 402, 403, 404, 413, 422, 429}   # documented refusals: nothing was made or charged
FIELDS = {"first_frame_url": "image_url", "last_frame_url": "end_image_url", "reference_image_urls": "image_urls",
          "reference_video_urls": "video_urls", "reference_audio_urls": "audio_urls", "generate_audio": "audio",
          "image_input": "image_urls"}


def to_wire(body, credits):
    """Revana's JSON for a prepared studio body. max_cost_usd = the estimate, so a dearer job is refused, not billed."""
    inp = dict(body["input"])
    out = {"model": body["model"], "max_cost_usd": math.ceil(credits * USD * 100 - 1e-6) / 100}
    if inp.pop("omni_reference_task_type", None) == "edit":
        out["task"] = "video_edit"
        inp["video_url"] = inp.pop("reference_video_urls")[0]
        inp.pop("duration")                      # an edit keeps the clip's length
        if inp.get("aspect_ratio") == "adaptive" and body["model"].startswith("muse-"):
            inp["aspect_ratio"] = "9:16"         # without a shape Muse may return landscape. shortcut: every studio ad is 9:16; pass the clip's shape if that changes
    out["input"] = {FIELDS.get(k, k): v for k, v in inp.items()}
    return out


class RevanaApiError(StudioError):
    def __init__(self, code, message, api_code=None):
        super().__init__(code, message)
        self.api_code = api_code


class RevanaAmbiguous(StudioError):
    """The provider may or may not have accepted a billable request. Never resubmit automatically."""


class RateLimiter:
    def __init__(self, max_calls, per_seconds, clock=time.monotonic, sleep=time.sleep):
        self.max, self.per, self.clock, self.sleep, self.calls = max_calls, per_seconds, clock, sleep, deque()

    def wait(self):
        now = self.clock()
        while self.calls and now - self.calls[0] >= self.per:
            self.calls.popleft()
        if len(self.calls) >= self.max:
            self.sleep(self.per - (now - self.calls[0]) + 0.01)
        self.calls.append(self.clock())


class RevanaClient:
    provider = "revana"

    def __init__(self, transport, key, registry, *, sleep=time.sleep, clock=time.monotonic):
        self.t, self._key, self.reg = transport, key, registry
        self.base = registry["endpoints"]["base_url"]
        rl = registry["endpoints"]["rate_limit"]
        # stay under the limit with a safety margin
        self.create_limiter = RateLimiter(max(1, rl["new_generation_requests"] - 4), rl["per_seconds"], clock, sleep)
        self.query_limiter = RateLimiter(5, 5, clock, sleep)

    def _safe(self, text):
        return redact(text, [self._key])

    def _call(self, method, path, *, body=None):
        status, js, raw = self.t.request_json(method, self.base + path, key=self._key, body=body)
        if not isinstance(js, dict):
            raise RevanaAmbiguous("MALFORMED_RESPONSE", f"HTTP {status}: not JSON ({self._safe(raw[:120])})")
        if not 200 <= status < 300:
            e = js.get("error") if isinstance(js.get("error"), dict) else {}
            raise RevanaApiError("PROVIDER_ERROR", f"HTTP {status}, {e.get('code')}: "
                                                f"{self._safe(str(e.get('message', '')))[:200]}", api_code=status)
        return js

    def result_key(self, url):
        return self._key if host_allowed(url, self.reg["endpoints"]["auth_hosts"]) else None

    def credits(self):
        usd = self._call("GET", "/v1/balance").get("available_usd")
        if not isinstance(usd, (int, float)):
            raise RevanaAmbiguous("MALFORMED_RESPONSE", "balance missing from the response")
        return round(usd / USD, 4)

    def quote(self, wire):
        """What a request would cost. Free; nothing is created."""
        return self._call("POST", "/v1/generations/quote", body=wire)

    def upload_stream(self, filename, content, content_type, upload_path):
        d = self._call("POST", "/v1/uploads", body={"content_type": content_type, "bytes": len(content),
                                                    "filename": filename})
        if not d.get("url") or not d.get("upload_url"):
            raise RevanaAmbiguous("MALFORMED_RESPONSE", "upload response has no link")
        self.t.put_file(d["upload_url"], content, d.get("upload_headers") or {"content-type": content_type})
        return {"downloadUrl": d["url"], "filePath": d.get("id")}

    def create_task(self, body):
        self.create_limiter.wait()
        try:
            js = self._call("POST", "/v1/generations", body=body)
        except TransportError as e:
            if e.sent is False:
                raise RevanaApiError("NOT_SENT", f"request not sent: {e.message}")
            raise RevanaAmbiguous("SUBMISSION_UNCERTAIN", f"no reliable response ({e.code}); the task may exist")
        except RevanaApiError as e:
            if e.api_code in NOT_CREATED:
                raise RevanaApiError("REJECTED", f"{e.message}; no task was created", api_code=e.api_code)
            raise RevanaAmbiguous("SUBMISSION_UNCERTAIN", f"{e.message}: the task may or may not exist")
        if not isinstance(js.get("id"), str) or not js["id"].strip():
            raise RevanaAmbiguous("SUBMISSION_UNCERTAIN", "no generation id in the answer; the task may exist")
        return js["id"]

    def task_detail(self, task_id):
        self.query_limiter.wait()
        g = self._call("GET", f"/v1/generations/{task_id}")
        if "status" not in g:
            raise RevanaAmbiguous("MALFORMED_RESPONSE", "generation has no status")
        cost, err = g.get("cost_usd"), g.get("error") or {}
        out = g.get("output") or {}
        res = {"resultUrls": out.get("urls") or []}
        if out.get("stems"):                    # a split track: one name per file, in the same order
            res["resultObject"] = {"layers_data": [s if isinstance(s, str) else str(s.get("name")) for s in out["stems"]]}
        return {"state": STATE.get(g["status"], g["status"]),
                "creditsConsumed": round(cost / USD, 4) if isinstance(cost, (int, float)) else None,
                "resultJson": json.dumps(res),
                "completeTime": g.get("completed_at"), "failCode": err.get("code"), "failMsg": err.get("message")}


__all__ = ["RevanaClient", "RevanaApiError", "RevanaAmbiguous", "RateLimiter", "NOT_CREATED", "to_wire"]
