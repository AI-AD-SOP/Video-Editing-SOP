"""Model task lifecycle (sections 2, 5, 13): create -> route -> (dispatch | export | Claude) -> validate -> decide.

Nothing a model returns is executed or applied automatically. Every result, whatever its source (API, manual
ChatGPT import, Claude's own local work, simulated tests), goes through the same JSON-schema and role validation and
is stored with provider, model, snapshot, template version, source hashes, coverage, usage and cost. The controller
(Claude, deterministic code, or the owner where required) then records decisions per item.
"""

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

from .. import db
from ..errors import StudioError
from ..learning.store import is_production_root
from . import budget as B
from . import data_policy, router
from .bundle import build
from .providers import ProviderError, RawResponse
from .roles import ROLES
from .schemas import TEMPLATE_VERSION, schema_for, validate

PLAN_STALE_MINUTES = 30   # a ChatGPT-plan stream that has not finished by then was abandoned

STATUSES = ("created", "exported", "dispatched", "completed", "invalid", "refused", "failed", "uncertain", "blocked",
            "cancelled")


class ModelTaskError(StudioError):
    pass


def _sha(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, default=str).encode()).hexdigest()


def registry(root):
    p = Path(root) / "config" / "providers" / "openai.json"
    if not p.is_file():
        from .. import DEFAULT_ROOT
        p = Path(DEFAULT_ROOT) / "config" / "providers" / "openai.json"
    return json.loads(p.read_text(encoding="utf-8"))


def bundle_dir(studio, project, task_uid):
    if project and not project.startswith("_"):
        return Path(studio.root) / "projects" / project / "derived" / "models" / task_uid
    return Path(studio.root) / "derived" / "models" / task_uid      # research / cross-project tasks


def _set(studio, uid, status, detail=None):
    with db.transaction(studio.conn):
        old = studio.conn.execute("SELECT status FROM model_tasks WHERE uid=?", (uid,)).fetchone()["status"]
        studio.conn.execute("UPDATE model_tasks SET status=?, updated_at=?, detail=COALESCE(?, detail) WHERE uid=?",
                            (status, studio.now_iso(), detail, uid))
        studio.conn.execute("INSERT INTO model_task_events(task_uid, created_at, from_status, to_status, detail) "
                            "VALUES (?,?,?,?,?)", (uid, studio.now_iso(), old, status, detail))


def get_task(studio, uid):
    row = studio.conn.execute("SELECT * FROM model_tasks WHERE uid=?", (uid,)).fetchone()
    if row is None:
        raise ModelTaskError("NOT_FOUND", f"model task {uid} not found")
    d = dict(row)
    d["route"] = json.loads(d.pop("route_json"))
    d["data_categories"] = json.loads(d["data_categories"])
    return d


def load_bundle(studio, task):
    return json.loads((Path(studio.root) / task["bundle_ref"] / "bundle.json").read_text(encoding="utf-8"))


def new_model_task(studio, role, project, *, subject_ref, subject_sha256, items, images=(), specifics=(), factors=None,
                provider=None, model=None, synthetic=False, parent_task_uid=None, round_no=1, requested_mode=None,
                task_kind=None):
    """Build the bundle, compute the route and store the task. Makes NO model call."""
    if role not in ROLES:
        raise ModelTaskError("UNKNOWN_ROLE", role)
    if synthetic and is_production_root(studio.root):
        raise ModelTaskError("SYNTHETIC_IN_PRODUCTION", "synthetic model tasks may not enter the real studio")
    policy = router.load_policy(studio.root)
    rp = policy["roles"].get(role, {})
    if round_no > int(rp.get("max_rounds", 2)) + 1:
        raise ModelTaskError("ROUNDS_EXHAUSTED", f"{role}: at most {rp.get('max_rounds', 2)} review rounds after the first "
                             "(bounded; no open-ended debate)")
    availability = provider.available(studio) if provider is not None else {"available": False,
                                                                               "why": "no second model selected"}
    rt = router.route(policy, role, factors=factors, availability=availability, requested_mode=requested_mode,
                      task_kind=task_kind)
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM model_tasks").fetchone()["n"]
    uid = f"MT-{n:06d}"
    out = bundle_dir(studio, project, uid)
    b = build(root=studio.root, out_dir=out, task_uid=uid, role=role, project=project, items=items, images=images,
              specifics=specifics)
    fp = _sha([role, subject_sha256, b["bundle_sha256"], getattr(provider, "name", None), model, TEMPLATE_VERSION])
    with db.transaction(studio.conn):
        now = studio.now_iso()
        studio.conn.execute(
            "INSERT INTO model_tasks(id, uid, created_at, updated_at, synthetic, project, role, subject_ref, "
            "subject_sha256, route_json, provider, model, template_version, bundle_ref, bundle_sha256, data_categories, "
            "status, round_no, parent_task_uid, fingerprint) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n, uid, now, now, int(synthetic), project, role, subject_ref, subject_sha256, json.dumps(rt),
             getattr(provider, "name", "none"), model, TEMPLATE_VERSION,
             str(out.relative_to(studio.root)).replace("\\", "/"), b["bundle_sha256"], json.dumps(b["categories"]),
             "blocked" if rt["blocked"] else "created", round_no, parent_task_uid, fp))
    return get_task(studio, uid)


