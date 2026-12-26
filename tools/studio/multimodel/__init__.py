"""Phase 10: multi-model production intelligence (Claude = controller; GPT = optional specialist collaborator).

    roles         what each role may receive/return and never do
    router        cost-sensitive routing (Claude-only, GPT-first, Claude-first, second opinion, deterministic-only)
    schemas       strict JSON schemas + local validator (every source validated identically)
    bundle        minimal version-bound evidence bundles; untrusted-data fencing; injection flags
    data_policy   default-deny data sharing per project x provider x category (owner terminal grants)
    budget        separate reasoning budget/ledger in USD (disabled, zero), cost notices, reconciliation
    providers     OpenAI Responses adapter (offline-tested only), simulated provider (tests)
    runner        task lifecycle: create, route, dispatch/export, validate, store
    integrations  role builders, role validators and controller "apply" steps into existing Phase 6-9 records
    arbitration   comparison of Claude / GPT / deterministic findings; protected findings never outvoted
    manual        export/import bundles for owner-managed ChatGPT use (no API, no credentials)
    services      read-only views for the future dashboard
    evaluation    seeded benchmark with ground truth and metrics (no invented results)

Nothing here can dispatch Revana requests, edit the locked script, approve, change budgets or rules, or execute model
output. Spec: docs/history/Phase_10_GPT_Claude_Integration.md; docs: docs/production/MULTI_MODEL_ENGINE.md.
"""
