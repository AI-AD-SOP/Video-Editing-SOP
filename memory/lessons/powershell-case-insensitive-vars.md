---
name: powershell-case-insensitive-vars
description: PowerShell variables are case-insensitive — never use $p and $P (project name vs path) in the same command
metadata:
  node_type: memory
  type: feedback
  modified: 2026-11-28T09:31:22.748Z
---

In PowerShell `$p` and `$P` are the SAME variable. Robert SEG16 (2026-11-28): `$p='everwell-black-robert'; $P='projects\...'`
made `studio review approve $p 16` send the folder path as the project (OTHER_ITEM error) right after the owner's
"approve". Use distinct names (`$proj`, `$pdir`).

**Why:** a wrong argument to an approval command is a near miss on the most sensitive step.
**How to apply:** in every PowerShell snippet, never reuse a variable name differing only in case.
