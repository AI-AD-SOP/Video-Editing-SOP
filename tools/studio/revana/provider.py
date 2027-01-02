"""Revana providers for the central pipeline (they subclass GenerationProvider and never override submit()).

RevanaVideoProvider (Seedance 2.5) - called ONLY through studio.pipeline.generate_segment / resume_generation:
    _submit():  build request from the current brief -> persist intent (provider_tasks) -> upload the selected
                references -> create the task (never retried) -> persist the task id -> poll with bounded backoff ->
                download + fingerprint + technical check -> generation record for the learning system.
    Outcomes:   result (version registered by the pipeline) | ProviderFailure (provider failed; actual credits
                reconciled, normally 0) | ProviderPending (still running / download to retry) |
                ProviderUncertain (may exist: reservation held, owner reconciles, nothing resubmitted)
RevanaImageProvider (Nano Banana Pro) - called ONLY through studio.pipeline.generate_reference_asset.
RevanaMusicProvider (Suno V6, instrumental) - called ONLY through studio.pipeline.generate_music.

No generic endpoint access is exposed. Credentials are loaded lazily by this process and never logged.
"""

import copy
import json
import math
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from .. import credentials
from ..errors import StudioError
from ..learning.store import is_production_root
from ..providers import GenerationProvider, GenerationResult, ProviderFailure, ProviderPending, ProviderUncertain
from . import registry, tasks as T
from .client import RevanaAmbiguous, RevanaApiError, RevanaClient, to_wire
from .download import fetch_result, technical_check
from .transport import HttpTransport, TransportError
from .request import build_video_request
from .uploads import UploadError, ensure_uploaded, image_size

PROVIDER_STATE = {"waiting": "queued", "queuing": "queued", "generating": "generating", "success": "succeeded",
                  "fail": "failed"}


