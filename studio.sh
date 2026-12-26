#!/bin/bash
# Mac launcher for the studio commands (studio.cmd is the Windows one). Usage:  bash studio.sh status
ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHONPATH="$ROOT/tools" exec "$ROOT/.venv/bin/python" -m studio "$@"