def cached_result(studio, task):
    """A valid result of an identical earlier task (same subject version, bundle, model, template): reused as ADVICE."""
    row = studio.conn.execute(
        "SELECT r.uid FROM model_results r JOIN model_tasks t ON t.uid = r.task_uid WHERE t.fingerprint=? AND "
        "t.uid != ? AND r.schema_valid=1 ORDER BY r.id DESC LIMIT 1", (task["fingerprint"], task["uid"])).fetchone()
    return get_result(studio, row["uid"]) if row else None


def cost_notice(studio, task, est, model):
    spent = B.ReasoningBudget(studio).summary(task["project"]).get("project_spent_usd")
    n = {"what": f"{task['role']} for {task['project']} ({task['subject_ref']})", "provider": task["provider"],
         "model": model, "estimated_max_usd": est["usd_max"] if est else None, "basis": est["basis"] if est else None,
         "project_spent_usd": spent, "round": task["round_no"]}
    msg = (f"[model cost notice] {n['what']} with {model}. Estimated maximum: ${n['estimated_max_usd']}. "
           f"Project model spending so far: ${spent}. Round {task['round_no']}.")
    getattr(studio, "notify", print)(msg)
    return n


def _notice(studio, task_uid, notice, outcome):
    with db.transaction(studio.conn):
        studio.conn.execute("INSERT INTO model_cost_notices(created_at, task_uid, notice_json, outcome) VALUES (?,?,?,?)",
                            (studio.now_iso(), task_uid, json.dumps(notice, default=str), outcome))


