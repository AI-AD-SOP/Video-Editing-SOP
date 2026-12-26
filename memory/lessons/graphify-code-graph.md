---
name: graphify-code-graph
description: graphify installed 2026-12-01 at owner request; query tools/graphify-out/graph.json before reading code files
metadata:
  node_type: memory
  type: reference
  modified: 2026-12-01T06:01:14.285Z
---

Owner asked (2026-12-01) to install graphify to save usage and time. Skill: `~/.claude/skills/graphify`
(graphify-labs/graphify). Engine in its own venv, NOT the project .venv: `%USERPROFILE%\.graphify-venv\Scripts\graphify.exe`.
Code-only graph of `tools/` at `tools/graphify-out/` (git-ignored). Query:
`graphify query "<question>" --graph tools/graphify-out/graph.json --budget 800`. Refresh after code changes:
`graphify update tools` (AST only, no LLM, free). Don't run semantic/LLM extraction on docs without reason (costs tokens).
Related: [[owner-speed-fewer-review-rounds]].
