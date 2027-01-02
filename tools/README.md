# tools/

| Path | Purpose |
|---|---|
| studio/ | Core engine: budget guard, approval gate, state database, CLI (see docs/ARCHITECTURE.md) |
| run_tests.cmd | Run all tests (simulated; no network, no credits) |
| checkpoint.cmd / checkpoint.py | Git checkpoint + state backup before major changes |

All future paid integrations must be GenerationProvider subclasses used through studio.pipeline.generate_segment(). No tool is called 'working' until its tests pass.