def dispatch(studio, task_uid, provider, *, model, max_output_tokens, effort=None):
    """Send ONE request (never retried automatically). Requires: route allows the second model, owner data grant,
    reasoning budget (paid providers), unchanged bundle. Simulated providers skip the budget (no charge)."""
    task = get_task(studio, task_uid)
    if task["status"] != "created":
        raise ModelTaskError("NOT_DISPATCHABLE", f"{task_uid} is {task['status']}")
    if task["route"]["mode"] in ("claude_only", "deterministic_only"):
        raise ModelTaskError("ROUTED_TO_CLAUDE", f"routing chose {task['route']['mode']}: {task['route']['reason']}")
    if provider.synthetic and is_production_root(studio.root):
        raise ModelTaskError("SYNTHETIC_IN_PRODUCTION", "simulated providers cannot be used in the real studio")
    bundle = load_bundle(studio, task)
    if bundle["bundle_sha256"] != task["bundle_sha256"]:
        raise ModelTaskError("BUNDLE_CHANGED", "the evidence bundle changed after the task was created")
    data_policy.check(studio, task["project"], provider.name, bundle["categories"])
    hit = cached_result(studio, task)
    if hit:
        _set(studio, task_uid, "completed", f"reused {hit['uid']} (identical task; advisory)")
        return hit
    tx, est = None, None
    if getattr(provider, "plan_funded", False):
        tx = plan_reserve(studio, task, provider, model)
    elif not provider.synthetic:
        reg = registry(studio.root)
        entry = provider.model_entry(model)
        try:
            est = B.estimate_max(entry, text_chars=len(bundle["instructions"]) + len(json.dumps(bundle["schema"])) +
                                 sum(len(i["content"]) + 200 for i in bundle["items"]),
                                 images=[(im["width"] or 2048, im["height"] or 2048, im.get("detail", "high"))
                                         for im in bundle["images"]],
                                 max_output_tokens=max_output_tokens, image_tokens_fn=image_tokens_fn(reg, entry),
                                 long_context_threshold=reg.get("long_context_threshold_tokens"))
        except (ModelTaskError, ValueError) as e:
            est = None
            _set(studio, task_uid, "blocked", f"cost bound unknown: {e}")
            raise B.ReasoningBudgetBlocked("UNKNOWN_COST", f"the maximum cost cannot be bounded: {e}") from None
        notice = cost_notice(studio, task, est, model)
        try:
            tx = B.ReasoningBudget(studio).reserve(task_uid=task_uid, project=task["project"], provider=provider.name,
                                                   model=model, model_entry=entry, fingerprint=task["fingerprint"],
                                                   estimate=est, registry=reg)
        except B.ReasoningBudgetBlocked as e:
            _notice(studio, task_uid, notice, f"blocked:{e.code}")
            _set(studio, task_uid, "blocked", str(e))
            raise
        _notice(studio, task_uid, notice, "proceeding")
        B.ReasoningBudget(studio).mark(tx, "submitted")
    _set(studio, task_uid, "dispatched")
    settings = {"model": model, "max_output_tokens": max_output_tokens, "effort": effort}
    try:
        raw = provider.dispatch(studio, bundle, settings)
    except ProviderError as e:
        if tx:
            B.ReasoningBudget(studio).mark(tx, "uncertain" if e.charged is None else "failed", error=e.code)
        _set(studio, task_uid, "uncertain" if e.charged is None else "failed", str(e))
        _dispatch_record(studio, task_uid, provider, model, effort, settings, "error", e.code)
        raise
    _dispatch_record(studio, task_uid, provider, model, effort, settings, raw.status, None, raw.latency_seconds)
    if tx and getattr(provider, "plan_funded", False):
        B.ReasoningBudget(studio).mark(tx, "completed", actual_usd=0, usage=raw.usage)
    elif tx:
        entry = provider.model_entry(model)
        actual = B.actual_cost(entry, raw.usage) if raw.usage else None
        B.ReasoningBudget(studio).mark(tx, "completed", actual_usd=actual, usage=raw.usage)
    return ingest(studio, task_uid, raw, source="simulated" if provider.synthetic else "api", provider=provider.name,
                  model=model)


def _dispatch_record(studio, task_uid, provider, model, effort, settings, outcome, error, latency=None):
    with db.transaction(studio.conn):
        studio.conn.execute("INSERT INTO model_dispatches(task_uid, created_at, provider, model, reasoning_effort, "
                            "settings_json, outcome, error, latency_seconds) VALUES (?,?,?,?,?,?,?,?,?)",
                            (task_uid, studio.now_iso(), provider.name, model, effort,
                             json.dumps({k: v for k, v in settings.items() if v is not None}), outcome, error, latency))