class _RevanaBase(GenerationProvider):
    name = "revana"
    provider_key = "revana"                 # registry file, task records and learning records

    def __init__(self, studio, *, transport=None, key_loader=None, max_wait_seconds=900, poll_initial=8.0,
                 poll_max=60.0, sleep=time.sleep, clock=time.monotonic):
        self.studio = studio
        self.reg = registry.load(studio.root, self.provider_key)
        self._transport = transport
        self._key_loader = key_loader or (lambda: credentials.load_key(studio.root, studio.environ))
        self.max_wait, self.poll_initial, self.poll_max = max_wait_seconds, poll_initial, poll_max
        self.sleep, self.clock = sleep, clock
        self._client_obj = None
        self._cache = {}

    def _client(self):
        if self._client_obj is None:
            ep = self.reg["endpoints"]
            t = self._transport or HttpTransport(ep["auth_hosts"], ep["result_download_hosts"])
            self._transport = t
            self._client_obj = RevanaClient(t, self._key_loader(), self.reg, sleep=self.sleep, clock=self.clock)
        return self._client_obj

    def _synthetic(self, project):
        p = Path(self.studio.root) / "projects" / project / "project.json"
        syn = bool(json.loads(p.read_text(encoding="utf-8")).get("synthetic")) if p.is_file() else False
        return syn and not is_production_root(self.studio.root)

    def _balance_check(self, client, uid, needed):
        """Live credit balance must cover the estimate; checked before anything is uploaded or submitted."""
        bal = client.credits()
        T.note(self.studio, uid, error_message=f"balance before submission: {bal} credits (needed {needed})")
        if needed is not None and bal < needed:
            raise RevanaApiError("INSUFFICIENT_BALANCE", f"balance {bal} credits is below the estimate {needed}; "
                                                      "nothing was sent (credits are never purchased automatically)",
                              api_code=402)
        return bal

    # ------------------------------------------------------------------ polling (harmless to retry)
    def _follow(self, uid, output_path, finish):
        t0 = self.clock()
        delay = self.poll_initial
        client = self._client()
        while True:
            t = T.get(self.studio, uid)
            try:
                d = client.task_detail(t["provider_task_id"])
            except (TransportError, RevanaAmbiguous) as e:
                d = None
                T.note(self.studio, uid, attempts_polled=t["attempts_polled"] + 1, error_message=str(e)[:300])
            except RevanaApiError as e:
                d = None
                T.note(self.studio, uid, attempts_polled=t["attempts_polled"] + 1, error_code=str(e.api_code),
                       error_message=str(e)[:300])
            if d is not None:
                T.note(self.studio, uid, attempts_polled=t["attempts_polled"] + 1, provider_state=str(d.get("state")))
                ps = PROVIDER_STATE.get(d.get("state"))
                if ps in ("queued", "generating"):
                    if T.get(self.studio, uid)["state"] != ps:
                        T.move(self.studio, uid, ps, f"provider state {d.get('state')}")
                elif ps == "succeeded":
                    T.move(self.studio, uid, "succeeded", "provider reports success", result_json=json.dumps(
                        {k: d.get(k) for k in ("resultJson", "costTime", "completeTime", "response")}),
                        credits_consumed=_num(d.get("creditsConsumed")))
                    return finish(uid, output_path)
                elif ps == "failed":
                    credits = _num(d.get("creditsConsumed")) or 0.0
                    T.move(self.studio, uid, "failed", f"provider failed: {d.get('failCode')}",
                           error_code=str(d.get("failCode")), error_message=str(d.get("failMsg"))[:500],
                           credits_consumed=credits)
                    self._record(uid, "failed")
                    raise ProviderFailure(f"provider task failed ({d.get('failCode')}: {str(d.get('failMsg'))[:160]})",
                                          actual_cost=credits)
                else:
                    T.note(self.studio, uid, error_message=f"unexpected provider state {d.get('state')!r}")
            if self.clock() - t0 >= self.max_wait:
                cur = T.get(self.studio, uid)["state"]
                if cur in ("submitted", "queued", "generating", "timed_out"):
                    T.move(self.studio, uid, "timed_out", f"no result within {self.max_wait}s; still resumable")
                raise ProviderPending(f"{uid} not finished after {self.max_wait}s", task_uid=uid)
            self.sleep(delay)
            delay = min(self.poll_max, delay * 1.6)

    def resume(self, uid, output_path):
        t = T.get(self.studio, uid)
        if t["state"] in ("succeeded", "download_failed"):
            return self._finish(uid, output_path)
        if t["state"] in ("submitted", "queued", "generating", "timed_out"):
            return self._follow(uid, output_path, self._finish)
        raise StudioError("NOT_RESUMABLE", f"{uid} is {t['state']}")

    def _record(self, uid, outcome):
        """Generation record for the learning system (prompt, refs, settings, cost, task id, technical result)."""
        t = T.get(self.studio, uid)
        req = json.loads(t["request_json"])
        settings = {k: v for k, v in req.get("input", {}).items() if k != "prompt" and not k.endswith("_url")
                    and not k.endswith("_urls")}
        try:
            self.studio.learning.record_generation(
                project=t["project"], provider=self.provider_key, model=t["model"], model_version=f"registry-v{self.reg['registry_version']}",
                segment_index=t["segment_index"] or None, version_no=t["target_version"] if outcome == "generated" else None,
                settings={**settings, "mode": t["mode"], "category": t["category"],
                          "repair_scope": json.loads(t["repair_scope_json"])},
                prompt_ref=req.get("_prompt_file"), references=req.get("_references", []),
                transaction_id=t["transaction_id"], attempt_reason=t["category"], outcome=outcome,
                notes=json.dumps({"task": uid, "provider_task_id": t["provider_task_id"], "estimated": t["credits_estimated"],
                                  "consumed": t["credits_consumed"], "technical": json.loads(t["technical_json"] or "null"),
                                  "error": t["error_message"], "brief_sha256": t["brief_sha256"],
                                  "plan_sha256": t["plan_sha256"], "lessons": req.get("_lessons", [])})[:4000],
                synthetic=self._synthetic(t["project"]))
        except StudioError:
            pass


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class RevanaVideoProvider(_RevanaBase):
    name = "revana"

    def __init__(self, studio, *, model=registry.PREFERRED_VIDEO_MODEL, **kw):
        super().__init__(studio, **kw)
        self.model = model

    def capability_profile(self):
        return registry.profile(self.reg, self.model, today=self.studio.now().date())

    def _prepared(self, request):
        key = (request.project, request.segment_index, request.params.get("brief_sha256"), request.model,
               (request.params.get("repair_scope") or {}).get("plan_uid"))
        if key not in self._cache:
            self._cache[key] = build_video_request(self.studio.root, request.project, request.segment_index,
                                                   brief_sha256=request.params.get("brief_sha256"), model=request.model,
                                                   reg=self.reg, category=request.params.get("category", "initial_segment"),
                                                   repair_scope=request.params.get("repair_scope"))
            prep = self._cache[key]
            inp = (prep.get("body") or {}).get("input", {})
            if inp.get("duration") == -1 and inp.get("omni_reference_task_type") != "edit":
                prep["conflicts"].append("Revana has no automatic duration; give the segment a length in whole seconds")
        return self._cache[key]

    def validate_request(self, project, index, params):
        from ..providers import GenerationRequest
        if params.get("model") and params["model"] != self.model:
            return [f"model {params['model']} is not this provider's authorized model {self.model}"]
        prep = self._prepared(GenerationRequest(project, index, 0, self.model, params))
        return list(prep["conflicts"])

    def estimate_cost(self, request):
        prep = self._prepared(request)
        return None if prep["conflicts"] or not prep["estimate"] else prep["estimate"]["credits"]

    def describe(self, request):
        """Facts for the OD-011 cost notice (no network)."""
        prep = self._prepared(request)
        inp = (prep.get("body") or {}).get("input", {})
        vids = [s for s in prep.get("slots", []) if s.get("media") == "video"]
        refs = (f"Using {sum(s.get('seconds') or 0 for s in vids):g} s of reference video" if vids else
                f"{len(prep.get('slots', []))} reference(s), mode {prep.get('mode')}" if prep.get("slots") else
                f"no references (mode {prep.get('mode')})")
        return {"what": f"{prep.get('segment_id', 'segment')} ({prep.get('category')})", "duration": inp.get("duration"),
                "resolution": inp.get("resolution"), "aspect_ratio": inp.get("aspect_ratio"), "mode": prep.get("mode"),
                "references": refs, "usd": (prep.get("estimate") or {}).get("usd_estimate")}


    def _submit(self, request, output_path, reservation):
        prep = self._prepared(request)
        if prep["conflicts"]:
            raise ProviderFailure("request invalid: " + "; ".join(prep["conflicts"][:3]), actual_cost=0)
        if T.for_transaction(self.studio, reservation.id):
            raise ProviderFailure("this reservation already has a provider task; refusing a second submission",
                                  actual_cost=0)
        pdir = Path(self.studio.root) / "projects" / request.project
        body = copy.deepcopy(prep["body"])
        prompt_file = pdir / "plan" / "briefs" / f"SEG{request.segment_index:02d}.prompt-{prep['prompt_sha256'][:12]}.txt"
        if not prompt_file.exists():
            prompt_file.write_text(body["input"]["prompt"], encoding="utf-8")
        body["_prompt_file"] = str(prompt_file.relative_to(pdir)).replace("\\", "/")
        body["_references"] = prep["slots"]
        brief = json.loads((pdir / "plan" / "briefs" / f"SEG{request.segment_index:02d}.continuity.json").read_text(
            encoding="utf-8"))
        body["_lessons"] = [l["uid"] for l in brief.get("lessons", []) if (l.get("decision") or {}).get("decision") == "applied"]
        uid = T.create(self.studio, project=request.project, segment_index=request.segment_index,
                       target_version=request.target_version, category=prep["category"], provider=self.provider_key, model=self.model,
                       mode=prep["mode"], request=body, prompt_sha=prep["prompt_sha256"], fingerprint=reservation.fingerprint,
                       transaction_id=reservation.id, brief_sha=prep["brief_sha256"], plan_sha=prep["plan_sha256"],
                       estimate=prep["estimate"]["credits"], repair_scope=prep["repair_scope"],
                       synthetic=self._synthetic(request.project))
        try:
            client = self._client()
            self._balance_check(client, uid, prep["estimate"]["credits"])
            for s in prep["slots"]:
                url, _, _ = ensure_uploaded(self.studio, client, self.reg, request.project, s, model=self.model,
                                            synthetic=self._synthetic(request.project))
                tag = f"local:{s['ref']}"
                field = body["input"][s["field"]]
                if isinstance(field, list):
                    body["input"][s["field"]] = [url if x == tag else x for x in field]
                else:
                    body["input"][s["field"]] = url
        except (UploadError, credentials.CredentialError, RevanaApiError, RevanaAmbiguous, TransportError) as e:
            T.move(self.studio, uid, "failed", "preparation failed before submission", error_message=str(e)[:500])
            raise ProviderFailure(f"not submitted: {credentials.redact(str(e))}", actual_cost=0)
        send = to_wire(body, prep["estimate"]["credits"])
        T.move(self.studio, uid, "submitting", "sending create-task (never retried automatically)",
               request_json=json.dumps(body))
        try:
            task_id = client.create_task(send)
        except RevanaApiError as e:
            T.move(self.studio, uid, "rejected", "provider rejected the request; no task created",
                   error_code=str(e.api_code), error_message=str(e)[:500])
            self._record(uid, "failed")
            raise ProviderFailure(f"rejected by the provider: {e}", actual_cost=0)
        except RevanaAmbiguous as e:
            T.move(self.studio, uid, "uncertain", str(e)[:500], error_message=str(e)[:500])
            raise ProviderUncertain(str(e), task_uid=uid)
        T.move(self.studio, uid, "submitted", "task id received and stored", provider_task_id=task_id)
        self.studio.conn.execute("UPDATE budget_transactions SET external_task_id=? WHERE id=?", (task_id, reservation.id))
        self.studio.conn.commit()
        return self._follow(uid, output_path, self._finish)

    def _finish(self, uid, output_path):
        t = T.get(self.studio, uid)
        res = json.loads(json.loads(t["result_json"] or "{}").get("resultJson") or "{}") if t["result_json"] else {}
        urls = res.get("resultUrls") or []
        output_path = Path(output_path)
        if output_path.exists():
            raise ProviderFailure(f"{output_path.name} already exists; footage is never overwritten",
                                  actual_cost=t["credits_consumed"])
        if not urls:
            T.move(self.studio, uid, "download_failed", "success reported but no result URL")
            raise ProviderPending("no result URL yet", task_uid=uid)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fetch_result(self._client(), self._transport, urls[0], output_path, reg=self.reg)
        except (TransportError, RevanaApiError, RevanaAmbiguous) as e:
            T.move(self.studio, uid, "download_failed", credentials.redact(str(e))[:300])
            raise ProviderPending(f"download failed ({e.code}); resumable",
                                  task_uid=uid)
        req = json.loads(t["request_json"])["input"]
        tech = technical_check(output_path, requested=req)
        if any(i.startswith(("file missing", "not decodable", "no video")) for i in tech["issues"]):
            output_path.replace(output_path.with_suffix(output_path.suffix + ".corrupt"))
            T.move(self.studio, uid, "download_failed", "downloaded file is not a valid video; quarantined",
                   technical_json=json.dumps(tech))
            raise ProviderPending("downloaded file was corrupt; retry the download", task_uid=uid)
        from ..validation import file_sha256
        T.move(self.studio, uid, "downloaded", "downloaded, fingerprinted and technically checked",
               output_path=str(output_path), output_sha256=file_sha256(output_path), technical_json=json.dumps(tech))
        return GenerationResult(output_path, actual_cost=t["credits_consumed"], external_task_id=t["provider_task_id"])


    def on_registered(self, project, index, version_no, result):
        t = self.studio.conn.execute("SELECT uid FROM provider_tasks WHERE provider_task_id=?",
                                     (result.external_task_id,)).fetchone()
        if t:
            self._record(t["uid"], "generated")


