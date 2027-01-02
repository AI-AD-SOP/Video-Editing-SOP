"""Separate reasoning budget and ledger (section 5). OpenAI charges are NOT Revana credits and NOT a ChatGPT subscription.

config/reasoning_budget.json (default: disabled, every limit 0 USD). Rules enforced before any paid model call:
  * paid_reasoning_enabled AND the process switch ALLOW_PAID_REASONING=true;
  * the config is authorized: limits equal an active owner decision (topic `reasoning_standing_limits`, exact values;
    Revana's OD-011 does NOT cover this provider) or the owner ran `studio reasoning budget-authorize`;
  * pricing for the exact model is documented and fresh (unknown or stale -> blocked);
  * a conservative MAXIMUM cost (all input at the uncached rate + images + max_output_tokens at the output rate,
    reasoning tokens included) fits per-request, project, day and month limits (reserved + actual);
  * attempt and concurrency caps; identical fingerprints already completed are reused, never re-bought;
  * an uncertain (possibly charged) request is held and never retried automatically.
Local limits cannot guarantee a provider-side invoice cap; the owner should also set limits in the provider account.
"""

import hashlib
import json
import math
from datetime import date
from pathlib import Path

from .. import db, human
from ..errors import StudioError

DEFAULT = {"paid_reasoning_enabled": False, "max_usd_per_request": 0, "max_usd_per_project": 0, "max_usd_per_day": 0,
           "max_usd_per_month": 0, "max_attempts_per_task": 2, "max_concurrent_requests": 1, "max_review_rounds": 3,
           "max_output_tokens_cap": 0}
LIMIT_KEYS = tuple(DEFAULT)


class ReasoningBudgetBlocked(StudioError):
    pass


def micro(usd):
    return int(math.ceil(float(usd) * 1_000_000))


def load_config(root):
    p = Path(root) / "config" / "reasoning_budget.json"
    cfg = dict(DEFAULT)
    if p.is_file():
        cfg.update({k: v for k, v in json.loads(p.read_text(encoding="utf-8")).items() if k in DEFAULT})
    return cfg


def config_sha(cfg):
    return hashlib.sha256(json.dumps({k: cfg[k] for k in LIMIT_KEYS}, sort_keys=True).encode()).hexdigest()


def owner_decision(root, cfg):
    p = Path(root) / "config" / "owner_decisions.json"
    if not p.is_file():
        return None
    for d in json.loads(p.read_text(encoding="utf-8")).get("decisions", []):
        if d.get("topic") == "reasoning_standing_limits" and d.get("status") == "active" and \
                {k: d.get("limits", {}).get(k) for k in LIMIT_KEYS} == {k: cfg[k] for k in LIMIT_KEYS}:
            return d
    return None


def authorize_subject(cfg):
    return f"reasoning-budget:{config_sha(cfg)}"


def authorize(studio, confirmation):
    cfg = load_config(studio.root)
    human.require(confirmation, authorize_subject(cfg))
    with db.transaction(studio.conn):
        studio.conn.execute("INSERT INTO model_budget_authorizations(created_at, config_sha256, channel, operator, nonce) "
                            "VALUES (?,?,?,?,?)", (studio.now_iso(), config_sha(cfg), confirmation.channel,
                                                   confirmation.operator, confirmation.nonce))


def authorized(studio, cfg):
    if not cfg["paid_reasoning_enabled"]:
        return True, "disabled (nothing to authorize)"
    d = owner_decision(studio.root, cfg)
    if d:
        return True, f"owner-decision:{d.get('id')}"
    row = studio.conn.execute("SELECT 1 FROM model_budget_authorizations WHERE config_sha256=?",
                              (config_sha(cfg),)).fetchone()
    return (True, "owner-terminal") if row else (False, "the reasoning limits were not set by the owner")


