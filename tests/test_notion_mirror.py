"""When the Notion copy runs, and the small pieces it adds to the day's page. No network.

The full copy (creates, a quiet second run, edits overwritten, ticks, failures)
runs through ``gplanner run`` in test_cli.py.
"""

from __future__ import annotations

from datetime import UTC, datetime

from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.models import FarmCharacter, FarmMaterial, FarmNeed
from gplanner.notion.mirror import COPY_NOTE, configured, daily_ticks, with_copy_note
from gplanner.planner.daily import DailyPage, build_daily

DATABASES = {
    "NOTION_DS_CHARACTERS": "ds-characters",
    "NOTION_DS_MATERIALS": "ds-materials",
    "NOTION_DS_NEEDS": "ds-needs",
    "NOTION_DS_DAILY": "ds-daily",
}
NOW = datetime(2026, 11, 26, 19, 0, tzinfo=UTC)
EVERY_DAY = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def day_page() -> DailyPage:
    glaze = FarmMaterial(
        "item:100030",
        "Glaze Lily",
        "Local specialty",
        item_id=100030,
        region="Liyue",
        farm_days=EVERY_DAY,
        short_by=18,
    )
    return build_daily(
        Clock(Settings.load({})),
        NOW,
        notes=None,
        materials=[glaze],
        characters=[FarmCharacter("char:90000001", "Fixture A", 1)],
        needs=[FarmNeed("char:90000001", "item:100030", 18)],
    )


def test_the_copy_is_off_without_a_token_and_says_why_without_databases() -> None:
    assert configured(Settings.load({})) == (False, None)
    assert configured(Settings.load({"NOTION_TOKEN": "fake", **DATABASES})) == (True, None)

    missing = {k: v for k, v in DATABASES.items() if k != "NOTION_DS_NEEDS"}
    enabled, note = configured(Settings.load({"NOTION_TOKEN": "fake", **missing}))
    assert enabled is False
    assert note == "Notion copy skipped: NOTION_DS_NEEDS not set. Run init-notion."


def test_ticks_come_from_the_app_only_when_it_could_be_read() -> None:
    page = day_page()
    assert dict(page.app_ticks) == {"Glaze Lily": "pickup:item:100030"}
    assert daily_ticks(page, frozenset({"pickup:item:100030", "run:other"})) == {"Glaze Lily": True}
    assert daily_ticks(page, frozenset()) == {"Glaze Lily": False}
    assert daily_ticks(page, None) is None


def test_the_copy_note_opens_the_page() -> None:
    page = day_page()
    noted = with_copy_note(page)
    assert noted.blocks[1:] == page.blocks
    note = noted.blocks[0]
    assert note.kind == "callout"
    assert "".join(s.text for s in note.segments) == COPY_NOTE