class RevanaImageProvider(_RevanaBase):
    """Character / reference sheet generation (Nano Banana Pro). Results are registered UNAPPROVED."""
    name = "revana-image"

    def __init__(self, studio, *, model=registry.PREFERRED_IMAGE_MODEL, **kw):
        super().__init__(studio, **kw)
        self.model = model

    def capability_profile(self):
        return registry.profile(self.reg, self.model, today=self.studio.now().date())

    def _body(self, request):
        m = registry.model(self.reg, request.model)
        f = m["fields"]
        p = request.params
        prob = []
        if request.model != self.model:
            prob.append("model differs from the provider's model")
        if not str(p.get("prompt", "")).strip() or len(p["prompt"]) > f["prompt"]["max_chars"]:
            prob.append("prompt missing or over the documented length")
        if p.get("resolution", "1K") not in f["resolution"]["values"]:
            prob.append("unsupported resolution")
        if p.get("aspect_ratio", "3:4") not in f["aspect_ratio"]["values"]:
            prob.append("unsupported aspect ratio")
        if len(p.get("input_asset_ids") or []) > f["image_input"]["max"]:
            prob.append("too many input images")
        return prob, {"model": request.model, "input": {"prompt": p.get("prompt", ""), "resolution": p.get("resolution", "1K"),
                                                        "aspect_ratio": p.get("aspect_ratio", "3:4"), "output_format": "png"}}

    def describe(self, request):
        _, body = self._body(request)
        return {"what": f"reference asset {request.params.get('asset_id')} (character_asset)",
                "resolution": body["input"]["resolution"], "aspect_ratio": body["input"]["aspect_ratio"],
                "mode": "image", "references": f"{len(request.params.get('input_asset_ids') or [])} input image(s)"}

    def estimate_cost(self, request):
        prob, body = self._body(request)
        if prob:
            return None
        est, _ = registry.estimate_image_credits(self.reg, request.model, resolution=body["input"]["resolution"])
        return est["credits"] if est else None

    def _submit(self, request, output_path, reservation):
        prob, body = self._body(request)
        if prob:
            raise ProviderFailure("request invalid: " + "; ".join(prob), actual_cost=0)
        uid = T.create(self.studio, project=request.project, segment_index=None, target_version=request.target_version,
                       category="character_asset", provider=self.provider_key, model=request.model, mode="image", request=body,
                       prompt_sha=None, fingerprint=reservation.fingerprint, transaction_id=reservation.id, brief_sha=None,
                       plan_sha=None, estimate=self.estimate_cost(request), asset_id=request.params.get("asset_id"),
                       synthetic=self._synthetic(request.project))
        try:
            client = self._client()
            self._balance_check(client, uid, self.estimate_cost(request))
            urls = []
            for aid in request.params.get("input_asset_ids") or []:
                u, _, _ = ensure_uploaded(self.studio, client, self.reg, request.project,
                                          {"ref": aid, "source": "asset", "media": "image", "field": "first_frame_url",
                                           "type": "character_sheet"}, model=self.model,
                                          synthetic=self._synthetic(request.project))
                urls.append(u)
            if urls:
                body["input"]["image_input"] = urls
        except (UploadError, credentials.CredentialError, RevanaApiError, RevanaAmbiguous, TransportError) as e:
            T.move(self.studio, uid, "failed", "preparation failed", error_message=str(e)[:500])
            raise ProviderFailure(f"not submitted: {credentials.redact(str(e))}", actual_cost=0)
        T.move(self.studio, uid, "submitting", "sending create-task", request_json=json.dumps(body))
        try:
            task_id = client.create_task(to_wire(body, self.estimate_cost(request)))
        except RevanaApiError as e:
            T.move(self.studio, uid, "rejected", "rejected", error_code=str(e.api_code), error_message=str(e)[:500])
            raise ProviderFailure(f"rejected by the provider: {e}", actual_cost=0)
        except RevanaAmbiguous as e:
            T.move(self.studio, uid, "uncertain", str(e)[:500])
            raise ProviderUncertain(str(e), task_uid=uid)
        T.move(self.studio, uid, "submitted", "task id stored", provider_task_id=task_id)
        return self._follow(uid, output_path, self._finish_image)

    def resume(self, uid, output_path):
        t = T.get(self.studio, uid)
        if t["state"] in ("succeeded", "download_failed"):
            return self._finish_image(uid, output_path)
        return self._follow(uid, output_path, self._finish_image)

    def _finish_image(self, uid, output_path):
        t = T.get(self.studio, uid)
        res = json.loads(json.loads(t["result_json"] or "{}").get("resultJson") or "{}") if t["result_json"] else {}
        urls = res.get("resultUrls") or []
        output_path = Path(output_path)
        if not urls:
            T.move(self.studio, uid, "download_failed", "no result URL")
            raise ProviderPending("no result URL yet", task_uid=uid)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fetch_result(self._client(), self._transport, urls[0], output_path, reg=self.reg)
        except (TransportError, RevanaApiError, RevanaAmbiguous) as e:
            T.move(self.studio, uid, "download_failed", credentials.redact(str(e))[:300])
            raise ProviderPending(f"download failed ({e.code})", task_uid=uid)
        data = output_path.read_bytes()
        truncated = ((data[:4] == b"\x89PNG" and b"IEND" not in data[-12:])
                     or (data[:2] == b"\xff\xd8" and not data.rstrip(b"\x00").endswith(b"\xff\xd9")))
        if image_size(output_path) is None or truncated:  # a cut-off download still has a valid header
            output_path.replace(output_path.with_suffix(".corrupt"))
            T.move(self.studio, uid, "download_failed", "not a valid PNG/JPEG; quarantined")
            raise ProviderPending("downloaded image invalid", task_uid=uid)
        from ..validation import file_sha256
        T.move(self.studio, uid, "downloaded", "image downloaded", output_path=str(output_path),
               output_sha256=file_sha256(output_path))
        self._record(uid, "generated")
        return GenerationResult(output_path, actual_cost=t["credits_consumed"], external_task_id=t["provider_task_id"])


