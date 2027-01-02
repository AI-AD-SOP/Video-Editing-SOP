"""Automatic Claude-GPT collaboration (no copy and paste): one call per role, routed by risk.

    consult(studio, role, project, segment=..., plan_uid=..., ad_uid=..., factors=...)

1. Builds the minimal task bundle for the role (integrations builders: excerpts, not the whole project).
2. Routes it (router): no second model without risk; deterministic tasks never.
3. If GPT is warranted AND the owner's ChatGPT plan connection is available, dispatches it there with the owner's
   preferred model and reasoning effort (config/providers/chatgpt_plan.json); every gate still applies (data grants,
   commercial-use confirmation, call caps, validation).
4. Files the task under the project's local conversation record.
5. Returns the validated result for Claude (the controller) to decide on, or tells Claude to continue alone.

It NEVER uses the paid API adapter (that stays an optional, explicitly invoked fallback: `studio reasoning dispatch
--provider openai`), never substitutes another model, and never applies a result on its own.
"""

import json
from pathlib import Path

from . import conversations, data_policy, integrations as I, runner
from .budget import ReasoningBudgetBlocked
from .chatgpt_plan import ChatGPTPlanProvider, registry as plan_registry
from .data_policy import DataPolicyError
from .providers import ProviderError

BUILDERS = {
    "creative_director": lambda s, p, kw: I.build_plan_task(s, p["project"], "creative_director", **kw),
    "shot_planner": lambda s, p, kw: I.build_plan_task(s, p["project"], "shot_planner", **kw),
    "plan_reviewer": lambda s, p, kw: I.build_plan_task(s, p["project"], "plan_reviewer", **kw),
    "edit_reviewer": lambda s, p, kw: I.build_edit_review_task(s, p["project"], **kw),
    "continuity_reviewer": lambda s, p, kw: I.build_plan_task(s, p["project"], "continuity_reviewer", **kw),
    "prompt_specialist": lambda s, p, kw: I.build_prompt_task(s, p["project"], p["segment"], **kw),
    "visual_qc_reviewer": lambda s, p, kw: I.build_visual_qc_task(s, p["project"], p["segment"], **kw),
    "repair_reviewer": lambda s, p, kw: I.build_repair_task(s, p["plan_uid"], **{k: v for k, v in kw.items()
                                                                               if k != "factors"}),
    "reference_analyst": lambda s, p, kw: I.build_reference_task(s, p["ad_uid"], **{k: v for k, v in kw.items()
                                                                                  if k != "factors"}),
    "learning_reviewer": lambda s, p, kw: I.build_learning_task(s, p["project"], **{k: v for k, v in kw.items()
                                                                                  if k != "factors"}),
}


def consult(studio, role, project=None, *, segment=None, plan_uid=None, ad_uid=None, factors=None, provider=None,
            model=None, effort=None):
    prefs = plan_registry(studio.root)["owner_preferences"]
    prov = provider or ChatGPTPlanProvider(studio)
    model = model or prefs["model"]
    effort = effort or prefs["reasoning_effort"]
    task = BUILDERS[role](studio, {"project": project, "segment": segment, "plan_uid": plan_uid, "ad_uid": ad_uid},
                          {"provider": prov, "model": model, "factors": factors})
    conv = conversations.attach(studio, task["uid"])
    out = {"task": task["uid"], "conversation": conv, "route": task["route"], "result": None, "next": None}
    if task["status"] == "blocked":
        out["next"] = f"blocked: {task['route']['blocked']}"
        return out
    if task["route"]["mode"] in ("claude_only", "deterministic_only"):
        out["next"] = "continue on the Claude path (" + task["route"]["reason"] + ")"
        return out
    try:
        r = runner.dispatch(studio, task["uid"], prov, model=model, max_output_tokens=None, effort=effort)
    except (ProviderError, ReasoningBudgetBlocked, DataPolicyError, runner.ModelTaskError) as e:
        out["next"] = f"GPT not consulted ({e.code}: {e}); continue on the Claude path"
        out["error"] = e.code
        return out
    out["result"] = {k: r[k] for k in ("uid", "schema_valid", "validation", "source", "model")}
    out["next"] = ("Claude reviews the validated result and records decisions (studio reasoning decide / arbitrate / "
                   "apply-*)" if r["schema_valid"] else "result invalid: not used; Claude continues")
    return out


MAX_FAILED = 2      # after this many failed calls for one item Claude continues alone, so GPT never stalls an ad


def gpt_on_request(root):
    """OD-085: ChatGPT is used only when the person asks for it. False without that active decision (then OD-072 applies)."""
    try:
        ds = json.loads((Path(root) / "config" / "owner_decisions.json").read_text(encoding="utf-8"))["decisions"]
    except (OSError, ValueError, KeyError):
        return False
    return any(d.get("topic") == "gpt_on_request" and d.get("status") == "active" for d in ds)


def gpt_step(studio, project, role, subject_ref):
    """Did GPT help with this item? (ok, one-line note). Required whenever ChatGPT is usable (OD-072), unless OD-085 is active."""
    if data_policy.project_is_synthetic(studio, project):
        return True, "fictional project: ChatGPT not required"
    if gpt_on_request(studio.root):
        return True, "not used: ChatGPT only on request (OD-085)"
    n = {r["status"]: r["c"] for r in studio.conn.execute(
        "SELECT status, COUNT(*) AS c FROM model_tasks WHERE project=? AND role=? AND subject_ref=? GROUP BY status",
        (project, role, subject_ref))}
    if n.get("completed"):
        return True, "done with ChatGPT"
    av = ChatGPTPlanProvider(studio).available(studio)
    if not av["available"]:
        return True, f"NOT done with ChatGPT ({av['why']})"
    if not data_policy.allowed(studio, project, "openai_plan", "commercial_use_confirmed"):
        return False, (f"'{project}' is not yet shared with ChatGPT: the owner runs the `studio reasoning authorize-data "
                       f"{project} openai_plan <category>` commands (once per ad)")
    failed = sum(n.get(s, 0) for s in ("blocked", "invalid", "uncertain", "refused", "failed"))
    if failed >= MAX_FAILED:
        return True, f"NOT done with ChatGPT ({failed} failed calls)"
    return False, (f"ChatGPT has not helped with {subject_ref} yet: run `studio reasoning consult {role} {project} "
                   f"--segment N` (Claude continues alone after {MAX_FAILED} failed calls)")


__all__ = ["consult", "gpt_step", "BUILDERS"]