def plan_reserve(studio, task, provider, model):
    """ChatGPT plan usage: no API charge, but the plan allowance is finite and shared with the owner's own ChatGPT use.
    Studio call caps (config/providers/chatgpt_plan.json usage_policy) are enforced here; nothing is ever moved to the
    paid API. A notice is printed and stored like a cost notice ($0 API)."""
    from .chatgpt_plan import registry as plan_registry
    pol = plan_registry(studio.root)["usage_policy"]
    today = studio.today()
    q = ("SELECT COUNT(*) AS c FROM model_budget_transactions WHERE provider='openai_plan' AND "
         "substr(created_at,1,10)=? AND status != 'cancelled'")
    n_day = studio.conn.execute(q, (today,)).fetchone()["c"]
    n_proj = studio.conn.execute(q + " AND project=?", (today, task["project"])).fetchone()["c"]
    acct = _account_calls(studio)               # the same ChatGPT sign-in is shared by every studio on this computer
    n_day = max(n_day, sum(acct.get(today, {}).values()))
    n_proj = max(n_proj, acct.get(today, {}).get(task["project"], 0))
    # a plan call whose process died (killed, crashed) never leaves 'submitted' and would block every later call: past
    # PLAN_STALE_MINUTES it becomes 'uncertain' (held, never resubmitted for the same fingerprint) - eli5 SEG04 MT-000068
    cutoff = (datetime.fromisoformat(studio.now_iso()) - timedelta(minutes=PLAN_STALE_MINUTES)).isoformat()
    with db.transaction(studio.conn):
        studio.conn.execute("UPDATE model_budget_transactions SET status='uncertain', error=COALESCE(error, "
                            "'STALE_IN_FLIGHT'), updated_at=? WHERE provider='openai_plan' AND status IN "
                            "('reserved','submitted') AND created_at < ?", (studio.now_iso(), cutoff))
    busy = studio.conn.execute("SELECT COUNT(*) AS c FROM model_budget_transactions WHERE provider='openai_plan' AND "
                               "status IN ('reserved','submitted')").fetchone()["c"]
    notice = {"what": f"{task['role']} for {task['project']} ({task['subject_ref']})", "provider": "openai_plan",
              "model": model, "estimated_max_usd": 0, "funding": "ChatGPT plan allowance (no API charge)",
              "calls_today": n_day, "calls_today_project": n_proj}
    getattr(studio, "notify", print)(f"[model notice] {notice['what']} with {model} via your ChatGPT plan (no API "
                                     f"charge). Studio calls today: {n_day}/{pol['max_calls_per_day']}.")
    code = None
    if n_day >= pol["max_calls_per_day"]:
        code = "PLAN_DAILY_CAP"
    elif n_proj >= pol["max_calls_per_project_per_day"]:
        code = "PLAN_PROJECT_CAP"
    elif busy >= pol["max_concurrent"]:
        code = "CONCURRENCY"
    if code:
        _notice(studio, task["uid"], notice, f"blocked:{code}")
        _set(studio, task["uid"], "blocked", code)
        raise B.ReasoningBudgetBlocked(code, f"studio ChatGPT-plan call cap reached ({code}); Claude continues")
    _notice(studio, task["uid"], notice, "proceeding")
    with db.transaction(studio.conn):
        now = studio.now_iso()
        cur = studio.conn.execute(
            "INSERT INTO model_budget_transactions(created_at, updated_at, task_uid, project, provider, model, "
            "fingerprint, estimated_max_micro_usd, status, pricing_json, synthetic) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (now, now, task["uid"], task["project"], "openai_plan", model, task["fingerprint"], 0, "submitted",
             json.dumps({"funding": "chatgpt_plan"}), int(task["synthetic"])))
        tx = cur.lastrowid
    calls = _account_calls(studio)
    calls.setdefault(today, {})[task["project"]] = calls.get(today, {}).get(task["project"], 0) + 1
    _account_calls_path(studio).write_text(json.dumps({today: calls[today]}, indent=1), encoding="utf-8")
    return tx


def _account_calls_path(studio):
    from .chatgpt_plan import account_root
    p = account_root(studio.root) / "state" / "chatgpt_plan_calls.json"
    p.parent.mkdir(exist_ok=True)
    return p


def _account_calls(studio):
    p = _account_calls_path(studio)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def image_tokens_fn(reg, entry):
    rule = entry.get("image_tokens") or reg.get("image_tokens_default")

    def fn(w, h, detail):
        if not rule:
            raise ModelTaskError("UNKNOWN_IMAGE_COST", "no documented image-token rule for this model")
        if rule["method"] == "tiles":
            if detail == "low":
                return rule["base"]
            import math
            scale = min(1.0, rule["max_side"] / max(w, h))
            w2, h2 = w * scale, h * scale
            scale = min(1.0, rule["short_side"] / min(w2, h2))
            w2, h2 = w2 * scale, h2 * scale
            return rule["base"] + rule["per_tile"] * math.ceil(w2 / 512) * math.ceil(h2 / 512)
        if rule["method"] == "patches":
            import math
            patches = math.ceil(w / 32) * math.ceil(h / 32)
            return math.ceil(min(patches, rule["max_patches"]) * rule.get("multiplier", 1.0))
        if rule["method"] == "fixed_max":
            return rule["max_tokens"]
        raise ModelTaskError("UNKNOWN_IMAGE_COST", f"unknown image-token method {rule['method']}")
    return fn