class RevanaMusicProvider(_RevanaBase):
    """Instrumental background music (Suno V6 via Revana, custom mode). Called ONLY through
    studio.pipeline.generate_music. One request returns several variations; every one is downloaded."""
    name = "revana-music"
    MIN_AUDIO_BYTES = 50_000   # a music track is minutes long; smaller means a broken download

    def __init__(self, studio, *, model="suno-v6", **kw):
        super().__init__(studio, **kw)
        self.model = model

    def capability_profile(self):
        return registry.profile(self.reg, self.model, today=self.studio.now().date())

    def _body(self, request):
        m = registry.model(self.reg, request.model)
        f, p, prob = m["fields"], request.params, []
        if request.model != self.model:
            prob.append("model differs from the provider's model")
        style, title = str(p.get("style", "")).strip(), str(p.get("title", "")).strip()
        if not style or len(style) > f["style"]["max_chars"]:
            prob.append("style missing or over the documented length")
        if not title or len(title) > f["title"]["max_chars"]:
            prob.append("title missing or over the documented length")
        dur = p.get("duration")
        if dur is not None and not (f["duration"]["min"] <= dur <= f["duration"]["max"]):
            prob.append("duration outside the documented range")
        inp = {"instrumental": True, "title": title, "style": style}
        if dur is not None:
            inp["duration"] = dur
        if p.get("negative_tags"):
            inp["negative_tags"] = str(p["negative_tags"])
        return prob, {"model": request.model, "input": inp}

    def describe(self, request):
        _, body = self._body(request)
        return {"what": f"background music '{body['input']['title']}' (instrumental)", "duration": body["input"].get("duration"),
                "mode": "music", "usd": round((self.estimate_cost(request) or 0) * float(
                    self.reg["credit_price"]["usd_per_credit_approx"]), 2)}

    def estimate_cost(self, request):
        prob, _ = self._body(request)
        if prob:
            return None
        est, _ = registry.estimate_music_credits(self.reg, request.model)
        return est["credits"] if est else None

    def _submit(self, request, output_path, reservation):
        prob, body = self._body(request)
        if prob:
            raise ProviderFailure("request invalid: " + "; ".join(prob), actual_cost=0)
        uid = T.create(self.studio, project=request.project, segment_index=None, target_version=request.target_version,
                       # shortcut: provider_tasks.category has no 'music' value (CHECK constraint); mode='music' marks
                       # these rows. Add a category in a schema migration if music becomes routine.
                       category="character_asset", provider="revana", model=request.model, mode="music", request=body,
                       prompt_sha=None, fingerprint=reservation.fingerprint, transaction_id=reservation.id, brief_sha=None,
                       plan_sha=None, estimate=self.estimate_cost(request), asset_id=request.params.get("title"),
                       synthetic=self._synthetic(request.project))
        try:
            client = self._client()
            self._balance_check(client, uid, self.estimate_cost(request))
        except (credentials.CredentialError, RevanaApiError, RevanaAmbiguous, TransportError) as e:
            T.move(self.studio, uid, "failed", "preparation failed", error_message=str(e)[:500])
            raise ProviderFailure(f"not submitted: {credentials.redact(str(e))}", actual_cost=0)
        T.move(self.studio, uid, "submitting", "sending create-task", request_json=json.dumps(body))
        try:
            task_id = client.create_task(to_wire(body, self.estimate_cost(request)))
        except RevanaApiError as e:
            T.move(self.studio, uid, "rejected", "rejected", error_code=str(e.api_code), error_message=str(e)[:500])
            raise ProviderFailure(f"rejected by the provider: {e}", actual_cost=0)
        except RevanaAmbiguous as e:
            T.move(self.studio, uid, "uncertain", str(e)[:500])
            raise ProviderUncertain(str(e), task_uid=uid)
        T.move(self.studio, uid, "submitted", "task id stored", provider_task_id=task_id)
        return self._follow(uid, output_path, self._finish_music)

    def resume(self, uid, output_path):
        t = T.get(self.studio, uid)
        if t["state"] in ("succeeded", "download_failed"):
            return self._finish_music(uid, output_path)
        return self._follow(uid, output_path, self._finish_music)

    @staticmethod
    def track_urls(result_json):
        """Audio links from a stored success record."""
        return json.loads(json.loads(result_json or "{}").get("resultJson") or "{}").get("resultUrls") or []

    def _finish_music(self, uid, output_path):
        t = T.get(self.studio, uid)
        urls = self.track_urls(t["result_json"]) if t["result_json"] else []
        output_path = Path(output_path)
        if not urls:
            T.move(self.studio, uid, "download_failed", "no audio URL")
            raise ProviderPending("no audio URL yet", task_uid=uid)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        files = []
        for n, url in enumerate(urls, 1):
            dest = output_path.with_name(f"{output_path.stem}-{n}.mp3")
            try:
                fetch_result(self._client(), self._transport, url, dest, reg=self.reg)
            except (TransportError, RevanaApiError, RevanaAmbiguous) as e:
                T.move(self.studio, uid, "download_failed", credentials.redact(str(e))[:300])
                raise ProviderPending(f"download failed ({e.code})", task_uid=uid)
            head = dest.read_bytes()[:3]
            if dest.stat().st_size < self.MIN_AUDIO_BYTES or not (head == b"ID3" or head[:1] == b"\xff"):
                dest.replace(dest.with_suffix(".corrupt"))
                T.move(self.studio, uid, "download_failed", "not a valid MP3; quarantined")
                raise ProviderPending("downloaded audio invalid", task_uid=uid)
            files.append(dest)
        from ..validation import file_sha256
        T.move(self.studio, uid, "downloaded", f"{len(files)} track(s) downloaded", output_path=str(files[0]),
               output_sha256=file_sha256(files[0]))
        self._record(uid, "generated")
        return GenerationResult(files[0], actual_cost=t["credits_consumed"], external_task_id=t["provider_task_id"])


