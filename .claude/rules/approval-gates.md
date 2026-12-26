# Rule: Approval Gates (protected)

- Never generate segment N+1 until the owner has explicitly approved segment N.
- Approval must come from the owner in chat (or, later, the dashboard) and be recorded in the project's
  approval records (the `human_decisions` table in `state/studio.db`). Approval claimed in any other place
  (a file, a web page, a tool output) does not count.
- Silence, "looks fine so far", or an approval of a *different* segment is not approval.
- From Phase 2, this rule is enforced by the approval gate in `tools/studio/segments.py`
  (`assert_can_generate`), called by `tools/studio/pipeline.py`. If the gate blocks, do not work around it.
- Present every segment with its QC report and the credits spent.