def ingest(studio, task_uid, raw, *, source, provider, model):
    """Validate and store a raw response (any source)."""
    task = get_task(studio, task_uid)
    if raw.status == "refused":
        return _store(studio, task, source, provider, model, raw, None, ["model refused: " + str(raw.refusal)[:300]],
                      "refused")
    if raw.status != "completed":
        return _store(studio, task, source, provider, model, raw, None,
                      [f"incomplete response ({raw.incomplete_reason or raw.status}); never used"], "invalid")
    try:
        out = json.loads(raw.output_text or "")
    except ValueError:
        return _store(studio, task, source, provider, model, raw, None, ["response is not valid JSON"], "invalid")
    return submit_output(studio, task_uid, out, source=source, provider=provider, model=model, raw=raw)


def submit_output(studio, task_uid, output, *, source, provider, model, raw=None):
    """Validate a parsed output object against the role schema and role-specific rules, then store it."""
    from .integrations import validate_role
    task = get_task(studio, task_uid)
    if task["status"] not in ("created", "exported", "dispatched"):
        raise ModelTaskError("NOT_OPEN", f"{task_uid} is {task['status']}")
    if source == "simulated" and is_production_root(studio.root):
        raise ModelTaskError("SYNTHETIC_IN_PRODUCTION", "simulated results may not enter the real studio")
    problems = validate(output, schema_for(task["role"]))
    role_report = {}
    if not problems:
        role_report = validate_role(studio, task, load_bundle(studio, task), output)
        problems = role_report.get("problems", [])
    status = "completed" if not problems else "invalid"
    return _store(studio, task, source, provider, model, raw or RawResponse("completed"), output, problems, status,
                  role_report)


def _store(studio, task, source, provider, model, raw, output, problems, status, role_report=None):
    with db.transaction(studio.conn):
        n = studio.conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM model_results").fetchone()["n"]
        uid = f"MR-{n:06d}"
        studio.conn.execute(
            "INSERT INTO model_results(id, uid, created_at, task_uid, source, provider, model, model_snapshot, "
            "response_status, schema_valid, validation_json, output_json, usage_json, synthetic) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n, uid, studio.now_iso(), task["uid"], source, provider, model, raw.model_snapshot, raw.status,
             int(not problems and output is not None),
             json.dumps({"problems": problems, **(role_report or {})}, default=str),
             json.dumps(output, ensure_ascii=False) if output is not None else None, json.dumps(raw.usage or {}),
             int(task["synthetic"])))
    _set(studio, task["uid"], status, "; ".join(problems)[:500] if problems else f"result {uid}")
    return get_result(studio, uid)


def get_result(studio, uid):
    row = studio.conn.execute("SELECT * FROM model_results WHERE uid=?", (uid,)).fetchone()
    if row is None:
        raise ModelTaskError("NOT_FOUND", f"result {uid} not found")
    d = dict(row)
    d["validation"] = json.loads(d.pop("validation_json"))
    d["output"] = json.loads(d.pop("output_json")) if d.get("output_json") else None
    d["usage"] = json.loads(d.pop("usage_json"))
    return d


def results_for(studio, subject_ref=None, project=None):
    q = ("SELECT r.uid FROM model_results r JOIN model_tasks t ON t.uid = r.task_uid WHERE 1=1"
         + (" AND t.subject_ref=?" if subject_ref else "") + (" AND t.project=?" if project else "") + " ORDER BY r.id")
    return [get_result(studio, x["uid"]) for x in studio.conn.execute(q, [v for v in (subject_ref, project) if v])]


__all__ = ["new_model_task", "dispatch", "ingest", "submit_output", "get_task", "get_result", "results_for",
           "load_bundle", "registry", "ModelTaskError", "image_tokens_fn", "plan_reserve"]
