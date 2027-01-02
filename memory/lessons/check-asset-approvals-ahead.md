---
name: check-asset-approvals-ahead
description: "Before an unattended run, check every upcoming segment's essential refs have an owner approval record"
metadata:
  node_type: memory
  type: feedback
  modified: 2026-12-11T10:25:08.281Z
---

Before the owner leaves a long unattended run, run `studio continuity ready <p> <n>` (or `studio asset status`) for EVERY remaining segment and hand over any owner-only `studio asset approve` commands up front.

**Why:** On 2026-12-11 the Reunion overnight run (OD-066) stopped at Scene 16 because `AST_PRODUCT_BAG_FRONT` had "approved" in the manifest but no owner approval record (MANIFEST_APPROVAL_UNBACKED). The owner had asked for any needed commands before sleeping; this one was missed because only the next segment's gate had been checked. (My reading of the cause.)

**How to apply:** At the start of any multi-segment delegated run, dry-run the gate for all remaining segments, not just the next one. Related: [[owner-wants-full-autonomy]].
