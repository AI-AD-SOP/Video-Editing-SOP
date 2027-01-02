# Rule: Spending Limits (protected)

Amended 2026-11-24 by owner decision OD-011 (the owner's explicit instruction; logged in CHANGELOG.md).

- Every paid request must pass the standing limits in `config/budget.json` before it is sent. These checks are
  enforced by the budget guard in `tools/studio/budget.py`.
- **Standing limits are set by the owner.** Either they are recorded as an active owner decision (topic
  `standing_spending_limits` in `config/owner_decisions.json`, with the exact limit values, from the owner's own
  words), or the owner runs `studio budget authorize`.
- **Within the standing limits, Claude spends automatically.** No per-request, per-repair or terminal authorization
  is needed: initial generations, repairs, character sheets and reference assets all proceed on their own.
- **Before every paid request, Claude states a cost notice:**
  - what is being generated and why;
  - the model;
  - duration and resolution;
  - estimated credits and dollars;
  - initial or repair;
  - current project spending.

  Then Claude proceeds without waiting. The notice is informational, not an approval. The pipeline prints it and
  stores it in `spending_notices`.
- **When to stop and explain:**
  - `paid_generation_enabled` is false;
  - the cost is unknown, unreliable or stale;
  - the request exceeds a standing limit;
  - the credit balance is insufficient.

  Never raise, bypass or split requests to dodge a limit. Never purchase credits. Ask the owner for a new
  standing-limit decision instead.
- **Retries and repairs are bounded** by `max_generation_attempts_per_segment` and
  `max_automatic_retries_per_segment`. Duplicate requests are blocked. An uncertain submission is never resubmitted.
- **Log every paid request** (time, model, estimated and actual cost, purpose) in the spend ledger, the
  `budget_transactions` table in `state/studio.db`. Reconcile the actual credits after completion.
- **Prefer selective regeneration:** regenerate only defective footage, and never regenerate acceptable or approved
  footage.
- **Creative approvals are separate from spending and stay mandatory:** the character sheet, the master creative
  plan, each segment before the next one is generated, and the final ad.
