"""Stable keys shared by the snapshot, the daily plan and the web app. Pure."""

from __future__ import annotations

MAX_NAME_KEY_LENGTH = 128


def material_key(item_id: int | None, name: str) -> str:
    """A stable key for a material: ``item:<HoYo item ID>``, or ``name:<clean lowercase name>``.

    The web app keys pickup ticks and collection times by it, and the Worker accepts exactly
    this shape (trimmed, lowercase, printable, at most 128 characters after ``name:``).
    """
    if item_id is not None and item_id > 0:
        return f"item:{item_id}"
    cleaned = "".join(ch for ch in " ".join(name.split()).lower() if ch.isprintable())
    return f"name:{cleaned[:MAX_NAME_KEY_LENGTH].strip() or 'unknown'}"


def run_tick_key(step_key: str) -> str:
    """The web app's tick key for a resin run."""
    return f"run:{step_key}"


def pickup_tick_key(item_id: int | None, name: str) -> str:
    """The web app's tick key for a free pickup."""
    return f"pickup:{material_key(item_id, name)}"
