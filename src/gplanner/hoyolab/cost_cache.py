"""Calculator results cached on disk, keyed by the request.

A run asks the calculator only when a character's levels or targets have
changed (DESIGN.md section 8). A ``CostRequest`` holds every input the
calculator gets, so its hash is the key: same request, same answer. Files go
in ``.cache/calculator/``. A missing or unreadable file just means asking
again.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

from gplanner.config import project_root
from gplanner.models import CostPurpose, CostRequest, MaterialCost

# Bump when the cached format or the meaning of a request changes.
# 2: each material keeps what it's for (level, each talent, weapon).
_FORMAT = 2


def default_cache_dir() -> Path:
    return project_root() / ".cache" / "calculator"


def cache_key(request: CostRequest) -> str:
    payload = json.dumps(
        {"format": _FORMAT, "request": dataclasses.asdict(request)}, sort_keys=True
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


class CostCache:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def _path(self, request: CostRequest) -> Path:
        return self.folder / f"{request.hoyo_id}-{cache_key(request)}.json"

    def get(self, request: CostRequest) -> tuple[MaterialCost, ...] | None:
        try:
            raw = json.loads(self._path(request).read_text(encoding="utf-8"))
            return tuple(
                MaterialCost(
                    int(m["item_id"]),
                    str(m["name"]),
                    int(m["quantity"]),
                    purposes=tuple(
                        CostPurpose(
                            str(p["kind"]), int(p["current"]), int(p["target"]), int(p["quantity"])
                        )
                        for p in m.get("purposes") or ()
                    ),
                )
                for m in raw["materials"]
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def put(self, request: CostRequest, costs: tuple[MaterialCost, ...]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        # Only this character's newest answer is worth keeping.
        for old in self.folder.glob(f"{request.hoyo_id}-*.json"):
            old.unlink(missing_ok=True)
        body = {"materials": [dataclasses.asdict(cost) for cost in costs]}
        self._path(request).write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
