"""`studio reasoning ...` commands (Phase 10: multi-model intelligence). Local; no command here bypasses a gate.

ANYONE:      status, models, route, task, tasks, show, export, import, decide, arbitrate, apply-plan, accept-prompt,
             apply-visual, apply-reference, budget, benchmark
GUARDED:     dispatch (a paid model call: needs Stage B, the owner's data grant, owner-set reasoning limits, the
             process switch ALLOW_PAID_REASONING=true; prints a cost notice first; never retried automatically)
OWNER ONLY (terminal confirmation): authorize-data, budget-authorize, set-key, decide --protected rejections
OWNER ONLY (own browser sign-in):  chatgpt-login, chatgpt-logout   (official Sign in with ChatGPT; normal web browser)
CHATGPT PLAN: chatgpt-status, chatgpt-models (needs sign-in), chatgpt-resume, consult (automatic, routed),
             conversations, conversation
"""

import json

from . import credentials
from .errors import StudioError
from .human import confirm_in_terminal


def _p(o):
    print(json.dumps(o, indent=2, default=str, ensure_ascii=False))


def _prov(s, name):
    if name in (None, "none", "manual"):
        return None
    if name == "openai_plan":
        from .multimodel.chatgpt_plan import ChatGPTPlanProvider
        return ChatGPTPlanProvider(s)
    if name == "openai":
        from .multimodel.providers import OpenAIResponsesProvider
        from .multimodel.runner import registry
        return OpenAIResponsesProvider(s, registry(s.root))
    raise StudioError("UNKNOWN_PROVIDER", name)


def cmd_status(s, a):
    from .multimodel import budget as B, data_policy
    from .multimodel.providers import OpenAIResponsesProvider
    from .multimodel.runner import registry
    reg = registry(s.root)
    out = {"openai": OpenAIResponsesProvider(s, reg).available(s), "registry": {k: reg[k] for k in (
        "verified_on", "verification", "enabled", "live_authorized_by_owner", "live_task_verified")},
           "credential": credentials.key_status(s.root, s.environ, credentials.OPENAI_KEY_NAME),
           "reasoning_budget": B.ReasoningBudget(s).summary(a.project),
           "revana_budget_enabled": s.budget.load_config()["paid_generation_enabled"]}
    if a.project:
        out["data_sharing"] = data_policy.status(s, a.project)
    _p(out)


def cmd_models(s, a):
    from .multimodel.runner import registry
    reg = registry(s.root)
    for mid, m in reg["models"].items():
        pr = m["pricing"]
        print(f"{mid:<16} {m['tier'][:60]:<60} ${pr['input_per_1m']}/${pr['output_per_1m']} per 1M in/out  "
              f"images:{'yes' if 'image' in m['input_modalities'] else 'no'} video:no audio:no  "
              f"authorized:{m['authorized_for_use']}")
    print(f"\nRole defaults: {reg['role_models']['by_role']}\nVerification: {reg['verification']}")


def cmd_route(s, a):
    from .multimodel import router
    factors = {f: True for f in (a.factor or [])}
    _p(router.route(router.load_policy(s.root), a.role, factors=factors, task_kind=a.kind,
                    availability=(_prov(s, "openai").available(s))))


def cmd_task(s, a):
    from .multimodel import integrations as I
    prov = _prov(s, a.provider)
    model = a.model
    if a.role in ("plan_reviewer", "continuity_reviewer", "creative_director", "shot_planner"):
        t = I.build_plan_task(s, a.project, a.role, provider=prov, model=model,
                              factors={f: True for f in (a.factor or [])})
    elif a.role == "prompt_specialist":
        t = I.build_prompt_task(s, a.project, a.segment, provider=prov, model=model)
    elif a.role == "visual_qc_reviewer":
        t = I.build_visual_qc_task(s, a.project, a.segment, provider=prov, model=model,
                                   factors={f: True for f in (a.factor or [])})
    elif a.role == "repair_reviewer":
        t = I.build_repair_task(s, a.plan, provider=prov, model=model)
    elif a.role == "reference_analyst":
        t = I.build_reference_task(s, a.ad, provider=prov, model=model)
    elif a.role == "learning_reviewer":
        t = I.build_learning_task(s, a.project, provider=prov, model=model)
    else:
        raise StudioError("UNKNOWN_ROLE", a.role)
    _p({k: t[k] for k in ("uid", "role", "status", "route", "bundle_ref", "data_categories")})


