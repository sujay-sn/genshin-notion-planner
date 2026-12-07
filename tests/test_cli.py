from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fake_notion import FakeNotion
from gplanner import cli
from gplanner.ambr.client import AmbrError
from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.hoyolab.client import HoyolabAuthError, HoyolabCaptchaError, HoyolabError
from gplanner.hoyolab.map import MapError
from gplanner.meta import client as meta_client
from gplanner.meta.client import MetaError
from gplanner.models import (
    BatchCostResult,
    BatchMaterialSource,
    CharacterSnapshot,
    CostRequest,
    DailyNotes,
    MaterialCost,
    RosterResult,
    Talents,
    WeaponSnapshot,
)
from gplanner.notion.client import NotionError, NotionSchemaError
from gplanner.notion.props import external_url
from gplanner.notion.repo import plan_roster
from gplanner.web import IngestResult, WebIngestError


def snapshot(**overrides: object) -> CharacterSnapshot:
    fields: dict[str, object] = {
        "hoyo_id": 90000001,
        "name": "Fixture A",
        "element": "Pyro",
        "weapon_type": "Sword",
        "rarity": 5,
        "level": 90,
        "ascension": 6,
        "ascension_ambiguous": False,
        "constellation": 1,
        "talents": Talents(9, 8, 10),
        "weapon": WeaponSnapshot(91000001, "Fixture Sword", 5, 90, 6, 1),
    }
    fields.update(overrides)
    return CharacterSnapshot(**fields)  # type: ignore[arg-type]


def test_format_roster_orders_and_marks_ambiguous_ascension() -> None:
    result = RosterResult(
        (
            snapshot(
                hoyo_id=2,
                name="Four Star",
                rarity=4,
                level=80,
                ascension=5,
                ascension_ambiguous=True,
                talents=None,
            ),
            snapshot(),
        )
    )
    lines = cli.format_roster(result).splitlines()

    assert lines[0].split() == [
        "Name",
        "Element",
        "Weapon",
        "type",
        "Rarity",
        "Lv",
        "Asc",
        "C",
        "N/S/B",
        "Weapon",
    ]
    assert lines[2].startswith("Fixture A")
    assert "9/8/10" in lines[2]
    assert "Fixture Sword Lv90 R1" in lines[2]
    assert lines[3].startswith("Four Star")
    assert " 5? " in lines[3]
    assert " - " in lines[3]
    assert "2 characters." in lines
    assert any(line.startswith("Asc with ?") for line in lines)


# sync-roster


ROOT = Path(__file__).parent.parent
AMBR_FIXTURES = Path(__file__).parent / "fixtures" / "ambr"


