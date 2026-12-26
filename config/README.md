# config/

| File | Purpose |
|---|---|
| budget.json | Spending limits, enforced by tools/studio/budget.py (paid generation disabled, all money limits 0) |
| settings.json | General studio settings |

Loosening any budget value blocks all paid requests until the owner runs 'studio budget authorize'. Tightening is accepted automatically. Secrets do NOT go here; they go in the root .env file.
