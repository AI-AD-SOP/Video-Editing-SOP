"""Phase 11 local browser dashboard: `studio dashboard`.

    server.py      loopback-only web server, sessions, CSRF/Origin/Host checks, registered media with Range
    api.py         views and owner actions over the existing services (same guards as the CLI)
    tasks.py       durable work queue (worker / controller / owner tasks)
    worker_ops.py  the local worker's operations (no paid providers, no inference)
    static/        plain HTML/CSS/JS user interface (no external code)
Docs: docs/production/DASHBOARD_GUIDE.md (owner), docs/production/DASHBOARD_SECURITY.md (threat model).
"""
