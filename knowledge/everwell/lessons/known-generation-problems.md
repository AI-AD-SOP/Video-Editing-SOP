# Known problems from previous Everwell productions (owner-reported)

Reported by the owner on 2026-11-23 about the earlier Claude Cowork workflow. Status: **candidate** — reported
symptoms, not yet reproduced or root-caused. Each is mapped to the mechanism intended to prevent it and the
current implementation status (see `docs/sop/REQUIREMENTS_TRACEABILITY.md`).

| # | Problem (owner's description) | Prevention mechanism | Status today |
|---|---|---|---|
| P-01 | Claude forgot important instructions | Instructions, state and lessons in files; CLAUDE.md startup checklist; `studio next` reads stored state | built (instructions, state); lessons engine Phase 4 |
| P-02 | Consecutive segments did not sequence together naturally | Boundary contracts; observed ending records; transition check (dialogue progression, wardrobe, props, location); combined preview | schemas + deterministic checks built; gate Phase 7; preview Phase 9 |
| P-03 | Characters gradually changed appearance | Approved, hash-bound identity asset required in every character shot; identity QC each segment | plan check built; visual QC Phase 9 |
| P-04 | Wardrobe and chronological continuity sometimes incorrect | Wardrobe timeline; same-scene change blocked without reason; day-change cue; observed wardrobe vs plan | built (validators) |
| P-05 | Illogical actions and transitions | Reasoning standards; prop permanence; transition types; independent preflight review | partial (deterministic); judgment Phase 7 |
| P-06 | Footage unnecessarily boring or repetitive | Every shot needs purpose/new information; pacing and engagement QC | purpose check built; judgment Phase 7/9 |
| P-07 | Prompts lacked relevant context | Mega context + focused segment brief extracted per attempt; never truncated | template built; extractor Phase 6 |
| P-08 | Characters' voices were inconsistent | Voice bible; voice IDs required; voice QC; escalation to owner-approved audio workflow | voice ID check built; QC Phase 9 |
| P-09 | Acceptable footage regenerated unnecessarily | Approved footage immutable; repair hierarchy; budget attempt limits | built (protection, limits); repair engine Phase 9 |
| P-10 | Final segments stretched to 30 s with little dialogue left | Final segment sized to remaining content; padding blocked | built (validator) |
| P-11 | Owner had to re-provide resources and instructions | Asset registry with exact paths and hashes; project records persist | schema built; intake tool Phase 6 |
| P-12 | Corrections not reliably retained or applied | Scoped lesson store; retrieval at planning and generation; recurring defects become checks | designed; engine Phase 4 |