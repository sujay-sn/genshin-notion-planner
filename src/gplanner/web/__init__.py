"""Talks to the web app: pushes ``snapshot.json`` and reads the settings made there.

This module is one of the dedicated network-boundary packages (alongside
``hoyolab/``, ``ambr/``, ``meta/``, and ``notion/``). Pure planning modules
under ``planner/`` and ``clock.py`` never import it.
"""

from gplanner.web.client import (
    HEADERS,
    IngestResult,
    WebIngestApi,
    WebIngestError,
    load_snapshot_file,
    push_snapshot,
    resolve_ingest_url,
    validate_snapshot_payload,
)
from gplanner.web.settings import (
    SettingsResult,
    fetch_settings,
    fetch_ticks,
    parse_settings,
    resolve_settings_url,
    resolve_ticks_url,
)

__all__ = [
    "HEADERS",
    "IngestResult",
    "SettingsResult",
    "WebIngestApi",
    "WebIngestError",
    "fetch_settings",
    "fetch_ticks",
    "load_snapshot_file",
    "parse_settings",
    "push_snapshot",
    "resolve_ingest_url",
    "resolve_settings_url",
    "resolve_ticks_url",
    "validate_snapshot_payload",
]
