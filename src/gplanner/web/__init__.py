"""Web ingest network client for pushing ``snapshot.json`` to Sink 2 (M11a).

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

__all__ = [
    "HEADERS",
    "IngestResult",
    "WebIngestApi",
    "WebIngestError",
    "load_snapshot_file",
    "push_snapshot",
    "resolve_ingest_url",
    "validate_snapshot_payload",
]