def cmd_tasks(s, a):
    q = "SELECT uid, created_at, project, role, status, provider, model, subject_ref FROM model_tasks" + \
        (" WHERE project=?" if a.project else "") + " ORDER BY id"
    for r in s.conn.execute(q, (a.project,) if a.project else ()):
        print(f"{r['uid']}  {r['created_at']}  {r['role']:<20} {r['status']:<10} {r['provider']:<8} "
              f"{r['model'] or '-':<14} {r['subject_ref']}")


def cmd_show(s, a):
    from .multimodel import runner
    _p(runner.get_result(s, a.uid) if a.uid.startswith("MR-") else runner.get_task(s, a.uid))


def cmd_export(s, a):
    from .multimodel.manual import export_task
    _p(export_task(s, a.task))


def cmd_import(s, a):
    from .multimodel.manual import import_response
    r = import_response(s, a.task, a.file)
    _p({k: r[k] for k in ("uid", "schema_valid", "validation", "source")})


def cmd_dispatch(s, a):
    from .multimodel import runner
    r = runner.dispatch(s, a.task, _prov(s, a.provider), model=a.model, max_output_tokens=a.max_output_tokens,
                        effort=a.effort)
    _p({k: r[k] for k in ("uid", "schema_valid", "validation", "usage")})


def cmd_decide(s, a):
    from .multimodel import arbitration, integrations
    if a.item:
        conf = None
        if a.protected:
            conf = confirm_in_terminal(arbitration.finding_subject(a.result, a.item, a.decision),
                                       f"OWNER: mark finding {a.item} of {a.result} as {a.decision}.\nReason: {a.reason}")
        _p(arbitration.decide_finding(s, a.result, a.item, a.decision, a.reason, confirmation=conf))
    else:
        _p(integrations.decide(s, a.result, a.decision, a.reason))


def cmd_arbitrate(s, a):
    from .multimodel import arbitration, runner
    t = runner.get_task(s, runner.get_result(s, a.results[0])["task_uid"])
    r = arbitration.compare(s, t["subject_ref"], t["subject_sha256"], a.results, project=t["project"],
                            synthetic=bool(t["synthetic"]))
    _p({"uid": r["uid"], "counts": r["counts"]})


def cmd_apply_plan(s, a):
    from .multimodel.integrations import adopt_plan_proposal
    _p(adopt_plan_proposal(s, a.result, reason=a.reason))


def cmd_accept_prompt(s, a):
    from .multimodel.integrations import accept_prompt_revision
    _p(accept_prompt_revision(s, a.result, a.project, a.segment, reason=a.reason))


def cmd_apply_visual(s, a):
    from .multimodel.integrations import apply_visual_findings
    _p(apply_visual_findings(s, a.result, manifest_ref=a.manifest))


def cmd_apply_reference(s, a):
    from .multimodel.integrations import apply_reference_observations
    _p(apply_reference_observations(s, a.result))


def cmd_authorize_data(s, a):
    from .multimodel import data_policy
    action = "revoke" if a.revoke else "grant"
    conf = confirm_in_terminal(data_policy.subject(a.project, a.provider, a.category, action),
                               f"OWNER: {action.upper()} sending '{a.category}' of project '{a.project}' to {a.provider}."
                               f"\nPurpose: {a.purpose}\nRetention explained: {a.retention}\nConfirm you hold the rights "
                               "and any employer/brand permission needed.")
    _p(data_policy.record(s, a.project, a.provider, a.category, action, purpose=a.purpose, retention_note=a.retention,
                          confirmation=conf))


def cmd_budget(s, a):
    from .multimodel import budget as B
    _p(B.ReasoningBudget(s).summary(a.project))