class FakeAmbrApi:
    """Stands in for ambr.client.AmbrApi, serving the Project Amber fixtures."""

    calls: list[str] = []
    fail = False

    async def __aenter__(self) -> FakeAmbrApi:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def __call__(self, name: str) -> Any:
        FakeAmbrApi.calls.append(name)
        if FakeAmbrApi.fail:
            raise AmbrError(f"{name}: HTTP 503")
        return json.loads((AMBR_FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class FakeHoyolab:
    def __init__(self, roster: RosterResult) -> None:
        self.roster = roster

    async def fetch_roster(self) -> RosterResult:
        return self.roster


@pytest.fixture
def workspace(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """CLI wired to a fake Notion, a fake HoYoLAB and an in-memory .env."""
    fake = FakeNotion()
    env: dict[str, str] = {"NOTION_TOKEN": "fake", "NOTION_PARENT_PAGE_ID": "parent-page"}
    snapshot_file = tmp_path / "out" / "snapshot.json"
    state: dict[str, Any] = {
        "fake": fake,
        "env": env,
        "roster": RosterResult((snapshot(),)),
        "snapshot_file": snapshot_file,
    }

    real_load = Settings.load
    monkeypatch.setenv("GPLANNER_HOME", str(tmp_path))
    monkeypatch.setattr(cli.Settings, "load", classmethod(lambda cls: real_load(dict(env))))
    monkeypatch.setattr(cli, "make_client", lambda settings: fake)
    monkeypatch.setattr(cli, "save_env_values", lambda values: env.update(values))
    monkeypatch.setattr(cli, "AmbrApi", FakeAmbrApi)
    monkeypatch.setattr(cli, "pace_writes", no_sleep)
    monkeypatch.setattr(cli, "default_snapshot_file", lambda: snapshot_file)
    FakeAmbrApi.calls = []
    FakeAmbrApi.fail = False
    monkeypatch.setattr(cli.classify, "default_data_dir", lambda: ROOT / "data")
    monkeypatch.setattr(cli.ambr_client, "default_cache_dir", lambda: tmp_path / "ambr")
    monkeypatch.setattr(cli.meta_client, "default_cache_dir", lambda: tmp_path / "meta")
    monkeypatch.setattr(
        cli.HoyolabClient, "from_settings", classmethod(lambda cls, s: FakeHoyolab(state["roster"]))
    )
    return state


def test_format_plan_lists_creates_and_changes() -> None:
    first = plan_roster([snapshot()], [], "2026-11-28T20:05:00+00:00")
    text = cli.format_plan(first, dry_run=True)
    assert text.splitlines() == [
        "+ Fixture A",
        "Characters: 1 to create, 0 to update, 0 unchanged.",
    ]


def test_init_then_sync_then_sync_again_writes_nothing_the_second_time(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = workspace["fake"]
    assert cli.main(["init-notion"]) == cli.EXIT_OK
    assert "All five databases match the expected schema." in capsys.readouterr().out
    assert "NOTION_DS_CHARACTERS" in workspace["env"]
    assert "NOTION_DS_TEAMS" in workspace["env"]

    assert cli.main(["sync-roster"]) == cli.EXIT_OK
    assert "Characters: 1 created, 0 updated, 0 unchanged." in capsys.readouterr().out
    writes = len(fake.writes())

    assert cli.main(["sync-roster"]) == cli.EXIT_OK
    assert "Characters: 0 created, 0 updated, 1 unchanged." in capsys.readouterr().out
    assert len(fake.writes()) == writes
    assert fake.closed


def test_sync_roster_dry_run_writes_nothing(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["init-notion"])
    fake: FakeNotion = workspace["fake"]
    writes = len(fake.writes())
    workspace["roster"] = RosterResult(
        (snapshot(),), warnings=("Fixture B: something odd",), notes=("Fixture A: a note",)
    )
    capsys.readouterr()

    assert cli.main(["sync-roster", "--dry-run"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "+ Fixture A" in out
    assert "Dry run: nothing was written." in out
    assert "note: Fixture A: a note" in out
    assert "warning: Fixture B: something odd" in err
    assert len(fake.writes()) == writes


def test_sync_roster_reports_auth_failure(
    workspace: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["init-notion"])

    class Expired:
        async def fetch_roster(self) -> RosterResult:
            raise HoyolabAuthError("Character list: cookies rejected")

    monkeypatch.setattr(cli.HoyolabClient, "from_settings", classmethod(lambda cls, s: Expired()))
    capsys.readouterr()

    assert cli.main(["sync-roster"]) == cli.EXIT_FAILED
    assert "error: Character list: cookies rejected" in capsys.readouterr().err


def test_sync_roster_before_init_says_to_run_it(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["sync-roster"]) == cli.EXIT_FAILED
    assert "NOTION_DS_CHARACTERS is not set. Run init-notion." in capsys.readouterr().err


def test_missing_notion_token_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli.Settings, "load", classmethod(lambda cls: Settings()))
    assert cli.main(["sync-roster", "--dry-run"]) == cli.EXIT_FAILED
    assert "Missing in .env: NOTION_TOKEN" in capsys.readouterr().err


# init-notion


def test_init_notion_check_reports_problems(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["init-notion"])
    fake: FakeNotion = workspace["fake"]
    props = fake.sources[workspace["env"]["NOTION_DS_CHARACTERS"]]["properties"]
    props["Lvl"] = props.pop("Level")
    capsys.readouterr()

    assert cli.main(["init-notion", "--check"]) == cli.EXIT_FAILED
    err = capsys.readouterr().err
    assert "problem: Characters: property 'Level' is missing (renamed or deleted?)" in err


def test_init_notion_dry_run_writes_nothing(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["init-notion", "--dry-run"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Would create Characters with 28 properties" in out
    assert "Would create Teams with 9 properties" in out
    assert "Dry run: nothing was written." in out
    assert workspace["fake"].calls == []
    assert "NOTION_DS_CHARACTERS" not in workspace["env"]


# sync-needs and refresh-map

MAP_FIXTURES = Path(__file__).parent / "fixtures" / "map"


class FakeMapApi:
    """Stands in for hoyolab.map.MapApi, serving the map fixtures."""

    calls: list[str] = []
    fail = False

    async def __aenter__(self) -> FakeMapApi:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def __call__(self, name: str) -> Any:
        FakeMapApi.calls.append(name)
        if FakeMapApi.fail:
            raise MapError(f"{name}: HTTP 503")
        return json.loads((MAP_FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


async def no_sleep(seconds: float) -> None:
    return None


class FakeCalculator:
    def __init__(self) -> None:
        self.requests: list[CostRequest] = []

    async def fetch_cost(self, request: CostRequest) -> tuple[MaterialCost, ...]:
        self.requests.append(request)
        return (
            MaterialCost(202, "Mora", 1000 * (request.level_target - request.level_current)),
            MaterialCost(100030, "Glaze Lily", 168),
            MaterialCost(90000001, "Teachings of Freedom", 9),
            MaterialCost(90000002, "Fixture Drop", 18),
        )


@pytest.fixture
def needs_workspace(
    workspace: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> dict[str, Any]:
    calculator = FakeCalculator()
    workspace["calculator"] = calculator

    class Both(FakeHoyolab):
        async def fetch_cost(self, request: CostRequest) -> tuple[MaterialCost, ...]:
            return await calculator.fetch_cost(request)

    monkeypatch.setattr(
        cli.HoyolabClient, "from_settings", classmethod(lambda cls, s: Both(workspace["roster"]))
    )
    monkeypatch.setattr(cli, "MapApi", FakeMapApi)
    monkeypatch.setattr(cli, "AmbrApi", FakeAmbrApi)
    monkeypatch.setattr(cli, "pace_writes", no_sleep)
    FakeMapApi.calls = []
    FakeMapApi.fail = False
    FakeAmbrApi.calls = []
    FakeAmbrApi.fail = False
    monkeypatch.setattr(cli.hoyomap, "default_cache_dir", lambda: tmp_path / "map")
    monkeypatch.setattr(cli.ambr_client, "default_cache_dir", lambda: tmp_path / "ambr")
    monkeypatch.setattr(cli.cost_cache, "default_cache_dir", lambda: tmp_path / "calculator")

    workspace["roster"] = RosterResult((snapshot(level=70, ascension=4),))
    assert cli.main(["init-notion"]) == cli.EXIT_OK
    assert cli.main(["sync-roster"]) == cli.EXIT_OK
    fake: FakeNotion = workspace["fake"]
    (page,) = fake.pages_by_id.values()
    fake.set_property(page["id"], "Building", {"checkbox": True})
    fake.set_property(page["id"], "Target level", {"number": 90})
    workspace["character_page"] = page["id"]
    return workspace


def test_sync_needs_then_again_writes_nothing_and_skips_the_calculator(
    needs_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = needs_workspace["fake"]
    capsys.readouterr()

    assert cli.main(["sync-needs"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Calculator: 1 building, 1 asked" in out
    assert "Map: version bd70cde160dbd523926208d9fa8961a1 (fetched)." in out
    assert "+ material Glaze Lily (Local specialty)" in out
    assert "+ material Teachings of Freedom (Talent book)" in out
    assert "+ need Fixture A: Glaze Lily x168" in out
    assert "Materials: 4 created, 0 updated, 0 unchanged." in out
    assert "Needs: 4 created, 0 updated, 0 removed, 0 unchanged." in out
    assert "warning: Unclassified: Fixture Drop (item 90000002), needed by Fixture A." in err
    writes = len(fake.writes())

    assert cli.main(["sync-needs"]) == cli.EXIT_OK
    out, _ = capsys.readouterr()
    assert "Calculator: 1 building, 0 asked, 1 unchanged since last time" in out
    assert "(cached)" in out
    assert "Needs: 0 created, 0 updated, 0 removed, 4 unchanged." in out
    assert len(fake.writes()) == writes
    assert len(needs_workspace["calculator"].requests) == 1


def test_sync_needs_asks_again_when_a_target_changes(
    needs_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = needs_workspace["fake"]
    cli.main(["sync-needs"])
    fake.set_property(needs_workspace["character_page"], "Target level", {"number": 80})
    capsys.readouterr()

    assert cli.main(["sync-needs"]) == cli.EXIT_OK
    out, _ = capsys.readouterr()
    assert "Calculator: 1 building, 1 asked" in out
    assert "~ need Fixture A: Mora: Quantity 20000 -> 10000" in out
    assert "Needs: 0 created, 1 updated, 0 removed, 3 unchanged." in out
    assert len(needs_workspace["calculator"].requests) == 2


def test_sync_needs_dry_run_writes_nothing_to_notion(
    needs_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = needs_workspace["fake"]
    writes = len(fake.writes())
    capsys.readouterr()

    assert cli.main(["sync-needs", "--dry-run"]) == cli.EXIT_OK
    out, _ = capsys.readouterr()
    assert "Materials: 4 to create" in out
    assert "Dry run: nothing was written to Notion." in out
    assert "note:" not in out
    assert len(fake.writes()) == writes


def test_sync_needs_without_map_still_syncs(
    needs_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    FakeMapApi.fail = True
    capsys.readouterr()
    assert cli.main(["sync-needs"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Map: no data." in out
    assert "Needs: 4 created" in out
    assert "warning: Map: info: HTTP 503" in err
    assert "warning: Unclassified: Glaze Lily" in err


def test_sync_needs_reports_a_bad_data_file(
    needs_workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "domain_schedule.yaml").write_text("talent_books: 3\n", encoding="utf-8")
    (data / "material_overrides.yaml").write_text("", encoding="utf-8")
    monkeypatch.setattr(cli.classify, "default_data_dir", lambda: data)
    capsys.readouterr()

    assert cli.main(["sync-needs"]) == cli.EXIT_FAILED
    assert "error: domain_schedule.yaml: talent_books must be a list" in capsys.readouterr().err


def test_refresh_map_fetches_then_reuses_the_cache(
    needs_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    assert cli.main(["refresh-map", "--dry-run"]) == cli.EXIT_OK
    assert "would be fetched" in capsys.readouterr().out
    assert FakeMapApi.calls == ["info"]

    assert cli.main(["refresh-map"]) == cli.EXIT_OK
    assert "(fetched)" in capsys.readouterr().out
    assert cli.main(["refresh-map", "--dry-run"]) == cli.EXIT_OK
    assert "already cached" in capsys.readouterr().out


def test_sync_needs_names_a_character_with_no_targets(
    needs_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = needs_workspace["fake"]
    fake.set_property(needs_workspace["character_page"], "Target level", {"number": None})
    capsys.readouterr()

    assert cli.main(["sync-needs", "--dry-run"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "1 at target" in out
    assert "note: Fixture A: no target above the current levels" in out
    assert needs_workspace["calculator"].requests == []


def test_refresh_ambr_fetches_then_reuses_the_cache(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    assert cli.main(["refresh-ambr", "--dry-run"]) == cli.EXIT_OK
    assert "would be fetched" in capsys.readouterr().out
    assert FakeAmbrApi.calls == ["version"]

    assert cli.main(["refresh-ambr"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Ambr: version 72f1 (fetched)." in out
    assert "3 characters, 2 weapons, 5 domain items." in out
    assert cli.main(["refresh-ambr", "--dry-run"]) == cli.EXIT_OK
    assert "already cached" in capsys.readouterr().out


def test_sync_needs_uses_batch_compute_with_live_inventory(
    needs_workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class BatchFake(FakeHoyolab):
        async def fetch_batch_costs(self, requests: Any) -> BatchCostResult:
            return BatchCostResult(
                per_character={90000001: (MaterialCost(90200001, "Teachings of Contention", 9),)},
                overall=(MaterialCost(90200001, "Teachings of Contention", 9, lacking=4),),
                available={},
                sources={
                    90200001: BatchMaterialSource(
                        90200001,
                        "MT_DUNGEON",
                        domain_name="Blazing Ruins",
                        drop_days=("Mon", "Thu", "Sun"),
                    )
                },
                has_user_info=True,
            )

    monkeypatch.setattr(
        cli.HoyolabClient,
        "from_settings",
        classmethod(lambda cls, s: BatchFake(needs_workspace["roster"])),
    )
    capsys.readouterr()

    assert cli.main(["sync-needs"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "1 in batch (live inventory synced)" in out
    assert "Ambr: version 72f1 (cached)." in out
    assert "+ material Teachings of Contention (Talent book)" in out
    assert err == ""

    fake: FakeNotion = needs_workspace["fake"]
    mat_page = next(
        p
        for p in fake.pages_by_id.values()
        if p["data_source_id"] == needs_workspace["env"]["NOTION_DS_MATERIALS"]
    )
    assert mat_page["properties"]["Owned"] == {"type": "number", "number": 5}
    assert mat_page["properties"]["Region"] == {"type": "select", "select": {"name": "Natlan"}}


def test_sync_needs_falls_back_to_v2_compute_when_batch_fails(
    needs_workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calculator: FakeCalculator = needs_workspace["calculator"]

    class FailingBatch(FakeHoyolab):
        async def fetch_batch_costs(self, requests: Any) -> BatchCostResult:
            raise HoyolabError("Batch calculator: temporarily unavailable")

        async def fetch_cost(self, request: CostRequest) -> tuple[MaterialCost, ...]:
            return await calculator.fetch_cost(request)

    monkeypatch.setattr(
        cli.HoyolabClient,
        "from_settings",
        classmethod(lambda cls, s: FailingBatch(needs_workspace["roster"])),
    )
    capsys.readouterr()

    assert cli.main(["sync-needs"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Calculator: 1 building, 1 asked" in out
    assert "Batch calculator failed" in err


# daily

DAILY_NOW = datetime(2026, 11, 26, 19, 0, tzinfo=UTC)  # Thursday on the server


class FixedClock(Clock):
    def now_utc(self, now: datetime | None = None) -> datetime:
        return super().now_utc(now or DAILY_NOW)


def short_by(fake: FakeNotion, name: str, value: int) -> None:
    """Notion computes Short by. The fake doesn't, so set it by hand."""
    for page in fake.pages_by_id.values():
        title = page["properties"].get("Name", {}).get("title") or []
        if title and title[0]["plain_text"] == name and "Short by" in page["properties"]:
            fake.set_property(
                page["id"], "Short by", {"formula": {"type": "number", "number": value}}
            )
            return
    raise AssertionError(f"no Materials page {name}")


@pytest.fixture
def daily_workspace(
    needs_workspace: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> dict[str, Any]:
    assert cli.main(["sync-needs"]) == cli.EXIT_OK
    state: dict[str, Any] = {"notes": NOTES_FIXTURE}

    class WithNotes:
        async def fetch_notes(self) -> DailyNotes:
            if isinstance(state["notes"], Exception):
                raise state["notes"]
            return state["notes"]

    monkeypatch.setattr(cli.HoyolabClient, "from_settings", classmethod(lambda cls, s: WithNotes()))
    monkeypatch.setattr(cli, "Clock", FixedClock)
    fake: FakeNotion = needs_workspace["fake"]
    short_by(fake, "Glaze Lily", 168)
    short_by(fake, "Teachings of Freedom", 9)
    short_by(fake, "Fixture Drop", 18)
    needs_workspace["daily"] = state
    return needs_workspace


NOTES_FIXTURE = DailyNotes(
    current_resin=120,
    max_resin=200,
    resin_full_in_seconds=38400,
    completed_commissions=2,
    max_commissions=4,
    commission_reward_claimed=False,
    weekly_discounts_left=2,
    max_weekly_discounts=3,
    expeditions_finished=1,
    expeditions_out=3,
    max_expeditions=5,
    realm_currency=1800,
    max_realm_currency=2400,
    transformer_ready_in_seconds=None,
)


def test_daily_creates_the_page_then_writes_nothing(
    daily_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = daily_workspace["fake"]
    snap_path: Path = daily_workspace["snapshot_file"]
    capsys.readouterr()

    assert cli.main(["daily"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Server day: Thu 26 Nov." in out
    assert "Checklist:\n  Commissions: 2/4 done" in out
    assert "Today's Resin Plan: 1 step (20/127 resin)." in out
    assert (
        "  Forsaken Rift — Freedom: 1 run (20 resin, 1 regular) — "
        "Teachings of Freedom (9 short), for Fixture A."
    ) in out
    assert "0-Resin Overworld Tasks: 1 task." in out
    assert "  Glaze Lily: 168 short, for Fixture A. Liyue." in out
    assert "Daily page Thu 26 Nov: created." in out
    assert f"Snapshot: {snap_path}." in out
    assert "warning: Unclassified: Fixture Drop, needed by Fixture A." in err
    assert snap_path.is_file()
    snap_data = json.loads(snap_path.read_text(encoding="utf-8"))
    assert snap_data["schema_version"] == 1
    assert snap_data["server_day"] == "2026-11-26"
    writes = len(fake.writes())

    assert cli.main(["daily"]) == cli.EXIT_OK
    assert "Daily page Thu 26 Nov: unchanged." in capsys.readouterr().out
    assert len(fake.writes()) == writes


def test_daily_dry_run_writes_nothing(
    daily_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = daily_workspace["fake"]
    snap_path: Path = daily_workspace["snapshot_file"]
    writes = len(fake.writes())
    capsys.readouterr()
    assert cli.main(["daily", "--dry-run"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Daily page Thu 26 Nov: to create." in out
    assert f"Snapshot: {snap_path} (dry run, not written)." in out
    assert "Dry run: nothing was written to Notion." in out
    assert len(fake.writes()) == writes
    assert not snap_path.exists()


def test_daily_snapshot_flags_and_settings_override(
    daily_workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    default_snap: Path = daily_workspace["snapshot_file"]
    capsys.readouterr()

    # --no-snapshot skips writing snapshot.json
    assert cli.main(["daily", "--no-snapshot"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Snapshot:" not in out
    assert not default_snap.exists()

    # SNAPSHOT_FILE in env resolves relative to project_root()
    monkeypatch.setattr(cli, "project_root", lambda: tmp_path)
    daily_workspace["env"]["SNAPSHOT_FILE"] = "custom/from-env.json"
    assert cli.main(["daily"]) == cli.EXIT_OK
    env_snap = tmp_path / "custom" / "from-env.json"
    assert f"Snapshot: {env_snap}." in capsys.readouterr().out
    assert env_snap.is_file()

    # --snapshot-file overrides SNAPSHOT_FILE and resolves relative to cwd
    cwd_dir = tmp_path / "workdir"
    cwd_dir.mkdir()
    monkeypatch.chdir(cwd_dir)
    assert cli.main(["daily", "--snapshot-file", "cli-out/snap.json"]) == cli.EXIT_OK
    cli_snap = cwd_dir / "cli-out" / "snap.json"
    assert f"Snapshot: {cli_snap}." in capsys.readouterr().out
    assert cli_snap.is_file()


def test_daily_and_run_report_missing_or_bad_artifact_domains_before_notion(
    run_workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake: FakeNotion = run_workspace["fake"]
    bad_data = tmp_path / "bad_data"
    bad_data.mkdir()
    (bad_data / "domain_schedule.yaml").write_text("", encoding="utf-8")
    (bad_data / "material_overrides.yaml").write_text("", encoding="utf-8")
    (bad_data / "artifact_domains.yaml").write_text("domains: 123\n", encoding="utf-8")
    monkeypatch.setattr(cli.classify, "default_data_dir", lambda: bad_data)

    calls_before = len(fake.calls)
    capsys.readouterr()
    assert cli.main(["daily"]) == cli.EXIT_FAILED
    assert "error: artifact_domains.yaml: domains must be a list" in capsys.readouterr().err
    assert len(fake.calls) == calls_before

    # Missing artifact_domains.yaml also stops run cleanly without a traceback
    (bad_data / "artifact_domains.yaml").unlink()
    assert cli.main(["run", "--no-log"]) == cli.EXIT_FAILED
    out, err = capsys.readouterr()
    assert "error: artifact_domains.yaml:" in err
    assert "== run failed: the daily page was not written." in out


def test_daily_degrades_gracefully_when_ambr_fails(
    daily_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    # Remove cached ambr from fixture setup to force a failed Ambr fetch on standalone daily
    cache_dir = cli.ambr_client.default_cache_dir()
    if cache_dir.exists():
        import shutil

        shutil.rmtree(cache_dir)
    FakeAmbrApi.fail = True
    capsys.readouterr()

    assert cli.main(["daily"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Daily page Thu 26 Nov: created." in out
    assert "warning: Ambr: version: HTTP 503" in err
    assert daily_workspace["snapshot_file"].is_file()


def test_daily_reads_active_teams_for_shared_artifact_domain(
    daily_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = daily_workspace["fake"]
    # Mark existing Fixture A as Needs Artifacts, add a second char + active Team
    fake.set_property(daily_workspace["character_page"], "Building", {"checkbox": False})
    fake.set_property(
        daily_workspace["character_page"],
        "Build status",
        {"select": {"name": "Needs Artifacts"}},
    )
    fake.set_property(
        daily_workspace["character_page"],
        "Recommended set",
        {"rich_text": [{"text": {"content": "4pc Emblem of Severed Fate"}}]},
    )
    short_by(fake, "Glaze Lily", 0)
    short_by(fake, "Teachings of Freedom", 0)
    short_by(fake, "Fixture Drop", 0)

    import asyncio

    char2 = asyncio.run(
        fake.pages.create(
            parent={
                "type": "data_source_id",
                "data_source_id": daily_workspace["env"]["NOTION_DS_CHARACTERS"],
            },
            properties={
                "Name": {"title": [{"text": {"content": "Fixture B"}}]},
                "HoYo ID": {"number": 90000002},
                "Priority": {"number": 2},
                "Building": {"checkbox": False},
                "Build status": {"select": {"name": "Needs Artifacts"}},
                "Recommended set": {
                    "rich_text": [{"text": {"content": "4pc Emblem of Severed Fate"}}]
                },
            },
        )
    )
    asyncio.run(
        fake.pages.create(
            parent={
                "type": "data_source_id",
                "data_source_id": daily_workspace["env"]["NOTION_DS_TEAMS"],
            },
            properties={
                "Name": {"title": [{"text": {"content": "Emblem Duo"}}]},
                "Team key": {"rich_text": [{"text": {"content": "emblem-duo"}}]},
                "Active": {"checkbox": True},
                "Members": {
                    "relation": [{"id": daily_workspace["character_page"]}, {"id": char2["id"]}]
                },
                "Readiness %": {"number": 75},
                "Archetype": {"select": {"name": "National"}},
                "Notes": {"rich_text": [{"text": {"content": "Shared Emblem"}}]},
            },
        )
    )
    capsys.readouterr()

    assert cli.main(["daily"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Artifact — Momiji-Dyed Court: 6 runs (120 resin, 3 Condensed)" in out
    snap = json.loads(daily_workspace["snapshot_file"].read_text(encoding="utf-8"))
    assert len(snap["teams"]) == 1
    assert snap["teams"][0]["key"] == "emblem-duo"
    assert snap["resin_plan"]["steps"][0]["source"] == "Momiji-Dyed Court"


def test_daily_with_expired_cookies_still_writes_the_page(
    daily_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = daily_workspace["fake"]
    daily_workspace["daily"]["notes"] = HoyolabAuthError("Real-Time Notes: cookies rejected")
    capsys.readouterr()

    assert cli.main(["daily"]) == cli.EXIT_FAILED
    out, err = capsys.readouterr()
    assert "Daily page Thu 26 Nov: created." in out
    assert "warning: Real-Time Notes: cookies rejected" in err
    (create,) = [p for m, p in fake.writes() if m == "pages.create" and "children" in p]
    assert "Resin at sync" not in create["properties"]


# run


@pytest.fixture
def run_workspace(
    daily_workspace: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> dict[str, Any]:
    """HoYoLAB with roster, calculator and notes, where any step can be made to fail."""
    state: dict[str, Any] = {"roster": daily_workspace["roster"], "calls": []}
    calculator: FakeCalculator = daily_workspace["calculator"]
    notes_state = daily_workspace["daily"]

    class Everything:
        async def fetch_roster(self) -> RosterResult:
            state["calls"].append("roster")
            if isinstance(state["roster"], Exception):
                raise state["roster"]
            return state["roster"]

        async def fetch_cost(self, request: CostRequest) -> tuple[MaterialCost, ...]:
            state["calls"].append("cost")
            return await calculator.fetch_cost(request)

        async def fetch_notes(self) -> DailyNotes:
            state["calls"].append("notes")
            if isinstance(notes_state["notes"], Exception):
                raise notes_state["notes"]
            return notes_state["notes"]

    monkeypatch.setattr(
        cli.HoyolabClient, "from_settings", classmethod(lambda cls, s: Everything())
    )
    daily_workspace["run"] = state
    return daily_workspace


def daily_creates(fake: FakeNotion) -> list[dict[str, Any]]:
    return [p for m, p in fake.writes() if m == "pages.create" and "children" in p]


def page_text(create: dict[str, Any]) -> list[str]:
    texts = []
    for block in create["children"]:
        body = block[block["type"]]
        texts.append("".join(part["text"]["content"] for part in body.get("rich_text", ())))
    return texts


def test_run_does_every_step_then_writes_nothing(
    run_workspace: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = run_workspace["fake"]
    log = tmp_path / "logs" / "run.log"
    capsys.readouterr()

    assert cli.main(["run", "--log-file", str(log)]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert out.startswith(
        "== run at 2026-11-26T14:00-05:00 (2026-11-26T19:00+00:00), server day Thu 26 Nov\n"
    )
    for section in (
        "-- refresh-map",
        "-- sync-roster",
        "-- recommend",
        "-- sync-needs",
        "-- daily",
    ):
        assert section in out
    assert "Skipped: no meta data configured." in out
    assert "Daily page Thu 26 Nov: created." in out
    assert out.rstrip().endswith("== run finished.")
    assert len(daily_creates(fake)) == 1
    writes = len(fake.writes())

    assert cli.main(["run", "--log-file", str(log)]) == cli.EXIT_OK
    assert "Daily page Thu 26 Nov: unchanged." in capsys.readouterr().out
    assert len(fake.writes()) == writes

    logged = log.read_text(encoding="utf-8")
    assert logged.count("== run at ") == 2
    assert logged.count("== run finished.") == 2
    assert "warning: Unclassified: Fixture Drop" in logged


def test_run_with_expired_cookies_skips_roster_and_needs_but_writes_the_page(
    run_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = run_workspace["fake"]
    run_workspace["run"]["roster"] = HoyolabAuthError(
        "Character list: HoYoLAB rejected the cookies. Refresh them in .env."
    )
    capsys.readouterr()

    assert cli.main(["run", "--no-log"]) == cli.EXIT_FAILED
    out, err = capsys.readouterr()
    assert "-- sync-needs\nSkipped: the cookies were rejected." in out
    assert "Daily page Thu 26 Nov: created." in out
    assert "== run finished with problems: 1 failed or skipped." in out
    # Notes would fail the same way, so they aren't asked for again.
    assert run_workspace["run"]["calls"] == ["roster"]
    (create,) = daily_creates(fake)
    text = page_text(create)
    warning = (
        "Roster and needs not synced: Character list: HoYoLAB rejected the cookies. "
        "Refresh them in .env."
    )
    assert text.count(warning) == 1
    assert "Resin and commissions unavailable this run. See warnings." in text
    assert "Resin at sync" not in create["properties"]
    assert f"warning: {warning}" in err


def test_run_with_a_captcha_stops_that_step_only(
    run_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = run_workspace["fake"]
    run_workspace["run"]["roster"] = HoyolabCaptchaError(
        "Character list: HoYoLAB asked for a captcha."
    )
    capsys.readouterr()

    assert cli.main(["run", "--no-log"]) == cli.EXIT_FAILED
    out = capsys.readouterr().out
    assert "-- sync-roster\nFailed: Character list: HoYoLAB asked for a captcha." in out
    assert "Needs: 0 created, 0 updated, 0 removed, 4 unchanged." in out
    assert run_workspace["run"]["calls"] == ["roster", "notes"]
    (create,) = daily_creates(fake)
    assert "Roster not synced: Character list: HoYoLAB asked for a captcha." in page_text(create)
    assert create["properties"]["Resin at sync"] == {"number": 120}


def test_run_with_a_broken_schema_stops_before_the_page(
    run_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = run_workspace["fake"]
    props = fake.sources[run_workspace["env"]["NOTION_DS_CHARACTERS"]]["properties"]
    props["Lvl"] = props.pop("Level")
    capsys.readouterr()

    assert cli.main(["run", "--no-log"]) == cli.EXIT_FAILED
    out, err = capsys.readouterr()
    assert "Level" in err
    assert "== run failed: the daily page was not written." in out
    assert daily_creates(fake) == []


def test_run_dry_run_writes_nothing(
    run_workspace: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = run_workspace["fake"]
    writes = len(fake.writes())
    capsys.readouterr()
    assert cli.main(["run", "--dry-run", "--log-file", str(tmp_path / "run.log")]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "server day Thu 26 Nov, dry run" in out
    assert "Daily page Thu 26 Nov: to create." in out
    assert len(fake.writes()) == writes


def test_tee_skips_a_missing_console() -> None:
    import io

    log = io.StringIO()
    tee = cli._Tee(None, log)
    print("hello", file=tee)
    assert log.getvalue() == "hello\n"


def test_sync_roster_writes_visuals_and_build_card_for_building_character(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["init-notion"])
    fake: FakeNotion = workspace["fake"]
    workspace["roster"] = RosterResult(
        (
            snapshot(
                hoyo_id=10000073,
                name="Nahida",
                element="Dendro",
                weapon_type="Catalyst",
                icon="https://example.invalid/nahida-icon.png",
                display_image="https://example.invalid/nahida-display.png",
            ),
        )
    )
    assert cli.main(["sync-roster"]) == cli.EXIT_OK
    (page,) = [
        p
        for p in fake.pages_by_id.values()
        if p["data_source_id"] == workspace["env"]["NOTION_DS_CHARACTERS"]
    ]
    assert external_url(page.get("icon")) == "https://example.invalid/nahida-icon.png"
    assert (
        external_url(page.get("cover"))
        == "https://gi.yatta.moe/assets/UI/namecard/UI_NameCardPic_Nahida_P.png"
    )
    assert fake.visible_blocks(page["id"]) == []

    # Mark Building and add a user note; sync-roster writes Build Card only for Building.
    fake.set_property(page["id"], "Building", {"checkbox": True})
    fake.set_property(page["id"], "Target level", {"number": 90})
    capsys.readouterr()

    assert cli.main(["sync-roster"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Build cards: 1 updated, 0 unchanged." in out
    assert fake.visible_blocks(page["id"])[-1]["type"] == "divider"

    # Rerun makes zero writes.
    writes = len(fake.writes())
    assert cli.main(["sync-roster"]) == cli.EXIT_OK
    assert "Build cards: 0 updated, 1 unchanged." in capsys.readouterr().out
    assert len(fake.writes()) == writes


# sync-meta


META_FIXTURE = Path(__file__).parent / "fixtures" / "meta" / "meta_valid.json"


class FakeMetaApi:
    """Stands in for gplanner.meta.client.MetaApi, serving meta_valid.json."""

    calls: list[tuple[str, str | None]] = []
    fail: Exception | None = None
    payload: dict[str, Any] | None = None

    def __init__(self, url: str, *, token: str | None = None, **_: Any) -> None:
        self.url = url
        self.token = token

    async def __aenter__(self) -> FakeMetaApi:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def __call__(self) -> Any:
        FakeMetaApi.calls.append((self.url, self.token))
        if FakeMetaApi.fail is not None:
            raise FakeMetaApi.fail
        if FakeMetaApi.payload is not None:
            return FakeMetaApi.payload
        return json.loads(META_FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def meta_workspace(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    env: dict[str, str] = {}
    real_load = Settings.load
    monkeypatch.setenv("GPLANNER_HOME", str(tmp_path))
    monkeypatch.setattr(cli.Settings, "load", classmethod(lambda cls: real_load(dict(env))))
    monkeypatch.setattr(meta_client, "MetaApi", FakeMetaApi)
    FakeMetaApi.calls = []
    FakeMetaApi.fail = None
    FakeMetaApi.payload = None
    return {"env": env, "cache_dir": tmp_path / ".cache" / "meta"}


def test_sync_meta_file_dry_run_then_caches(
    meta_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    cache_dir: Path = meta_workspace["cache_dir"]

    assert cli.main(["sync-meta", "--dry-run", "--file", str(META_FIXTURE)]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Meta: version 5.3-2026w49 (game 5.3, file)." in out
    assert "5 characters, 2 teams, 4 sources." in out
    assert "would be cached" in out
    assert "Dry run: nothing was cached." in out
    assert err == ""
    assert not cache_dir.exists()

    assert cli.main(["sync-meta", "--file", str(META_FIXTURE)]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Meta: version 5.3-2026w49 (game 5.3, file)." in out
    assert "Dry run" not in out
    assert err == ""
    assert (cache_dir / "5.3-2026w49" / "meta.json").is_file()

    assert cli.main(["sync-meta", "--dry-run", "--file", str(META_FIXTURE)]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "already cached" in out
    assert "would be cached" not in out
    assert err == ""


def test_sync_meta_remote_fetches_reuses_cache_and_falls_back(
    meta_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    meta_workspace["env"]["META_URL"] = "https://meta.example.invalid/meta.json"
    meta_workspace["env"]["META_TOKEN"] = "cli-secret-token"

    assert cli.main(["sync-meta"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Meta: version 5.3-2026w49 (game 5.3, fetched)." in out
    assert FakeMetaApi.calls == [("https://meta.example.invalid/meta.json", "cli-secret-token")]
    assert err == ""

    assert cli.main(["sync-meta"]) == cli.EXIT_OK
    out, _ = capsys.readouterr()
    assert "Meta: version 5.3-2026w49 (game 5.3, cached)." in out

    FakeMetaApi.fail = MetaError("HTTP 503")
    assert cli.main(["sync-meta"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Meta: version 5.3-2026w49 (game 5.3, old cache)." in out
    assert "warning: Meta: HTTP 503" in err

    # On old cache, --dry-run must not report "already cached" or "would be cached".
    assert cli.main(["sync-meta", "--dry-run"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Meta: version 5.3-2026w49 (game 5.3, old cache)." in out
    assert "already cached" not in out
    assert "would be cached" not in out
    assert "Dry run: nothing was cached." in out
    assert "warning: Meta: HTTP 503" in err


def test_sync_meta_missing_source_without_cache_exits_failed(
    meta_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["sync-meta"]) == cli.EXIT_FAILED
    out, err = capsys.readouterr()
    assert "Meta: no data." in out
    assert "warning: Meta: neither META_FILE nor META_URL is configured." in err


def test_sync_meta_invalid_config_exits_failed(
    meta_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    meta_workspace["env"]["META_URL"] = "ftp://invalid.example/meta.json"
    assert cli.main(["sync-meta"]) == cli.EXIT_FAILED
    assert "error: META_URL" in capsys.readouterr().err


# recommend & pipeline integration


def _recommend_roster() -> RosterResult:
    return RosterResult(
        (
            snapshot(
                hoyo_id=10000073,
                name="Nahida",
                element="Dendro",
                weapon_type="Catalyst",
                rarity=5,
                level=80,
                ascension=5,
                constellation=0,
                talents=Talents(1, 6, 6),
                weapon=WeaponSnapshot(14511, "A Thousand Floating Dreams", 5, 80, 5, 1),
                icon="https://example.invalid/nahida.png",
            ),
            snapshot(
                hoyo_id=10000025,
                name="Xingqiu",
                element="Hydro",
                weapon_type="Sword",
                rarity=4,
                level=80,
                ascension=5,
                constellation=6,
                talents=Talents(1, 6, 6),
                weapon=WeaponSnapshot(11403, "Sacrificial Sword", 4, 80, 5, 5),
            ),
            snapshot(
                hoyo_id=10000089,
                name="Furina",
                element="Hydro",
                weapon_type="Sword",
                rarity=5,
                level=80,
                ascension=5,
                constellation=0,
                talents=Talents(1, 6, 6),
                weapon=WeaponSnapshot(11426, "Fleuve Cendre Ferryman", 4, 80, 5, 5),
            ),
            snapshot(
                hoyo_id=10000065,
                name="Kuki Shinobu",
                element="Electro",
                weapon_type="Sword",
                rarity=4,
                level=80,
                ascension=5,
                constellation=2,
                talents=Talents(1, 6, 1),
                weapon=WeaponSnapshot(11407, "Iron Sting", 4, 80, 5, 1),
            ),
        )
    )


def _page_prop(page: dict[str, Any], prop: str) -> Any:
    from gplanner.notion.props import decode

    return decode(page["properties"][prop])


def test_recommend_dry_run_then_apply_and_idempotent_repeat(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    workspace["roster"] = _recommend_roster()
    assert cli.main(["init-notion"]) == cli.EXIT_OK
    assert cli.main(["sync-roster"]) == cli.EXIT_OK
    fake: FakeNotion = workspace["fake"]
    writes_before = len(fake.writes())
    capsys.readouterr()

    assert cli.main(["recommend", "--dry-run", "--file", str(META_FIXTURE)]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Meta: version 5.3-2026w49 (game 5.3, file)." in out
    assert "Teams: 1 to create, 0 to update, 0 unchanged." in out
    assert "Active teams: Nahida Double Hydro Hyperbloom." in out
    assert "Characters (auto-pilot): 4 to update, 0 unchanged." in out
    assert "Dry run: nothing was written to Notion." in out
    assert err and all("not found in AmbrData." in line for line in err.splitlines())
    assert len(fake.writes()) == writes_before
    assert not cli.meta_client.default_cache_dir().exists()

    assert cli.main(["recommend", "--file", str(META_FIXTURE)]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Teams: 1 created, 0 updated, 0 unchanged." in out
    assert "Characters (auto-pilot): 4 updated, 0 unchanged." in out
    assert err and all("not found in AmbrData." in line for line in err.splitlines())

    team_pages = [
        p
        for p in fake.pages_by_id.values()
        if p["data_source_id"] == workspace["env"]["NOTION_DS_TEAMS"]
    ]
    assert len(team_pages) == 1
    assert _page_prop(team_pages[0], "Team key") == "nahida-hyperbloom"
    assert _page_prop(team_pages[0], "Active") is True
    assert len(_page_prop(team_pages[0], "Members")) == 4

    char_pages = [
        p
        for p in fake.pages_by_id.values()
        if p["data_source_id"] == workspace["env"]["NOTION_DS_CHARACTERS"]
    ]
    nahida = next(p for p in char_pages if _page_prop(p, "HoYo ID") == 10000073)
    assert _page_prop(nahida, "Building") is True
    assert _page_prop(nahida, "Target level") == 90
    assert _page_prop(nahida, "Target Skill") == 9
    assert _page_prop(nahida, "Build status") == "Building"

    writes_after = len(fake.writes())
    assert cli.main(["recommend", "--file", str(META_FIXTURE)]) == cli.EXIT_OK
    out, _ = capsys.readouterr()
    assert "Teams: 0 created, 0 updated, 1 unchanged." in out
    assert "Characters (auto-pilot): 0 updated, 4 unchanged." in out
    assert len(fake.writes()) == writes_after


def test_recommend_respects_manual_override_on_characters_and_teams(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    workspace["roster"] = _recommend_roster()
    assert cli.main(["init-notion"]) == cli.EXIT_OK
    assert cli.main(["sync-roster"]) == cli.EXIT_OK
    assert cli.main(["recommend", "--file", str(META_FIXTURE)]) == cli.EXIT_OK

    fake: FakeNotion = workspace["fake"]
    nahida = next(
        p
        for p in fake.pages_by_id.values()
        if p["data_source_id"] == workspace["env"]["NOTION_DS_CHARACTERS"]
        and _page_prop(p, "HoYo ID") == 10000073
    )
    fake.set_property(nahida["id"], "Manual override", {"checkbox": True})
    fake.set_property(nahida["id"], "Building", {"checkbox": False})
    fake.set_property(nahida["id"], "Target level", {"number": 80})

    team_page = next(
        p
        for p in fake.pages_by_id.values()
        if p["data_source_id"] == workspace["env"]["NOTION_DS_TEAMS"]
    )
    fake.set_property(team_page["id"], "Manual override", {"checkbox": True})
    fake.set_property(team_page["id"], "Active", {"checkbox": False})
    capsys.readouterr()

    assert cli.main(["recommend", "--file", str(META_FIXTURE)]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Active teams: none." in out

    assert _page_prop(nahida, "Manual override") is True
    assert _page_prop(nahida, "Building") is False
    assert _page_prop(nahida, "Target level") == 80
    assert _page_prop(team_page, "Manual override") is True
    assert _page_prop(team_page, "Active") is False


def test_recommend_without_meta_exits_failed(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["init-notion"]) == cli.EXIT_OK
    capsys.readouterr()
    assert cli.main(["recommend"]) == cli.EXIT_FAILED
    out, err = capsys.readouterr()
    assert "Meta: no data." in out
    assert "warning: Meta: neither META_FILE nor META_URL is configured." in err


def test_run_pipeline_feeds_recommend_targets_into_sync_needs(
    run_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = run_workspace["fake"]
    # Clear pre-marked Building on Fixture A and swap to the 4-character meta roster.
    fake.set_property(run_workspace["character_page"], "Building", {"checkbox": False})
    run_workspace["run"]["roster"] = _recommend_roster()
    run_workspace["env"]["META_FILE"] = str(META_FIXTURE)
    capsys.readouterr()

    assert cli.main(["run", "--no-log"]) == cli.EXIT_OK
    out, _ = capsys.readouterr()
    order = [
        out.index("-- refresh-map"),
        out.index("-- sync-roster"),
        out.index("-- recommend"),
        out.index("-- sync-needs"),
        out.index("-- daily"),
    ]
    assert order == sorted(order)
    assert "Active teams: Nahida Double Hydro Hyperbloom." in out
    assert "Calculator: 4 building, 4 asked" in out
    assert "Daily page Thu 26 Nov: created." in out


def test_run_with_old_meta_cache_forwards_warning_to_daily_and_exits_ok(
    run_workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(meta_client, "MetaApi", FakeMetaApi)
    FakeMetaApi.calls = []
    FakeMetaApi.fail = None
    FakeMetaApi.payload = None

    run_workspace["run"]["roster"] = _recommend_roster()
    run_workspace["env"]["META_URL"] = "https://meta.example.invalid/meta.json"
    assert cli.main(["sync-meta"]) == cli.EXIT_OK

    FakeMetaApi.fail = MetaError("HTTP 503")
    capsys.readouterr()
    assert cli.main(["run", "--no-log"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Meta: version 5.3-2026w49 (game 5.3, old cache)." in out
    assert "warning: Meta: HTTP 503" in err
    assert "== run finished." in out

    (create,) = daily_creates(run_workspace["fake"])
    text = page_text(create)
    assert any("Meta: HTTP 503" in line for line in text)
    assert any("older cache" in line for line in text)


def test_run_with_failing_configured_meta_records_failure_and_continues(
    run_workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(meta_client, "MetaApi", FakeMetaApi)
    FakeMetaApi.calls = []
    FakeMetaApi.fail = MetaError("HTTP 503")
    FakeMetaApi.payload = None
    run_workspace["env"]["META_URL"] = "https://meta.example.invalid/meta.json"
    capsys.readouterr()

    assert cli.main(["run", "--no-log"]) == cli.EXIT_FAILED
    out = capsys.readouterr().out
    assert "-- recommend\nFailed:" in out
    assert "Daily page Thu 26 Nov: created." in out
    (create,) = daily_creates(run_workspace["fake"])
    assert any("Recommendations not synced:" in line for line in page_text(create))


def test_run_with_broken_teams_schema_stops_before_daily(
    run_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = run_workspace["fake"]
    props = fake.sources[run_workspace["env"]["NOTION_DS_TEAMS"]]["properties"]
    props["TeamKeyRenamed"] = props.pop("Team key")
    capsys.readouterr()

    assert cli.main(["run", "--no-log"]) == cli.EXIT_FAILED
    out, err = capsys.readouterr()
    assert "Team key" in err
    assert "== run failed: the daily page was not written." in out
    assert daily_creates(fake) == []


def test_run_forwards_roster_recommend_meta_and_ambr_into_snapshot_without_refetch(
    run_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = run_workspace["fake"]
    fake.set_property(run_workspace["character_page"], "Building", {"checkbox": False})
    run_workspace["run"]["roster"] = _recommend_roster()
    run_workspace["env"]["META_FILE"] = str(META_FIXTURE)
    run_workspace["env"]["GENSHIN_UID"] = "999999999"
    run_workspace["env"]["NOTION_TOKEN"] = "secret-token-value"
    run_workspace["run"]["calls"].clear()
    FakeAmbrApi.calls.clear()
    capsys.readouterr()

    assert cli.main(["run", "--no-log"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    snap_path: Path = run_workspace["snapshot_file"]
    assert f"Snapshot: {snap_path}." in out
    assert snap_path.is_file()

    # HoYoLAB roster and notes fetched once each; Ambr fetched at most once (during sync-roster).
    assert run_workspace["run"]["calls"].count("roster") == 1
    assert run_workspace["run"]["calls"].count("notes") == 1
    assert FakeAmbrApi.calls.count("version") <= 1

    raw = snap_path.read_text(encoding="utf-8")
    assert "999999999" not in raw
    assert "secret-token-value" not in raw
    snap = json.loads(raw)
    assert snap["meta"]["version"] == "5.3-2026w49"
    assert snap["teams"] and "slots" in snap["teams"][0]
    nahida = next(c for c in snap["characters"] if c["hoyo_id"] == 10000073)
    assert nahida["roster"] is not None
    assert nahida["recommendation"] is not None


def test_run_dry_run_and_no_snapshot_never_write_snapshot(
    run_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    snap_path: Path = run_workspace["snapshot_file"]
    capsys.readouterr()
    assert cli.main(["run", "--dry-run", "--no-log"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert f"Snapshot: {snap_path} (dry run, not written)." in out
    assert not snap_path.exists()

    assert cli.main(["run", "--no-log", "--no-snapshot"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Snapshot:" not in out
    assert not snap_path.exists()


# web ingest & push-web


def test_daily_auto_ingest_pushes_skips_and_warns_non_fatally(
    daily_workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pushed: list[tuple[str | None, str]] = []
    outcome: dict[str, Any] = {
        "result": IngestResult(
            snapshot_id="snap-abc",
            server_day="2026-11-26",
            schema_version=1,
        )
    }

    async def fake_push_snapshot(settings: Settings, payload: Any, **_: Any) -> IngestResult:
        pushed.append((settings.web_ingest_url, payload["server_day"]))
        if outcome["result"] is None:
            raise WebIngestError("HTTP 503: service unavailable")
        return outcome["result"]

    monkeypatch.setattr(cli, "push_snapshot", fake_push_snapshot)

    daily_workspace["env"]["WEB_INGEST_URL"] = "http://127.0.0.1:8787"
    daily_workspace["env"]["WEB_INGEST_TOKEN"] = "ingest-token"
    capsys.readouterr()

    # 1. Dry run skips push and prints dry-run ingest status.
    assert cli.main(["daily", "--dry-run"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Web ingest: dry run, not pushed." in out
    assert pushed == []

    # 2. --no-ingest skips push even when snapshot is written.
    assert cli.main(["daily", "--no-ingest"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Web ingest:" not in out
    assert pushed == []

    # 3. --no-snapshot skips push as well.
    assert cli.main(["daily", "--no-snapshot"]) == cli.EXIT_OK
    assert pushed == []
    capsys.readouterr()

    # 4. Normal daily writes snapshot and pushes automatically.
    assert cli.main(["daily"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Web ingest: pushed (snapshot snap-abc)." in out
    assert pushed == [("http://127.0.0.1:8787", "2026-11-26")]
    assert "Web ingest" not in err

    # 5. WebIngestError warns on stderr without failing daily exit code.
    outcome["result"] = None
    assert cli.main(["daily"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Daily page Thu 26 Nov: unchanged." in out
    assert "Web ingest: pushed" not in out
    assert "warning: Web ingest failed: HTTP 503: service unavailable" in err

    # 6. Missing WEB_INGEST_TOKEN warns on stderr without failing daily exit code.
    del daily_workspace["env"]["WEB_INGEST_TOKEN"]
    assert cli.main(["daily"]) == cli.EXIT_OK
    _, err = capsys.readouterr()
    assert "warning: Web ingest skipped: WEB_INGEST_TOKEN is not set." in err


def test_run_auto_ingest_respects_no_ingest_and_warns_non_fatally(
    run_workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pushed: list[str] = []
    fail_ingest = {"fail": False}

    async def fake_push_snapshot(settings: Settings, payload: Any, **_: Any) -> IngestResult:
        pushed.append(payload["server_day"])
        if fail_ingest["fail"]:
            raise WebIngestError("connection refused")
        return IngestResult(
            snapshot_id="snap-run-1",
            server_day=payload["server_day"],
            schema_version=1,
        )

    monkeypatch.setattr(cli, "push_snapshot", fake_push_snapshot)
    run_workspace["env"]["WEB_INGEST_URL"] = "http://127.0.0.1:8787"
    run_workspace["env"]["WEB_INGEST_TOKEN"] = "run-secret"
    capsys.readouterr()

    assert cli.main(["run", "--no-log", "--no-ingest"]) == cli.EXIT_OK
    assert pushed == []
    capsys.readouterr()

    assert cli.main(["run", "--no-log"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Web ingest: pushed (snapshot snap-run-1)." in out
    assert "== run finished." in out
    assert pushed == ["2026-11-26"]

    fail_ingest["fail"] = True
    assert cli.main(["run", "--no-log"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "== run finished." in out
    assert "warning: Web ingest failed: connection refused" in err


def test_push_web_command_handles_validation_dry_run_push_and_errors(
    workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    snap_path: Path = workspace["snapshot_file"]
    valid_payload = {
        "schema_version": 1,
        "generated_at": "2026-12-06T04:00:00+00:00",
        "server_day": "2026-12-06",
        "title": "Sun 6 Dec",
        "is_server_monday": False,
        "next_reset_utc": "2026-12-06T20:00:00+00:00",
        "local_tz": "America/New_York",
        "notes": None,
        "resin_plan": {"budget": {"total_available": 180}, "steps": [], "overworld_tasks": []},
        "meta": None,
        "teams": [],
        "characters": [],
        "materials": [],
        "warnings": [],
    }
    pushed: list[tuple[str | None, dict[str, Any]]] = []
    fail_push = {"fail": False}

    async def fake_push_snapshot(settings: Settings, payload: Any, **_: Any) -> IngestResult:
        pushed.append((settings.web_ingest_url, dict(payload)))
        if fail_push["fail"]:
            raise WebIngestError("HTTP 401: Unauthorized")
        return IngestResult(
            snapshot_id="snap-cli-99",
            server_day=payload["server_day"],
            schema_version=1,
        )

    monkeypatch.setattr(cli, "push_snapshot", fake_push_snapshot)

    # 1. Missing WEB_INGEST_URL -> error
    assert cli.main(["push-web"]) == cli.EXIT_FAILED
    assert "error: WEB_INGEST_URL is not set." in capsys.readouterr().err

    # 2. Missing WEB_INGEST_TOKEN -> error
    workspace["env"]["WEB_INGEST_URL"] = "http://127.0.0.1:8787"
    assert cli.main(["push-web"]) == cli.EXIT_FAILED
    assert "error: WEB_INGEST_TOKEN is not set." in capsys.readouterr().err

    # 3. Missing snapshot file -> error
    workspace["env"]["WEB_INGEST_TOKEN"] = "cli-ingest-secret"
    assert cli.main(["push-web"]) == cli.EXIT_FAILED
    assert "error: cannot read snapshot file" in capsys.readouterr().err

    # 4. Invalid snapshot file -> error
    snap_path.parent.mkdir(parents=True, exist_ok=True)
    snap_path.write_text('{"schema_version": 99}', encoding="utf-8")
    assert cli.main(["push-web"]) == cli.EXIT_FAILED
    assert "error: snapshot schema_version must be 1" in capsys.readouterr().err

    # 5. --dry-run validates without calling push_snapshot
    snap_path.write_text(json.dumps(valid_payload), encoding="utf-8")
    assert cli.main(["push-web", "--dry-run"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert f"Web ingest: {snap_path} -> http://127.0.0.1:8787/api/ingest" in out
    assert "dry run, not pushed" in out
    assert "Dry run: nothing was pushed." in out
    assert pushed == []

    # 6. Normal push succeeds
    assert cli.main(["push-web"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert (
        f"Web ingest: pushed {snap_path} -> http://127.0.0.1:8787/api/ingest "
        "(snapshot snap-cli-99, 2026-12-06)."
    ) in out
    assert len(pushed) == 1

    # 7. --snapshot-file resolves relative to cwd
    cwd_dir = tmp_path / "cwd"
    cwd_dir.mkdir()
    rel_snap = cwd_dir / "custom.json"
    rel_snap.write_text(json.dumps(valid_payload), encoding="utf-8")
    monkeypatch.chdir(cwd_dir)
    assert cli.main(["push-web", "--snapshot-file", "custom.json"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert f"Web ingest: pushed {rel_snap} -> http://127.0.0.1:8787/api/ingest" in out
    assert len(pushed) == 2

    # 8. WebIngestError on push returns EXIT_FAILED
    fail_push["fail"] = True
    assert cli.main(["push-web", "--file", str(snap_path)]) == cli.EXIT_FAILED
    assert "error: HTTP 401: Unauthorized" in capsys.readouterr().err

    # 9. Invalid JSON syntax in snapshot file -> error
    broken_path = cwd_dir / "broken.json"
    broken_path.write_text("{not-json", encoding="utf-8")
    assert cli.main(["push-web", "--file", "broken.json"]) == cli.EXIT_FAILED
    assert "error: invalid JSON in snapshot file" in capsys.readouterr().err

    # 10. Relative --file with --dry-run succeeds when valid and fails when token missing
    sub_dir = cwd_dir / "nested"
    sub_dir.mkdir()
    nested_snap = sub_dir / "snap.json"
    nested_snap.write_text(json.dumps(valid_payload), encoding="utf-8")
    assert cli.main(["push-web", "--file", "nested/snap.json", "--dry-run"]) == cli.EXIT_OK
    assert f"Web ingest: {nested_snap}" in capsys.readouterr().out

    del workspace["env"]["WEB_INGEST_TOKEN"]
    assert cli.main(["push-web", "--file", "nested/snap.json", "--dry-run"]) == cli.EXIT_FAILED
    assert "error: WEB_INGEST_TOKEN is not set." in capsys.readouterr().err


# W2d tests: sync-meta --strict, D-06 fallback, D-08 build cards,
# D-10 weapon costing, D-22 ambr warnings


def _write_local_meta(
    root: Path,
    payload: dict[str, Any] | str,
) -> Path:
    dest = root / "meta-n8n" / "output" / "meta.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(payload, str):
        dest.write_text(payload, encoding="utf-8")
    else:
        dest.write_text(json.dumps(payload), encoding="utf-8")
    return dest


def _block_texts(blocks: list[dict[str, Any]]) -> list[str]:
    texts = []
    for block in blocks:
        body = block[block["type"]]
        texts.append(
            "".join(
                part.get("plain_text") or part.get("text", {}).get("content", "")
                for part in body.get("rich_text", ())
            )
        )
    return texts


def test_sync_meta_strict_checks_cache_dry_run_and_semantic_errors(
    meta_workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "AmbrApi", FakeAmbrApi)
    FakeAmbrApi.calls = []
    FakeAmbrApi.fail = False

    # 1. Default sync-meta without --strict keeps err == "" on meta_valid.json.
    assert cli.main(["sync-meta", "--dry-run", "--file", str(META_FIXTURE)]) == cli.EXIT_OK
    _, err = capsys.readouterr()
    assert err == ""
    assert FakeAmbrApi.calls == []

    # 2. --dry-run --strict without Ambr cache emits warning and does NOT call AmbrApi.
    #    Use a single-team meta whose slots all exist in characters[].
    clean_meta = json.loads(META_FIXTURE.read_text(encoding="utf-8"))
    clean_meta["teams"] = [clean_meta["teams"][0]]
    clean_file = tmp_path / "clean_meta.json"
    clean_file.write_text(json.dumps(clean_meta), encoding="utf-8")
    assert (
        cli.main(["sync-meta", "--dry-run", "--strict", "--file", str(clean_file)]) == cli.EXIT_OK
    )
    _, err = capsys.readouterr()
    assert "no cached Project Amber data available for --dry-run --strict" in err
    assert FakeAmbrApi.calls == []

    # 3. --dry-run --strict catches meta-only semantic issues even without Ambr cache.
    bad_meta = json.loads(META_FIXTURE.read_text(encoding="utf-8"))
    bad_meta["teams"][0]["slots"][3]["character"] = "Unknown Member"
    bad_file = tmp_path / "bad_semantic.json"
    bad_file.write_text(json.dumps(bad_meta), encoding="utf-8")
    assert (
        cli.main(["sync-meta", "--dry-run", "--strict", "--file", str(bad_file)]) == cli.EXIT_FAILED
    )
    _, err = capsys.readouterr()
    assert "Unknown Member" in err
    assert FakeAmbrApi.calls == []

    # 4. Non-dry-run --strict fetches AmbrData when no cache exists and checks against it.
    assert cli.main(["sync-meta", "--strict", "--file", str(META_FIXTURE)]) == cli.EXIT_FAILED
    _, err = capsys.readouterr()
    assert FakeAmbrApi.calls == [
        "version",
        "avatar",
        "weapon",
        "reliquary",
        "daily_dungeon",
        "namecard",
    ]
    assert "not in AmbrData" in err

    # 5. Subsequent --strict uses cached AmbrData without calling AmbrApi again.
    FakeAmbrApi.calls = []
    valid_against_fixture_ambr = json.loads(META_FIXTURE.read_text(encoding="utf-8"))
    valid_against_fixture_ambr["characters"] = [
        {
            "name": "Nahida",
            "hoyo_id": 10000073,
            "tier": "S+",
            "role": "Sub-DPS",
            "key_constellations": [2],
            "stop_points": {
                "target_level": 90,
                "talent_priority": ["skill", "burst", "normal"],
                "talent_targets": {"normal": 1, "skill": 9, "burst": 9},
                "er_target": 140,
                "substat_targets": ["EM", "CRIT Rate"],
            },
            "recommended_sets": [{"pieces": [{"set_name": "Deepwood Memories", "count": 4}]}],
            "main_stats": {"sands": ["EM"], "goblet": ["Dendro DMG"], "circlet": ["CRIT Rate"]},
            "ranked_weapons": [{"name": "A Thousand Floating Dreams", "rarity": 5, "rank": 1}],
        },
        {
            "name": "Xingqiu",
            "hoyo_id": 10000025,
            "tier": "S",
            "role": "Sub-DPS",
            "key_constellations": [6],
            "stop_points": {
                "target_level": 80,
                "talent_priority": ["burst", "skill", "normal"],
                "talent_targets": {"normal": 1, "skill": 8, "burst": 9},
                "er_target": 180,
                "substat_targets": ["ER", "CRIT Rate"],
            },
            "recommended_sets": [{"pieces": [{"set_name": "Emblem of Severed Fate", "count": 4}]}],
            "main_stats": {"sands": ["ER"], "goblet": ["Hydro DMG"], "circlet": ["CRIT Rate"]},
            "ranked_weapons": [{"name": "Dull Blade", "rarity": 3, "rank": 1}],
        },
        {
            "name": "Traveler",
            "hoyo_id": 10000005,
            "tier": "A",
            "role": "Support",
            "key_constellations": [],
            "stop_points": {
                "target_level": 80,
                "talent_priority": ["burst", "skill", "normal"],
                "talent_targets": {"normal": 1, "skill": 8, "burst": 8},
                "er_target": 180,
                "substat_targets": ["ER"],
            },
            "recommended_sets": [{"pieces": [{"set_name": "Deepwood Memories", "count": 4}]}],
            "main_stats": {"sands": ["ER"], "goblet": ["Dendro DMG"], "circlet": ["CRIT Rate"]},
            "ranked_weapons": [{"name": "Dull Blade", "rarity": 3, "rank": 1}],
        },
    ]
    # Use rarity 1? schema requires 3,4,5; Dull Blade in fixture is rarity 1, so check mismatch!
    valid_file = tmp_path / "ambr_mismatch.json"
    valid_file.write_text(json.dumps(valid_against_fixture_ambr), encoding="utf-8")
    assert cli.main(["sync-meta", "--strict", "--file", str(valid_file)]) == cli.EXIT_FAILED
    _, err = capsys.readouterr()
    assert FakeAmbrApi.calls == []
    assert "Dull Blade" in err
    assert "expected 1* in AmbrData" in err


def test_d06_default_local_meta_fallback_without_env_config(
    run_workspace: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert "META_FILE" not in run_workspace["env"]
    assert "META_URL" not in run_workspace["env"]
    _write_local_meta(tmp_path, json.loads(META_FIXTURE.read_text(encoding="utf-8")))

    # sync-meta --dry-run picks up meta-n8n/output/meta.json automatically with no warnings.
    capsys.readouterr()
    assert cli.main(["sync-meta", "--dry-run"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Meta: version 5.3-2026w49 (game 5.3, file)." in out
    assert err == ""

    # run --no-log loads local default meta instead of printing "Skipped: no meta data configured."
    run_workspace["run"]["roster"] = _recommend_roster()
    assert cli.main(["run", "--no-log"]) == cli.EXIT_OK
    out, _ = capsys.readouterr()
    assert "Skipped: no meta data configured." not in out
    assert "Active teams: Nahida Double Hydro Hyperbloom." in out

    # Corrupt local meta-n8n/output/meta.json without cache is reported as Failed (not Skipped).
    import shutil

    shutil.rmtree(cli.meta_client.default_cache_dir(), ignore_errors=True)
    _write_local_meta(tmp_path, "{broken-json")
    assert cli.main(["run", "--no-log"]) == cli.EXIT_FAILED
    out, _ = capsys.readouterr()
    assert "Skipped: no meta data configured." not in out
    assert "-- recommend\nFailed:" in out


def test_d08_run_writes_full_build_cards_after_recommend_and_handles_errors(
    run_workspace: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake: FakeNotion = run_workspace["fake"]
    fake.set_property(run_workspace["character_page"], "Building", {"checkbox": False})
    run_workspace["run"]["roster"] = _recommend_roster()
    run_workspace["env"]["META_FILE"] = str(META_FIXTURE)
    capsys.readouterr()

    # 1. Single run creates characters, marks active team Building in recommend,
    #    then writes full 5-section Build Cards in the same run.
    assert cli.main(["run", "--no-log"]) == cli.EXIT_OK
    out, _ = capsys.readouterr()
    assert "Build cards: 4 updated, 0 unchanged." in out

    nahida_page = next(
        p
        for p in fake.pages_by_id.values()
        if p["data_source_id"] == run_workspace["env"]["NOTION_DS_CHARACTERS"]
        and _page_prop(p, "HoYo ID") == 10000073
    )
    blocks = fake.visible_blocks(nahida_page["id"])
    texts = _block_texts(blocks)
    assert any(t.startswith("Recommended Weapon — ") for t in texts)
    assert any(t.startswith("Priority: ") for t in texts)
    assert any(t.startswith("Target Build — ") for t in texts)
    assert any(t.startswith("Build Check — ") for t in texts)
    assert any(t.startswith("Farm Domain — ") for t in texts)
    assert blocks[-1]["type"] == "divider"

    # 2. Non-schema NotionError in _sync_build_cards fails cards only and continues.
    async def fail_cards_non_schema(*args: Any, **kwargs: Any) -> Any:
        raise NotionError("Write Nahida build card: HTTP 500")

    monkeypatch.setattr(cli, "_sync_build_cards", fail_cards_non_schema)
    assert cli.main(["run", "--no-log"]) == cli.EXIT_FAILED
    out, _ = capsys.readouterr()
    assert "Build cards failed: Write Nahida build card: HTTP 500" in out
    assert "-- sync-needs" in out
    assert "Daily page Thu 26 Nov updated:" in out
    snap = json.loads(run_workspace["snapshot_file"].read_text(encoding="utf-8"))
    assert "Build cards not synced: Write Nahida build card: HTTP 500" in snap["warnings"]

    # 3. NotionSchemaError in _sync_build_cards propagates and stops before daily.
    async def fail_cards_schema(*args: Any, **kwargs: Any) -> Any:
        raise NotionSchemaError("Characters: property 'Target level' missing")

    monkeypatch.setattr(cli, "_sync_build_cards", fail_cards_schema)
    writes_before = len(fake.writes())
    assert cli.main(["run", "--no-log"]) == cli.EXIT_FAILED
    out, err = capsys.readouterr()
    assert "== run failed: the daily page was not written." in out
    assert "Target level" in err
    assert len(fake.writes()) == writes_before


def test_d08_standalone_sync_roster_writes_full_cards_when_meta_present(
    workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    workspace["roster"] = _recommend_roster()
    workspace["env"]["META_FILE"] = str(META_FIXTURE)
    assert cli.main(["init-notion"]) == cli.EXIT_OK
    assert cli.main(["sync-roster"]) == cli.EXIT_OK
    fake: FakeNotion = workspace["fake"]
    nahida_page = next(
        p
        for p in fake.pages_by_id.values()
        if p["data_source_id"] == workspace["env"]["NOTION_DS_CHARACTERS"]
        and _page_prop(p, "HoYo ID") == 10000073
    )
    fake.set_property(nahida_page["id"], "Building", {"checkbox": True})
    fake.set_property(nahida_page["id"], "Target level", {"number": 90})
    capsys.readouterr()

    assert cli.main(["sync-roster"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Build cards: 1 updated, 0 unchanged." in out
    texts = _block_texts(fake.visible_blocks(nahida_page["id"]))
    assert any(t.startswith("Recommended Weapon — ") for t in texts)
    assert any(t.startswith("Farm Domain — ") for t in texts)


def test_d10_sync_needs_and_run_weapon_resolution_and_placeholder_notes(
    run_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    fake: FakeNotion = run_workspace["fake"]
    calc: FakeCalculator = run_workspace["calculator"]

    # 1. Standalone sync-needs resolves weapon ID from AmbrData + Notion "Weapon" text
    #    (Dull Blade Lv1 R1 -> 1* placeholder note surfaced via _costs / _resolve_costs).
    fake.set_property(
        run_workspace["character_page"],
        "Weapon",
        {"rich_text": [{"text": {"content": "Dull Blade Lv1 R1"}}]},
    )
    capsys.readouterr()
    assert cli.main(["sync-needs", "--dry-run"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "is a placeholder; equip a 3★–5★ weapon" in out
    assert calc.requests[-1].weapon_id is None

    # 2. Standalone sync-needs with a 5* Ambr weapon Lv 1 includes weapon upgrade in CostRequest.
    fake.set_property(
        run_workspace["character_page"],
        "Weapon",
        {"rich_text": [{"text": {"content": "A Thousand Floating Dreams Lv1 R1"}}]},
    )
    assert cli.main(["sync-needs", "--dry-run"]) == cli.EXIT_OK
    req = calc.requests[-1]
    assert req.weapon_id == 14511
    assert req.weapon_level_current == 1
    assert req.weapon_level_target == 90

    # 3. _run() forwards roster_characters into _sync_needs even with non-Ambr weapon snapshot.
    run_workspace["run"]["roster"] = RosterResult(
        (
            snapshot(
                level=70,
                ascension=4,
                weapon=WeaponSnapshot(11101, "Dull Blade", 1, 1, 0, 1),
            ),
        )
    )
    capsys.readouterr()
    assert cli.main(["run", "--no-log"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "note: Fixture A: equipped weapon Dull Blade (1★) is a placeholder" in out


def test_d22_run_forwards_ambr_old_cache_warnings_without_duplication(
    run_workspace: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    # Seed Ambr cache first, then force AmbrApi to fail during run.
    assert cli.main(["refresh-ambr"]) == cli.EXIT_OK
    FakeAmbrApi.fail = True
    capsys.readouterr()

    assert cli.main(["run", "--no-log"]) == cli.EXIT_OK
    out, err = capsys.readouterr()
    assert "Daily page Thu 26 Nov: created." in out
    assert "warning: Ambr: version: HTTP 503" in err
    assert "Using Project Amber data from an older cache (version 72f1)." in err

    (create,) = daily_creates(run_workspace["fake"])
    text = page_text(create)
    assert text.count("Ambr: version: HTTP 503") == 1
    assert text.count("Using Project Amber data from an older cache (version 72f1).") == 1

    snap = json.loads(run_workspace["snapshot_file"].read_text(encoding="utf-8"))
    assert snap["warnings"].count("Ambr: version: HTTP 503") == 1
    assert (
        snap["warnings"].count("Using Project Amber data from an older cache (version 72f1).") == 1
    )