def pricing_fresh(model_entry, today, max_age):
    pr = (model_entry or {}).get("pricing") or {}
    try:
        age = (today - date.fromisoformat(pr["verified_on"])).days
    except (KeyError, TypeError, ValueError):
        return False, "pricing verification date unknown"
    if age > max_age:
        return False, f"pricing verified {age} days ago (max {max_age})"
    for k in ("input_per_1m", "output_per_1m"):
        if not isinstance(pr.get(k), (int, float)) or pr[k] <= 0:
            return False, f"pricing field {k} unknown"
    return True, f"verified {pr['verified_on']}"


def estimate_max(model_entry, *, text_chars, images, max_output_tokens, image_tokens_fn, long_context_threshold=None):
    """Conservative upper bound in USD. Text tokens assumed at <= 3 characters per token (English averages more);
    every input token at the uncached price (cache discounts are never assumed); all output (reasoning included) at
    the output price up to max_output_tokens."""
    pr = model_entry["pricing"]
    text_tokens = math.ceil(text_chars / 3) + 200
    img_tokens = sum(image_tokens_fn(w, h, detail) for (w, h, detail) in images)
    if long_context_threshold and text_tokens + img_tokens > long_context_threshold:
        lc = pr.get("long_context")
        if not lc:
            raise ValueError("input may exceed the long-context threshold and no long-context price is documented")
        pr = {**pr, **lc}       # the whole request is billed at the long-context rates
    usd = (text_tokens + img_tokens) / 1e6 * pr["input_per_1m"] + max_output_tokens / 1e6 * pr["output_per_1m"]
    return {"usd_max": round(usd, 6), "input_tokens_max": text_tokens + img_tokens, "image_tokens": img_tokens,
            "output_tokens_max": max_output_tokens,
            "basis": f"{text_tokens} text + {img_tokens} image tokens at ${pr['input_per_1m']}/1M (uncached) + "
                     f"{max_output_tokens} output tokens (reasoning included) at ${pr['output_per_1m']}/1M",
            "pricing_verified_on": pr["verified_on"], "pricing_source": pr.get("source")}


def actual_cost(model_entry, usage):
    pr = model_entry["pricing"]
    inp = int(usage.get("input_tokens") or 0)
    cached = int((usage.get("input_tokens_details") or {}).get("cached_tokens") or 0)
    out = int(usage.get("output_tokens") or 0)
    cached_rate = pr.get("cached_input_per_1m")
    if cached_rate is None:
        cached, cached_rate = 0, pr["input_per_1m"]
    return round((inp - cached) / 1e6 * pr["input_per_1m"] + cached / 1e6 * cached_rate + out / 1e6 * pr["output_per_1m"], 6)