def cmd_budget_authorize(s, a):
    from .multimodel import budget as B
    cfg = B.load_config(s.root)
    conf = confirm_in_terminal(B.authorize_subject(cfg), "OWNER: authorize these reasoning (OpenAI) standing limits "
                               f"in USD:\n{json.dumps(cfg, indent=1)}\nLocal limits cannot cap the provider's invoice; "
                               "set limits in your OpenAI account too.")
    B.authorize(s, conf)
    print("Reasoning limits authorized.")


def cmd_set_key(s, a):
    credentials.interactive_set_key(s.root, key_name=credentials.OPENAI_KEY_NAME)


def cmd_benchmark(s, a):
    from .multimodel.evaluation import run_benchmark
    _p(run_benchmark(s, responses=a.responses))


def cmd_chatgpt_login(s, a):
    import sys
    from .human import is_interactive
    if not is_interactive(sys.stdin):
        raise StudioError("NOT_INTERACTIVE", "the owner runs `studio reasoning chatgpt-login` in their own terminal")
    from .multimodel.chatgpt_plan import ChatGPTPlanAuth
    _p(ChatGPTPlanAuth(s.root).login())
    print("Signed in. Next: `studio reasoning chatgpt-models` to see which models your account offers.")


def cmd_chatgpt_logout(s, a):
    from .multimodel.chatgpt_plan import ChatGPTPlanAuth
    _p(ChatGPTPlanAuth(s.root).logout())


def cmd_chatgpt_status(s, a):
    from .multimodel import chatgpt_plan as C
    reg = C.registry(s.root)
    _p({"connection": C.ChatGPTPlanProvider(s).available(s), "sign_in": C.TokenStore(s.root).status(),
        "owner_preferences": reg["owner_preferences"], "discovered_models": C.discovered_models(s.root),
        "observed_capabilities": C.observed_capabilities(s.root), "documented_capabilities": reg["capabilities"],
        "paused": C.paused(s.root), "usage_policy": reg["usage_policy"],
        "paid_api_fallback": "never automatic (the paid API adapter stays disabled and is used only when explicitly "
                             "requested with --provider openai)"})


def cmd_chatgpt_models(s, a):
    from .multimodel.chatgpt_plan import ChatGPTPlanAuth, registry
    models = ChatGPTPlanAuth(s.root).discover_models()
    pref = registry(s.root)["owner_preferences"]["model"]
    _p({"models": models, "preferred": pref, "preferred_available": pref in models})


