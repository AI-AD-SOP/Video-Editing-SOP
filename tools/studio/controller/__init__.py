"""Phase 12 §10-§11: controller execution for dashboard tasks and production control.

adapter.py     how 'waiting for Claude' tasks get processed: the manual queue (default), a mock (tests only) or the
               unmodified official Claude Code CLI (`claude -p`), DISABLED until the owner separately authorizes it.
production.py  start / pause / stop / resume per project and the rules that decide the next safe task.
Research: knowledge/models/claude-code-headless-research.md. Guide: docs/production/CONTROLLER_EXECUTION.md.
"""
