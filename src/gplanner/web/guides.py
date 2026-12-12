"""Reads guides.json from the web app (``GET /api/guides/matches``).

Once n8n runs away from this PC, the guides-match workflow uploads guides.json to
the app instead of leaving it next to gplanner. With ``GUIDES_URL`` set, the run
reads it from there. A good copy is saved to ``.cache/guides/latest.json`` so a
run with the app unreachable still has last time's matches.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from gplanner.config import Settings, project_root
from gplanner.guides import GuidesData, GuidesError, parse_guides
from gplanner.web.access import access_headers
from gplanner.web.client import WebIngestError
from gplanner.web.settings import _get_json

_CACHE_FILE = "latest.json"


def default_cache_dir() -> Path:
    return project_root() / ".cache" / "guides"


def _save(folder: Path, body: Any) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".guides-", suffix=".tmp", dir=folder)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(body, handle, ensure_ascii=False)
        os.replace(tmp_path, folder / _CACHE_FILE)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _cached(folder: Path) -> GuidesData | None:
    try:
        return parse_guides(json.loads((folder / _CACHE_FILE).read_text(encoding="utf-8")))
    except (OSError, ValueError, GuidesError):
        return None


async def fetch_guides(
    settings: Settings,
    cache_dir: Path,
    *,
    save: bool = True,
    timeout_seconds: float = 15.0,
    max_retries: int = 2,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> tuple[GuidesData | None, str | None]:
    """guides.json from ``GUIDES_URL``, else the last saved copy (with a warning), else none."""
    url = settings.guides_url
    if url is None:
        return None, None
    try:
        body = await _get_json(
            url,
            label="guides",
            token=settings.meta_token,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            sleep=sleep,
            access=access_headers(settings, url),
        )
        data = parse_guides(body)
    except (WebIngestError, GuidesError) as exc:
        problem = str(exc)
    else:
        if save:
            try:
                _save(cache_dir, body)
            except OSError as exc:
                return data, f"Guides weren't saved for next time: {exc}"
        return data, None

    cached = _cached(cache_dir)
    if cached is not None:
        return cached, f"Couldn't read guides from the app ({problem}). Used the last saved copy."
    return None, f"Guides not read: {problem}"
