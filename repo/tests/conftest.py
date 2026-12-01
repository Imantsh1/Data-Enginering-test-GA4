"""Shared test setup.

config.py reads GCP_PROJECT_ID at import time. Tests must run without a .env and
without BigQuery access, so a dummy value is set before any module under src/ is imported.
No BigQuery client is ever instantiated in these tests: only pure functions are called.
"""
import os

os.environ.setdefault("GCP_PROJECT_ID", "test-project")
os.environ.setdefault("RAW_DATASET", "raw")
os.environ.setdefault("RAW_TABLE", "ga4_events")
os.environ.setdefault("MARTS_DATASET", "marts")