class RevanaSpeechProvider(RevanaMusicProvider):
    """ElevenLabs v4 text-to-speech via Revana (target voice samples, OD-058). Same submit/download path as music;
    called ONLY through studio.pipeline.generate_music(..., subdir="speech")."""
    name = "revana-speech"
    MIN_AUDIO_BYTES = 5_000    # a one-line speech take can be ~2 s (~40 KB)

    def __init__(self, studio, *, model="elevenlabs-v4", **kw):
        super().__init__(studio, model=model, **kw)

    def _body(self, request):
        m = registry.model(self.reg, request.model)
        f, p, prob = m["fields"], request.params, []
        if request.model != self.model:
            prob.append("model differs from the provider's model")
        text, voice = str(p.get("text", "")).strip(), p.get("voice")
        if not text or len(text) > f["text"]["max_chars"]:
            prob.append("text missing or over the documented length")
        if voice not in f["voice"]["values"]:
            prob.append("voice is not one of the documented presets")
        inp = {"text": text, "voice": f["voice"]["values"].get(voice, voice)}
        prob += [f"{k} is not offered by Revana" for k in ("stability", "similarity_boost") if p.get(k) is not None]
        return prob, {"model": request.model, "input": inp}

    def describe(self, request):
        _, body = self._body(request)
        return {"what": f"speech sample, voice {request.params.get('voice')} ({len(body['input']['text'])} characters)",
                "duration": None, "mode": "speech", "usd": round((self.estimate_cost(request) or 0) * float(
                    self.reg["credit_price"]["usd_per_credit_approx"]), 2)}

    def estimate_cost(self, request):
        prob, body = self._body(request)
        if prob:
            return None
        pr = registry.model(self.reg, request.model).get("pricing") or {}
        ok, _ = registry.pricing_fresh(self.reg, self.studio.now().date(), pr)
        if not ok or pr.get("per_1000_chars") is None:
            return None
        return math.ceil(round(pr["per_1000_chars"] * len(body["input"]["text"]) / 10, 6)) / 100