class ReasoningBudget:
    def __init__(self, studio):
        self.studio, self.conn = studio, studio.conn

    def _spent(self, where, params):
        r = self.conn.execute(f"SELECT COALESCE(SUM(CASE WHEN status IN ('completed','failed','uncertain') "
                              f"THEN COALESCE(actual_micro_usd, estimated_max_micro_usd) WHEN status IN ('reserved',"
                              f"'submitted') THEN estimated_max_micro_usd ELSE 0 END), 0) AS s FROM "
                              f"model_budget_transactions WHERE {where}", params).fetchone()
        return r["s"]

    def check(self, *, task_uid, project, provider, model, model_entry, fingerprint, estimate, registry):
        cfg = load_config(self.studio.root)
        env = str(self.studio.environ.get("ALLOW_PAID_REASONING", "false")).lower() == "true"
        if not cfg["paid_reasoning_enabled"] or not env:
            return "PAID_REASONING_DISABLED", ("paid model calls are disabled (config/reasoning_budget.json and "
                                               "ALLOW_PAID_REASONING); use the manual export or the Claude path")
        ok, why = authorized(self.studio, cfg)
        if not ok:
            return "LIMITS_NOT_SET_BY_OWNER", why
        ok, why = pricing_fresh(model_entry, self.studio.now().date(), int(registry.get("pricing_max_age_days", 30)))
        if not ok:
            return "UNKNOWN_OR_STALE_PRICING", why
        if estimate is None:
            return "UNKNOWN_COST", "cost bound unknown"
        est = micro(estimate["usd_max"])
        if estimate["output_tokens_max"] > cfg["max_output_tokens_cap"]:
            return "OUTPUT_CAP", f"max_output_tokens {estimate['output_tokens_max']} > cap {cfg['max_output_tokens_cap']}"
        if est > micro(cfg["max_usd_per_request"]):
            return "OVER_REQUEST_LIMIT", f"${estimate['usd_max']} > ${cfg['max_usd_per_request']} per request"
        today, month = self.studio.today(), self.studio.today()[:7]
        for where, params, lim, name in (
                ("project=?", (project,), cfg["max_usd_per_project"], "project"),
                ("substr(created_at,1,10)=?", (today,), cfg["max_usd_per_day"], "day"),
                ("substr(created_at,1,7)=?", (month,), cfg["max_usd_per_month"], "month")):
            if self._spent(where, params) + est > micro(lim):
                return f"OVER_{name.upper()}_LIMIT", f"would exceed the {name} limit (${lim})"
        n = self.conn.execute("SELECT COUNT(*) AS c FROM model_budget_transactions WHERE task_uid=? AND status != "
                              "'cancelled'", (task_uid,)).fetchone()["c"]
        if n >= cfg["max_attempts_per_task"]:
            return "ATTEMPTS_EXHAUSTED", f"{n} attempts already made for {task_uid}"
        busy = self.conn.execute("SELECT COUNT(*) AS c FROM model_budget_transactions WHERE status IN "
                                 "('reserved','submitted')").fetchone()["c"]
        if busy >= cfg["max_concurrent_requests"]:
            return "CONCURRENCY", "another model request is in flight"
        held = self.conn.execute("SELECT 1 FROM model_budget_transactions WHERE fingerprint=? AND status='uncertain'",
                                 (fingerprint,)).fetchone()
        if held:
            return "UNCERTAIN_PENDING", "an identical request may already have been charged; it is never resubmitted"
        return None, "ok"

    def reserve(self, **kw):
        code, why = self.check(**kw)
        if code:
            raise ReasoningBudgetBlocked(code, why)
        with db.transaction(self.conn):
            now = self.studio.now_iso()
            cur = self.conn.execute(
                "INSERT INTO model_budget_transactions(created_at, updated_at, task_uid, project, provider, model, "
                "fingerprint, estimated_max_micro_usd, status, pricing_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (now, now, kw["task_uid"], kw["project"], kw["provider"], kw["model"], kw["fingerprint"],
                 micro(kw["estimate"]["usd_max"]), "reserved", json.dumps(kw["model_entry"]["pricing"])))
            return cur.lastrowid

    def mark(self, tx_id, status, *, actual_usd=None, usage=None, error=None):
        with db.transaction(self.conn):
            self.conn.execute("UPDATE model_budget_transactions SET status=?, actual_micro_usd=COALESCE(?, "
                              "actual_micro_usd), usage_json=COALESCE(?, usage_json), error=COALESCE(?, error), "
                              "updated_at=? WHERE id=?",
                              (status, micro(actual_usd) if actual_usd is not None else None,
                               json.dumps(usage) if usage is not None else None, error, self.studio.now_iso(), tx_id))

    def summary(self, project=None):
        cfg = load_config(self.studio.root)
        rows = [dict(r) for r in self.conn.execute("SELECT status, COUNT(*) AS n, COALESCE(SUM(actual_micro_usd),0) AS "
                                                   "actual, COALESCE(SUM(estimated_max_micro_usd),0) AS est FROM "
                                                   "model_budget_transactions GROUP BY status")]
        return {"config": cfg, "authorized": authorized(self.studio, cfg), "by_status": rows,
                "project_spent_usd": self._spent("project=?", (project,)) / 1e6 if project else None,
                "note": "local limits cannot guarantee a provider-side invoice cap; set limits in the provider "
                        "account too. Revana credits and ChatGPT subscriptions are separate."}


__all__ = ["ReasoningBudget", "ReasoningBudgetBlocked", "load_config", "estimate_max", "actual_cost", "authorize",
           "authorize_subject", "pricing_fresh", "DEFAULT"]