def cmd_chatgpt_limits(s, a):
    """Studio safeguards for ChatGPT-plan calls (NOT OpenAI's limits). Changes need the owner's terminal confirmation."""
    from .multimodel.chatgpt_plan import account_root
    p = account_root(s.root) / "config" / "providers" / "chatgpt_plan.json"
    reg = json.loads(p.read_text(encoding="utf-8"))
    pol = reg["usage_policy"]
    new = {k: v for k, v in (("max_calls_per_day", a.per_day), ("max_calls_per_project_per_day", a.per_project))
           if v is not None}
    if not new:
        _p(pol)
        return
    if any(v < 0 for v in new.values()):
        raise StudioError("BAD_VALUE", "limits must be 0 or more")
    confirm_in_terminal(f"chatgpt-limits:{json.dumps(new, sort_keys=True)}",
                        f"OWNER: change the studio's ChatGPT-plan call safeguards to {new} (currently "
                        f"{ {k: pol[k] for k in new} }). These are studio limits, not OpenAI's.")
    pol.update(new)
    p.write_text(json.dumps(reg, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    _p(pol)


def cmd_authorize_synthetic_tests(s, a):
    """OWNER: one confirmation granting every content category of a FICTIONAL project to the ChatGPT plan connection.
    Refused for any project that is not marked synthetic."""
    from .multimodel import data_policy
    from .multimodel.roles import CATEGORIES
    if not data_policy.project_is_synthetic(s, a.project):
        raise StudioError("NOT_SYNTHETIC", f"'{a.project}' is not a fictional (synthetic) project; use per-category "
                          "authorize-data and the commercial-use confirmation instead")
    conf = confirm_in_terminal(f"synthetic-tests:{a.project}:openai_plan",
                               f"OWNER: allow the FICTIONAL project '{a.project}' to be sent to your ChatGPT plan "
                               "(openai_plan) for live verification tests. No real Everwell material.")
    out = {}
    from .human import derive
    parent = f"synthetic-tests:{a.project}:openai_plan"
    for c in CATEGORIES:
        sub = derive(conf, parent, data_policy.subject(a.project, "openai_plan", c, "grant"))
        out[c] = data_policy.record(s, a.project, "openai_plan", c, "grant", purpose="live verification with fictional "
                                    "material (owner-authorized)", retention_note="store:false; OpenAI may keep abuse "
                                    "logs up to 30 days", confirmation=sub)["openai_plan"][c]
    _p(out)


def cmd_chatgpt_resume(s, a):
    from .multimodel.chatgpt_plan import resume
    resume(s.root)
    print("GPT via your ChatGPT plan resumed (the next request shows whether the usage limit has reset).")


def cmd_consult(s, a):
    from .multimodel.consult import consult
    _p(consult(s, a.role, a.project, segment=a.segment, plan_uid=a.plan, ad_uid=a.ad,
               factors={f: True for f in (a.factor or [])}))


def cmd_conversations(s, a):
    from .multimodel.conversations import list_conversations
    for c in list_conversations(s, a.project):
        print(f"{c['uid']}  {c['created_at']}  {c['entries']:>3} entries  {c['title']}")


def cmd_conversation(s, a):
    from .multimodel.conversations import markdown, view
    print(json.dumps(view(s, a.uid), indent=1, default=str) if a.json else markdown(s, a.uid))


def register(sub):
    r = sub.add_parser("reasoning", help="Phase 10 multi-model intelligence (Claude controller + optional GPT)") \
        .add_subparsers(dest="rcmd", required=True)
    x = r.add_parser("status"); x.add_argument("--project"); x.set_defaults(fn=cmd_status)  # noqa: E702
    r.add_parser("models").set_defaults(fn=cmd_models)
    x = r.add_parser("route", help="show how a role would be routed")
    x.add_argument("role"); x.add_argument("--factor", nargs="*"); x.add_argument("--kind")  # noqa: E702
    x.set_defaults(fn=cmd_route)
    x = r.add_parser("task", help="build a model task + evidence bundle (no model call)")
    x.add_argument("role"); x.add_argument("project", nargs="?"); x.add_argument("--segment", type=int)  # noqa: E702
    x.add_argument("--plan"); x.add_argument("--ad"); x.add_argument("--provider", default="openai")  # noqa: E702
    x.add_argument("--model"); x.add_argument("--factor", nargs="*"); x.set_defaults(fn=cmd_task)  # noqa: E702
    x = r.add_parser("tasks"); x.add_argument("project", nargs="?"); x.set_defaults(fn=cmd_tasks)  # noqa: E702
    x = r.add_parser("show"); x.add_argument("uid"); x.set_defaults(fn=cmd_show)  # noqa: E702
    x = r.add_parser("export", help="manual ChatGPT bundle (needs the owner's openai_manual data grant)")
    x.add_argument("task"); x.set_defaults(fn=cmd_export)  # noqa: E702
    x = r.add_parser("import", help="import a manually obtained JSON response (same validation)")
    x.add_argument("task"); x.add_argument("file"); x.set_defaults(fn=cmd_import)  # noqa: E702
    x = r.add_parser("dispatch", help="ONE paid model call through every gate (Stage B onwards)")
    x.add_argument("task"); x.add_argument("--model", required=True)  # noqa: E702
    x.add_argument("--provider", choices=["openai_plan", "openai"], default="openai_plan")
    x.add_argument("--max-output-tokens", type=int); x.add_argument("--effort")  # noqa: E702
    x.set_defaults(fn=cmd_dispatch)
    x = r.add_parser("decide", help="record the controller's decision on a result or one finding")
    x.add_argument("result"); x.add_argument("decision", choices=["accepted", "rejected", "partially_accepted",  # noqa: E702
                                                                   "deferred", "needs_human"])
    x.add_argument("--reason", required=True); x.add_argument("--item")  # noqa: E702
    x.add_argument("--protected", action="store_true", help="OWNER: rejecting a protected finding")
    x.set_defaults(fn=cmd_decide)
    x = r.add_parser("arbitrate", help="compare reviewer results for the same subject version")
    x.add_argument("results", nargs="+"); x.set_defaults(fn=cmd_arbitrate)  # noqa: E702
    x = r.add_parser("apply-plan"); x.add_argument("result"); x.add_argument("--reason", required=True)  # noqa: E702
    x.set_defaults(fn=cmd_apply_plan)
    x = r.add_parser("accept-prompt"); x.add_argument("result"); x.add_argument("project")  # noqa: E702
    x.add_argument("segment", type=int); x.add_argument("--reason", required=True)  # noqa: E702
    x.set_defaults(fn=cmd_accept_prompt)
    x = r.add_parser("apply-visual"); x.add_argument("result"); x.add_argument("--manifest", required=True)  # noqa: E702
    x.set_defaults(fn=cmd_apply_visual)
    x = r.add_parser("apply-reference"); x.add_argument("result"); x.set_defaults(fn=cmd_apply_reference)  # noqa: E702
    x = r.add_parser("authorize-data", help="OWNER ONLY: grant/revoke sending a content category to a provider")
    x.add_argument("project"); x.add_argument("provider", choices=["openai_plan", "openai", "openai_manual"])  # noqa: E702
    x.add_argument("category"); x.add_argument("--purpose", default=""); x.add_argument("--retention", default="")  # noqa: E702
    x.add_argument("--revoke", action="store_true"); x.set_defaults(fn=cmd_authorize_data)  # noqa: E702
    x = r.add_parser("budget"); x.add_argument("--project"); x.set_defaults(fn=cmd_budget)  # noqa: E702
    r.add_parser("budget-authorize", help="OWNER ONLY").set_defaults(fn=cmd_budget_authorize)
    r.add_parser("set-key", help="OWNER ONLY: hidden-input OpenAI API key (Stage B)").set_defaults(fn=cmd_set_key)
    r.add_parser("chatgpt-login", help="OWNER ONLY: sign in with ChatGPT in your normal browser").set_defaults(
        fn=cmd_chatgpt_login)
    r.add_parser("chatgpt-logout", help="OWNER: revoke and delete the ChatGPT sign-in").set_defaults(
        fn=cmd_chatgpt_logout)
    r.add_parser("chatgpt-status", help="ChatGPT plan connection, models, capabilities, pause state").set_defaults(
        fn=cmd_chatgpt_status)
    r.add_parser("chatgpt-models", help="discover models available to your account (needs sign-in)").set_defaults(
        fn=cmd_chatgpt_models)
    r.add_parser("chatgpt-resume", help="resume GPT after a plan usage-limit pause").set_defaults(fn=cmd_chatgpt_resume)
    x = r.add_parser("chatgpt-limits", help="show / (OWNER) change the studio's ChatGPT call safeguards")
    x.add_argument("--per-day", type=int); x.add_argument("--per-project", type=int)  # noqa: E702
    x.set_defaults(fn=cmd_chatgpt_limits)
    x = r.add_parser("authorize-synthetic-tests", help="OWNER: allow a FICTIONAL project for ChatGPT plan tests")
    x.add_argument("project"); x.set_defaults(fn=cmd_authorize_synthetic_tests)  # noqa: E702
    x = r.add_parser("consult", help="automatic routed consult of GPT for one role (no copy and paste)")
    x.add_argument("role"); x.add_argument("project", nargs="?"); x.add_argument("--segment", type=int)  # noqa: E702
    x.add_argument("--plan"); x.add_argument("--ad"); x.add_argument("--factor", nargs="*")  # noqa: E702
    x.set_defaults(fn=cmd_consult)
    x = r.add_parser("conversations", help="local GPT conversation records")
    x.add_argument("project", nargs="?"); x.set_defaults(fn=cmd_conversations)  # noqa: E702
    x = r.add_parser("conversation", help="show one conversation record"); x.add_argument("uid")  # noqa: E702
    x.add_argument("--json", action="store_true"); x.set_defaults(fn=cmd_conversation)  # noqa: E702
    x = r.add_parser("benchmark", help="run the offline evaluation benchmark")
    x.add_argument("--responses", help="JSON file of model responses per case (omit: deterministic baseline only)")
    x.set_defaults(fn=cmd_benchmark)
