# tests/

Run: tools\run_tests  (in PowerShell: .\tools\run_tests)

Every test uses a temporary studio folder, a synthetic SOP and the SimulatedProvider: no network, no credits, and the real state/ is never touched. The only test reading real project files is test_sop_registry.OfficialSop (read-only hash check of the official SOP) and the traceability checks.

| File | Covers |
|---|---|
| test_budget_guard.py | disabled generation, env switch, unknown cost, limits, pending reservations, duplicates, retries, owner confirmation, authorization, reconciliation |
| test_approval_gate.py | segment ordering, QC is not approval, bypass attempts, rejection, failure, protecting approved footage, reopening |
| test_persistence_and_cli.py | restart survival, backups, CLI refuses non-interactive approval, static entry-point checks |
| test_sop_registry.py | official SOP discovery/hash, no duplicate copies, tamper/missing/unadopted detection, generation blocked |
| test_preflight_records.py | required fields, ledger, coverage, exact text/speaker, IDs, segments, final padding, durations, assets (stale/unapproved/superseded/derived), claims, wardrobe/prop/day logic, mega context |
| test_continuity_qc.py | observed records, evidence, transitions (Appendix A), QC statuses and computed outcome, revalidation, resume, creative providers |
| test_traceability.py | requirements register complete, honest (tests exist), rendered table current |
| fixtures/synthetic_project.py | FICTIONAL project builder (not Everwell, no claims) |
| helpers.py | shared setup; simulate_owner() exists ONLY for tests |
