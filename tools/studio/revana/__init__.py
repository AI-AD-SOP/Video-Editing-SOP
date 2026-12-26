"""Revana integration: the only media provider (OD-074). See docs/production/PROVIDER_INTEGRATION.md.

Only `transport.py` opens network connections. Generation goes ONLY through studio.pipeline.generate_segment /
resume_generation / generate_reference_asset, which run the continuity gate and the budget guard first.
"""
