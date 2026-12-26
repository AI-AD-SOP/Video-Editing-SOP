---
name: continuity
description: Run the Phase 7 continuity workflow for an ad project: planned-continuity checks, transition contracts, recording evidence-backed observations of approved footage, owner acceptance, continuity-aware briefs with lessons, transition previews, the mandatory pre-generation gate, and downstream revalidation after a change. Use before generating any segment, after a segment is approved, when consecutive segments do not join naturally, or when resuming production after a restart.
---

# Continuity workflow (resumable at every step)

Start with `studio continuity status <project>`. It reconstructs everything from stored records and names the next
action. Details: `docs/production/CONTINUITY_ENGINE.md`.

**Before the first segment**
1. Check the planned continuity: `studio continuity check <project>`. Fix every `blocking` or `requires_repair`
   finding **in the plan**, then record a new plan version.
2. Inspect the contracts: `studio continuity contracts <project> --brief`. Segment boundaries and fallback splits must
   say COMPLETE.
3. Get an independent judgment review from the `continuity-reviewer` agent for the transitions code cannot judge
   (eyelines, spatial coherence, naturalness). Record it with `studio continuity review-record`.
4. Approvals are **owner only**. Never run these; show the owner the exact commands:
   - `studio asset approve <project> <asset_id>` for the character sheet, product images and style reference;
   - **then** `studio plan ready <project>` (OD-012; or the owner's optional `studio plan approve <project>`).

**For each segment N**
5. Retrieve lessons. `studio continuity brief <project> N` retrieves them automatically for continuity analysis,
   prompt preparation and pre-generation validation.
   - Record a decision for every critical lesson in `plan/briefs/SEGnn.lessons.json`:
     `{"LES-…": {"decision": "applied", "influenced": "…"}}` or `{"decision": "excluded", "reason": "…"}`.
   - Re-run the brief until it is no longer BLOCKED by lessons.
6. Dry-run the gate: `studio continuity ready <project> N`. Generation itself goes only through the normal pipeline,
   which runs the same gate and then the budget guard. Never call a provider directly.
7. After the owner approves segment N:
   - `studio continuity draft-observation <project> N --extract-frame` writes a draft in which every field is
     `unknown`.
   - Inspect the actual footage and the frame. Fill in only what was inspected, with evidence and method. Never copy
     planned values.
   - `studio continuity observe <project> --file …`, then `studio continuity discrepancies <project> OBS-…`.
8. Preview the cut: `studio continuity preview <project> N+1`. This is a direct cut with no crossfade, for the owner
   to watch.
9. The **owner** accepts the observation and its plan adjustments: `studio continuity accept <project> OBS-…`.
   Acceptance is refused if there is a blocking defect, a needed repair, or an uninspected must-match property.
10. Compile the brief for N+1. It now opens from the actual accepted ending.

**After a change to an earlier segment**
11. `studio continuity impact <project> N` and `studio continuity stale <project>` list what must be redone: a new
    observation, a revised brief, owner revalidation, or a targeted repair. Reuse existing footage; never regenerate
    automatically.

**Honesty rules:** unknown stays unknown, an AI interpretation alone never verifies a must-match property,
synthetic evidence never enters the real studio, and planned values are never treated as observations.