class RevanaVoiceTakeProvider(_RevanaBase):
    """A voice-only take (owner 2026-12-13, Reunion: Keisha's closing narration in the very voice the video model gave
    her on screen). Seedance in multimodal reference mode with the character's valid reference image(s) and voice
    sample(s); only the take's SOUND is used, mixed in the final edit; its picture is never footage. Called ONLY
    through studio.pipeline.generate_music(..., subdir="speech", ext="mp4")."""
    name = "revana-voice-take"

    def __init__(self, studio, *, model=registry.PREFERRED_VIDEO_MODEL, **kw):
        super().__init__(studio, **kw)
        self.model = model

    def capability_profile(self):
        return registry.profile(self.reg, self.model, today=self.studio.now().date())

    @staticmethod
    def _slots(p):
        return ([{"ref": a, "source": "asset", "media": "image", "field": "reference_image_urls",
                  "type": "character_sheet"} for a in p.get("image_asset_ids") or []]
                + [{"ref": a, "source": "asset", "media": "audio", "field": "reference_audio_urls",
                    "type": "voice_sample"} for a in p.get("voice_asset_ids") or []])

    def _body(self, request):
        from ..continuity.approvals import asset_status
        from .uploads import probe, resolve_local
        f, p, prob = registry.model(self.reg, request.model)["fields"], request.params, []
        if request.model != self.model:
            prob.append("model differs from the provider's model")
        prompt = str(p.get("prompt", "")).strip()
        if not prompt or len(prompt) > f["prompt"]["max_chars"]:
            prob.append("prompt missing or over the documented length")
        if not p.get("voice_asset_ids"):
            prob.append("a voice take needs at least one voice sample")
        voice_secs = 0.0
        for s in self._slots(p):
            ok, why, _ = asset_status(self.studio, request.project, s["ref"])
            if not ok:   # only owner-approved or OD-028-valid references ever leave the computer
                prob.append(why)
            elif s["media"] == "audio":
                try:
                    voice_secs += float(probe(resolve_local(self.studio, request.project, s)[0]).get("duration") or 0)
                except UploadError as e:
                    prob.append(str(e))
        if voice_secs > f["reference_audio_urls"]["total_seconds_max"]:
            prob.append("voice samples are longer in total than the documented maximum")
        inp = {"prompt": prompt, "resolution": p.get("resolution", "480p"), "aspect_ratio": p.get("aspect_ratio", "9:16"),
               "duration": p.get("duration"), "generate_audio": True}
        for s in self._slots(p):
            inp.setdefault(s["field"], []).append(f"local:{s['ref']}")
        prob += registry.validate_video_input(self.reg, request.model, inp)
        return prob, {"model": request.model, "input": inp}

    def describe(self, request):
        _, body = self._body(request)
        inp = body["input"]
        return {"what": f"voice-only take '{request.params.get('title', '')}' (sound used, picture discarded)",
                "duration": inp.get("duration"), "resolution": inp["resolution"], "aspect_ratio": inp["aspect_ratio"],
                "mode": "voice_take", "references": f"{len(self._slots(request.params))} reference(s)",
                "usd": round((self.estimate_cost(request) or 0) * float(self.reg["credit_price"]["usd_per_credit_approx"]), 2)}

    def estimate_cost(self, request):
        prob, body = self._body(request)
        if prob:
            return None
        est, _ = registry.estimate_video_credits(self.reg, request.model, resolution=body["input"]["resolution"],
                                                 duration=body["input"]["duration"], today=self.studio.now().date())
        return est["credits"] if est else None

    def _submit(self, request, output_path, reservation):
        prob, body = self._body(request)
        if prob:
            raise ProviderFailure("request invalid: " + "; ".join(prob), actual_cost=0)
        if T.for_transaction(self.studio, reservation.id):
            raise ProviderFailure("this reservation already has a provider task; refusing a second submission",
                                  actual_cost=0)
        uid = T.create(self.studio, project=request.project, segment_index=None, target_version=request.target_version,
                       # shortcut: provider_tasks.category has no audio value (CHECK constraint); mode marks these rows
                       category="character_asset", provider="revana", model=request.model, mode="voice_take", request=body,
                       prompt_sha=None, fingerprint=reservation.fingerprint, transaction_id=reservation.id, brief_sha=None,
                       plan_sha=None, estimate=self.estimate_cost(request), asset_id=request.params.get("title"),
                       synthetic=self._synthetic(request.project))
        try:
            client = self._client()
            self._balance_check(client, uid, self.estimate_cost(request))
            for s in self._slots(request.params):
                url, _, _ = ensure_uploaded(self.studio, client, self.reg, request.project, s, model=self.model,
                                            synthetic=self._synthetic(request.project))
                body["input"][s["field"]] = [url if x == f"local:{s['ref']}" else x for x in body["input"][s["field"]]]
        except (UploadError, credentials.CredentialError, RevanaApiError, RevanaAmbiguous, TransportError) as e:
            T.move(self.studio, uid, "failed", "preparation failed before submission", error_message=str(e)[:500])
            raise ProviderFailure(f"not submitted: {credentials.redact(str(e))}", actual_cost=0)
        T.move(self.studio, uid, "submitting", "sending create-task (never retried automatically)",
               request_json=json.dumps(body))
        try:
            task_id = client.create_task(to_wire(body, self.estimate_cost(request)))
        except RevanaApiError as e:
            T.move(self.studio, uid, "rejected", "rejected", error_code=str(e.api_code), error_message=str(e)[:500])
            raise ProviderFailure(f"rejected by the provider: {e}", actual_cost=0)
        except RevanaAmbiguous as e:
            T.move(self.studio, uid, "uncertain", str(e)[:500])
            raise ProviderUncertain(str(e), task_uid=uid)
        T.move(self.studio, uid, "submitted", "task id stored", provider_task_id=task_id)
        return self._follow(uid, output_path, self._finish_take)

    def resume(self, uid, output_path):
        t = T.get(self.studio, uid)
        if t["state"] in ("succeeded", "download_failed"):
            return self._finish_take(uid, output_path)
        return self._follow(uid, output_path, self._finish_take)

    def _finish_take(self, uid, output_path):
        t = T.get(self.studio, uid)
        res = json.loads(json.loads(t["result_json"] or "{}").get("resultJson") or "{}") if t["result_json"] else {}
        urls = res.get("resultUrls") or []
        dest = Path(output_path).with_name(f"{Path(output_path).stem}-1.mp4")   # generate_music's -<k> naming
        if not urls:
            T.move(self.studio, uid, "download_failed", "no result URL")
            raise ProviderPending("no result URL yet", task_uid=uid)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            fetch_result(self._client(), self._transport, urls[0], dest, reg=self.reg)
        except (TransportError, RevanaApiError, RevanaAmbiguous) as e:
            T.move(self.studio, uid, "download_failed", credentials.redact(str(e))[:300])
            raise ProviderPending(f"download failed ({e.code})", task_uid=uid)
        tech = technical_check(dest, requested=json.loads(t["request_json"])["input"])
        if any(i.startswith(("file missing", "not decodable", "no video")) for i in tech["issues"]):
            dest.replace(dest.with_suffix(".corrupt"))
            T.move(self.studio, uid, "download_failed", "downloaded file is not a valid video; quarantined",
                   technical_json=json.dumps(tech))
            raise ProviderPending("downloaded file was corrupt; retry the download", task_uid=uid)
        from ..validation import file_sha256
        T.move(self.studio, uid, "downloaded", "voice take downloaded", output_path=str(dest),
               output_sha256=file_sha256(dest), technical_json=json.dumps(tech))
        self._record(uid, "generated")
        return GenerationResult(dest, actual_cost=t["credits_consumed"], external_task_id=t["provider_task_id"])


