"""Cost-sensitive role routing (section 2). No blanket double review; deep reasoning where risk justifies it.

Modes
    claude_only                Claude (the controller, or a Claude agent) does the task; no model call.
    gpt_first_claude_review    GPT drafts; Claude reviews and decides (good for long, detailed drafting).
    claude_first_gpt_review    Claude drafts; GPT gives an independent critique.
    second_opinion             Claude's work stands unless the risk/disagreement trigger asks GPT for a second view.
    deterministic_only         Code alone (simple checks never consume model calls).

The route is computed from task risk factors and the owner-editable policy (config/model_routing.json). If the
second model is unavailable (disabled, no data authorization, no budget, no credential, Stage B not authorized), the
role's fallback applies: 'claude_path' = continue on the existing Claude/agent path (which was already sufficient
before Phase 10), 'pause' = stop with a blocker. A GPT review marked REQUIRED that is missing is never a pass.
"""

import json
from pathlib import Path

from .roles import ROLES

DEFAULT_POLICY = {
    "schema_version": 1,
    "second_model": "openai",
    "roles": {r: {"default_mode": ("claude_first_gpt_review" if v["deep"] else "claude_only"),
                  "fallback": v["fallback"], "gpt_required": False, "max_rounds": 2} for r, v in ROLES.items()},
    "risk_weights": {"hero_shot": 2, "identity_or_product_continuity": 2, "complex_dialogue": 2, "repair_boundary": 2,
                     "difficult_visual_transformation": 2, "repeated_failures": 3, "reviewer_disagreement": 3,
                     "evidence_gap": 1, "first_plan_version": 1},
    "thresholds": {"second_opinion_at": 2, "deep_review_at": 4},
    "deterministic_only_tasks": ["technical_measurement", "script_word_comparison", "budget_check",
                                 "schema_validation", "approval_binding", "file_hash_check"],
}
MODES = ("claude_only", "gpt_first_claude_review", "claude_first_gpt_review", "second_opinion", "deterministic_only")


def load_policy(root):
    p = Path(root) / "config" / "model_routing.json"
    if p.is_file():
        pol = json.loads(p.read_text(encoding="utf-8"))
        merged = json.loads(json.dumps(DEFAULT_POLICY))
        merged.update({k: v for k, v in pol.items() if k != "roles"})
        for r, v in (pol.get("roles") or {}).items():
            merged["roles"].setdefault(r, {}).update(v)
        return merged
    return json.loads(json.dumps(DEFAULT_POLICY))


def risk_score(policy, factors):
    w = policy["risk_weights"]
    hits = {k: v for k, v in (factors or {}).items() if v}
    score = 0
    for k, v in hits.items():
        score += w.get(k, 1) * (int(v) if isinstance(v, int) and not isinstance(v, bool) else 1)
    return score, sorted(hits)


def route(policy, role, *, factors=None, task_kind=None, availability=None, requested_mode=None):
    """Returns {"mode", "gpt", "reason", "max_rounds", "fallback", "available", "blocked"}."""
    if task_kind in policy["deterministic_only_tasks"]:
        return {"mode": "deterministic_only", "gpt": "none", "reason": f"{task_kind} is a deterministic check",
                "max_rounds": 0, "fallback": None, "available": None, "blocked": None, "risk": 0, "factors": []}
    if role not in ROLES:
        raise ValueError(f"unknown role {role}")
    rp = policy["roles"].get(role, {})
    score, hits = risk_score(policy, factors)
    th = policy["thresholds"]
    mode = requested_mode or rp.get("default_mode", "claude_only")
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode}")
    reason = f"policy default for {role}"
    if requested_mode is None:
        if score >= th["deep_review_at"]:
            mode = "claude_first_gpt_review" if mode == "claude_only" else mode
            reason = f"high risk ({score}: {', '.join(hits)}): independent second model review"
        elif score >= th["second_opinion_at"] and mode == "claude_only":
            mode = "second_opinion"
            reason = f"moderate risk ({score}: {', '.join(hits)}): selective second opinion"
        elif score == 0 and mode in ("claude_first_gpt_review", "second_opinion") and not rp.get("gpt_required"):
            mode = "claude_only"
            reason = "no risk factors: no second model call needed"
    gpt = "none" if mode == "claude_only" else ("required" if rp.get("gpt_required") else "advisory")
    av = availability or {"available": False, "why": "second model not checked"}
    blocked = None
    fallback = rp.get("fallback", "claude_path")
    if gpt != "none" and not av.get("available"):
        if gpt == "required" and fallback == "pause":
            blocked = f"required second-model review unavailable: {av.get('why')}"
        else:
            reason += f"; second model unavailable ({av.get('why')}): continuing on the Claude path"
            mode = "claude_only" if gpt == "advisory" or fallback == "claude_path" else mode
            gpt = "unavailable_" + gpt
    return {"mode": mode, "gpt": gpt, "reason": reason, "max_rounds": rp.get("max_rounds", 2), "fallback": fallback,
            "available": av, "blocked": blocked, "risk": score, "factors": hits}


__all__ = ["DEFAULT_POLICY", "load_policy", "route", "risk_score", "MODES"]
