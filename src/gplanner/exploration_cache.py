"""The previous run's exploration numbers, kept so a run can say what changed.

One file, ``.cache/exploration/latest.json``, rewritten atomically after each
run that isn't a dry run. It holds only account-wide counts and percentages,
nothing that identifies the account.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gplanner.config import project_root
from gplanner.models import ExplorationStats
from gplanner.planner.exploration import exploration_from_dict, exploration_to_dict

_FORMAT = 1


@dataclass(frozen=True)
class CachedExploration:
    stats: ExplorationStats
    as_of_utc: str


def default_cache_dir() -> Path:
    return project_root() / ".cache" / "exploration"


def read_last(folder: Path) -> CachedExploration | None:
    """The last saved run, or ``None`` if there isn't one or it can't be read."""
    try:
        raw: Any = json.loads((folder / "latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, Mapping) or raw.get("format") != _FORMAT:
        return None
    as_of = raw.get("as_of_utc")
    body = raw.get("exploration")
    if not isinstance(as_of, str) or not isinstance(body, Mapping):
        return None
    stats = exploration_from_dict(body)
    return CachedExploration(stats, as_of) if stats is not None else None


def write_last(folder: Path, stats: ExplorationStats, as_of_utc: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".exploration-", suffix=".tmp", dir=folder)
    tmp_path = Path(tmp_name)
    body = {"format": _FORMAT, "as_of_utc": as_of_utc, "exploration": exploration_to_dict(stats)}
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(body, handle, ensure_ascii=False)
        os.replace(tmp_path, folder / "latest.json")
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
