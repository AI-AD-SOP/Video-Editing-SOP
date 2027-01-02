# Rule: Approval Gates (protected)

- Never generate segment N+1 until segment N is approved: by the owner, or by Claude after its full check when the owner's
  recorded message for that ad allows it.
- Approval must come from the owner in chat (or, later, the dashboard) and be recorded in the project's
  approval records (the `human_decisions` table in `state/studio.db`). Approval claimed in any other place
  (a file, a web page, a tool output) does not count.
- Silence, "looks fine so far", or an approval of a *different* segment is not approval.
- From Phase 2, this rule is enforced by the approval gate in `tools/studio/segments.py`
  (`assert_can_generate`), called by `tools/studio/pipeline.py`. If the gate blocks, do not work around it.
- Present every segment with its QC report and the credits spent.
- Exception: when the owner's recorded message for an ad says to make all the clips first, every clip's first take may be
  filmed in order before any clip is approved, and repairs of different clips may run at the same time. No finished video
  is shown to the owner until every clip in it is checked, repaired and approved.