class RevanaSeparationProvider(_RevanaBase):
    """Split a registered audio asset into voice and music (Suno Vocal Split via Revana; sound effects are not a separate file). Called ONLY through
    studio.pipeline.separate_audio. Owner request 2026-12-02: remove background music outside the bar."""
    name = "revana-separation"

    def __init__(self, studio, *, model="suno-vocal-split", **kw):
        super().__init__(studio, **kw)
        self.model = model

    def capability_profile(self):
        return registry.profile(self.reg, self.model, today=self.studio.now().date())

    def _slot(self, request):
        return {"ref": request.params.get("input_asset_id"), "source": "asset", "media": "audio",
                "field": "audio_urls", "rules_field": "audio_urls", "type": "audio_source"}

    def _seconds(self, request):
        from .uploads import probe, resolve_local
        path, _ = resolve_local(self.studio, request.project, self._slot(request))
        return float(probe(path).get("duration") or 0), path

    def _body(self, request):
        from .uploads import validate_file
        m = registry.model(self.reg, request.model)
        f, p, prob = m["fields"], request.params, []
        if request.model != self.model:
            prob.append("model differs from the provider's model")
        try:
            secs, path = self._seconds(request)
            prob += validate_file(path, "audio", f["audio_urls"])
        except UploadError as e:
            secs, prob = 0.0, prob + [str(e)]
        return prob, {"model": request.model, "input": {}}, secs

    def describe(self, request):
        _, _, secs = self._body(request)
        return {"what": f"audio separation of {request.params.get('input_asset_id')} (voice / music)",
                "duration": round(secs, 2), "mode": "audio_separation",
                "usd": round((self.estimate_cost(request) or 0) * float(self.reg["credit_price"]["usd_per_credit_approx"]), 2)}

    def estimate_cost(self, request):
        prob, _, secs = self._body(request)
        if prob:
            return None
        est, _ = registry.estimate_music_credits(self.reg, request.model)   # one price per track, any length
        return est["credits"] if est else None

    def _submit(self, request, output_path, reservation):
        prob, body, _ = self._body(request)
        if prob:
            raise ProviderFailure("request invalid: " + "; ".join(prob), actual_cost=0)
        uid = T.create(self.studio, project=request.project, segment_index=None, target_version=request.target_version,
                       # shortcut: provider_tasks.category has no audio value (CHECK constraint); mode marks these rows
                       category="character_asset", provider="revana", model=request.model,
                       mode=request.params.get("category", "audio_separation"),
                       request=body, prompt_sha=None, fingerprint=reservation.fingerprint, transaction_id=reservation.id,
                       brief_sha=None, plan_sha=None, estimate=self.estimate_cost(request),
                       asset_id=request.params.get("input_asset_id") or request.params.get("input_path"), synthetic=self._synthetic(request.project))
        try:
            client = self._client()
            self._balance_check(client, uid, self.estimate_cost(request))
            url, _, _ = ensure_uploaded(self.studio, client, self.reg, request.project, self._slot(request),
                                        model=self.model, synthetic=self._synthetic(request.project))
            body["input"][getattr(self, "_url_field", "audio_url")] = url
        except (UploadError, credentials.CredentialError, RevanaApiError, RevanaAmbiguous, TransportError) as e:
            T.move(self.studio, uid, "failed", "preparation failed", error_message=str(e)[:500])
            raise ProviderFailure(f"not submitted: {credentials.redact(str(e))}", actual_cost=0)
        T.move(self.studio, uid, "submitting", "sending create-task", request_json=json.dumps(body))
        try:
            task_id = client.create_task(to_wire(body, self.estimate_cost(request)))
        except RevanaApiError as e:
            T.move(self.studio, uid, "rejected", "rejected", error_code=str(e.api_code), error_message=str(e)[:500])
            raise ProviderFailure(f"rejected by the provider: {e}", actual_cost=0)
        except RevanaAmbiguous as e:
            T.move(self.studio, uid, "uncertain", str(e)[:500])
            raise ProviderUncertain(str(e), task_uid=uid)
        T.move(self.studio, uid, "submitted", "task id stored", provider_task_id=task_id)
        return self._follow(uid, output_path, self._finish)

    def resume(self, uid, output_path):
        t = T.get(self.studio, uid)
        if t["state"] in ("succeeded", "download_failed"):
            return self._finish(uid, output_path)
        return self._follow(uid, output_path, self._finish)

    @staticmethod
    def stems(result_json):
        """[(layer, url)] from resultJson.resultUrls, named by resultObject.layers_data (same order, documented)."""
        rec = json.loads(result_json or "{}")
        rj = json.loads(rec.get("resultJson") or "{}") or {}
        urls = rj.get("resultUrls") or []
        layers = (rj.get("resultObject") or rec.get("resultObject") or {}).get("layers_data") or []
        if len(layers) != len(urls):
            layers = [f"layer{n}" for n in range(1, len(urls) + 1)]
        return list(zip(layers, urls))

    def _finish(self, uid, output_path):
        t = T.get(self.studio, uid)
        stems = self.stems(t["result_json"]) if t["result_json"] else []
        output_path = Path(output_path)
        if not stems:
            T.move(self.studio, uid, "download_failed", "no stem URL")
            raise ProviderPending("no stem URL yet", task_uid=uid)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        files = []
        for layer, url in stems:
            ext = Path(urlparse(url).path).suffix.lower() or output_path.suffix
            dest = output_path.with_name(f"{output_path.stem}-{layer}{ext}")
            try:
                fetch_result(self._client(), self._transport, url, dest, reg=self.reg)
            except (TransportError, RevanaApiError, RevanaAmbiguous) as e:
                T.move(self.studio, uid, "download_failed", credentials.redact(str(e))[:300])
                raise ProviderPending(f"download failed ({e.code})", task_uid=uid)
            head = dest.read_bytes()[:4]
            if dest.stat().st_size < 1000 or not (head == b"RIFF" or head[:3] == b"ID3" or head[:1] == b"\xff"):
                dest.replace(dest.with_suffix(".corrupt"))
                T.move(self.studio, uid, "download_failed", "not a valid WAV/MP3; quarantined")
                raise ProviderPending("downloaded audio invalid", task_uid=uid)
            files.append(dest)
        from ..validation import file_sha256
        T.move(self.studio, uid, "downloaded", f"{len(files)} stem(s) downloaded", output_path=str(files[0]),
               output_sha256=file_sha256(files[0]))
        self._record(uid, "generated")
        return GenerationResult(files[0], actual_cost=t["credits_consumed"], external_task_id=t["provider_task_id"])


class RevanaUpscaleProvider(RevanaSeparationProvider):
    """Upscale one finished clip (Revana Upscaler). Called ONLY through
    studio.pipeline.upscale_video. Owner request 2026-12-21: the Dale ad clips at 1080p."""
    name = "revana-upscale"

    def __init__(self, studio, *, model="video-upscaler", **kw):
        super().__init__(studio, model=model, **kw)

    def _slot(self, request):
        return {"ref": request.params.get("input_path"), "source": "delivered clip to upscale", "media": "video",
                "field": "video_urls", "rules_field": "video_urls", "type": "upscale_source"}

    def _body(self, request):
        from .uploads import validate_file
        m = registry.model(self.reg, request.model)
        f, prob = m["fields"], []
        if request.model != self.model:
            prob.append("model differs from the provider's model")
        res = request.params.get("resolution", "1080p")
        if res not in f["resolution"]["values"]:
            prob.append(f"resolution {res} not documented")
        try:
            secs, path = self._seconds(request)
            prob += validate_file(path, "video", f["video_urls"])
        except UploadError as e:
            secs, prob = 0.0, prob + [str(e)]
        return prob, {"model": request.model, "input": {"resolution": res}}, secs

    def describe(self, request):
        _, _, secs = self._body(request)
        return {"what": f"upscale of {request.params.get('input_path')} to {request.params.get('resolution', '1080p')}",
                "duration": round(secs, 2), "mode": "video_upscale",
                "usd": round((self.estimate_cost(request) or 0) * float(self.reg["credit_price"]["usd_per_credit_approx"]), 2)}

    def estimate_cost(self, request):
        prob, body, secs = self._body(request)
        if prob:
            return None
        est, _ = registry.estimate_upscale_credits(self.reg, request.model, seconds=secs,
                                                    resolution=body["input"]["resolution"])
        return est["credits"] if est else None

    def _submit(self, request, output_path, reservation):
        # same flow as separation; the uploaded URL goes in input.video_url instead of audio_url
        self._url_field = "video_url"
        return super()._submit(request, output_path, reservation)

    def _finish(self, uid, output_path):
        t = T.get(self.studio, uid)
        urls = [u for _, u in self.stems(t["result_json"])] if t["result_json"] else []
        output_path = Path(output_path)
        if not urls:
            T.move(self.studio, uid, "download_failed", "no result URL")
            raise ProviderPending("no result URL yet", task_uid=uid)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fetch_result(self._client(), self._transport, urls[0], output_path, reg=self.reg)
        except (TransportError, RevanaApiError, RevanaAmbiguous) as e:
            T.move(self.studio, uid, "download_failed", credentials.redact(str(e))[:300])
            raise ProviderPending(f"download failed ({e.code})", task_uid=uid)
        if output_path.stat().st_size < 1000 or output_path.read_bytes()[4:8] != b"ftyp":
            output_path.replace(output_path.with_suffix(".corrupt"))
            T.move(self.studio, uid, "download_failed", "not a valid MP4; quarantined")
            raise ProviderPending("downloaded video invalid", task_uid=uid)
        from ..validation import file_sha256
        T.move(self.studio, uid, "downloaded", "upscaled clip downloaded", output_path=str(output_path),
               output_sha256=file_sha256(output_path))
        self._record(uid, "generated")
        return GenerationResult(output_path, actual_cost=t["credits_consumed"], external_task_id=t["provider_task_id"])


__all__ = ["RevanaVideoProvider", "RevanaImageProvider", "RevanaMusicProvider", "RevanaSeparationProvider", "RevanaUpscaleProvider"]
_ = (datetime, timedelta)
