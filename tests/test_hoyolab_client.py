"""HoyolabClient against a fake genshin.py client. No network.

The fixture is synthetic: made-up IDs and names in the shape of HoYoLAB's
``character/detail`` response, parsed by genshin.py's real models.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from pathlib import Path
from typing import Any

import aiohttp
import genshin
import pytest
from genshin.client.components.calculator.calculator import Calculator

from gplanner.config import ConfigError, Settings
from gplanner.hoyolab.client import (
    HoyolabAuthError,
    HoyolabCaptchaError,
    HoyolabClient,
    HoyolabError,
    HoyolabUnavailableError,
    base_talents_from_detail,
    parse_batch_result,
    parse_drop_days,
    total_costs,
)
from gplanner.models import (
    ArtifactSnapshot,
    ArtifactStat,
    CharacterSnapshot,
    CostPurpose,
    CostRequest,
    DailyNotes,
    MaterialCost,
    Talents,
    TalentStep,
    WeaponSnapshot,
)

FIXTURES = Path(__file__).parent / "fixtures"


def detail_characters() -> genshin.models.GenshinDetailCharacters:
    raw = json.loads((FIXTURES / "character_detail.json").read_text(encoding="utf-8"))
    return genshin.models.GenshinDetailCharacters(**raw)


# Calculator talents as (id, group_id, level). genshin.py reads the type from
# group_id: a middle digit of 2 is a passive, otherwise the last digit is
# 1 attack, 2 skill, 3 sprint, 9 burst.
ATTACK, SKILL, SPRINT, BURST = (
    (10001, 4131, 6),
    (10002, 4132, 8),
    (10003, 4133, 1),
    (10004, 4139, 10),
)
PASSIVES = [(10005, 4121, 1), (10006, 4122, 1)]


def calculator_details(
    talents: list[tuple[int, int, int]],
) -> genshin.models.CalculatorCharacterDetails:
    return genshin.models.CalculatorCharacterDetails(
        weapon={
            "id": 1,
            "name": "W",
            "icon": "https://example.invalid/w.png",
            "weapon_level": 4,
            "weapon_cat_id": 1,
            "level_current": 90,
            "max_level": 90,
        },
        skill_list=[
            {
                "id": tid,
                "group_id": group_id,
                "name": f"Talent {group_id}",
                "icon": "https://example.invalid/t.png",
                "level_current": level,
                "max_level": 10,
            }
            for tid, group_id, level in talents
        ],
        reliquary_list=[],
    )


class FakeApi:
    """Returns or raises the queued results, one per call."""

    def __init__(self, *results: Any) -> None:
        self.results = list(results)
        self.calls: list[tuple[str, Any]] = []

    def _next(self) -> Any:
        result = self.results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result

    async def get_genshin_detailed_characters(self, uid: int | None = None) -> Any:
        self.calls.append(("detail", uid))
        return self._next()

    async def get_character_details(self, character: int, *, uid: int | None = None) -> Any:
        self.calls.append(("calculator", character))
        return self._next()

    async def get_genshin_notes(self, uid: int | None = None, *, autoauth: bool = True) -> Any:
        self.calls.append(("notes", autoauth))
        return self._next()

    async def get_partial_genshin_user(self, uid: int | None = None) -> Any:
        self.calls.append(("index", uid))
        return self._next()


class RecordingSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def make_client(api: FakeApi, sleep: RecordingSleep | None = None) -> HoyolabClient:
    return HoyolabClient(api, uid=800000000, sleep=sleep or RecordingSleep())


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# Roster normalization
#
# Fixture characters:
#   90000001  C0, three talents, nothing to take off
#   90000002  C6, alternate sprint, C3 raises the skill and C5 the burst
#   90000003  C2, only two levelable talents, so it needs the calculator
#   90000004  C3 whose effect names none of its talents, so it needs the calculator

CALC_C = calculator_details([ATTACK, SKILL, BURST, *PASSIVES])  # 6/8/10
CALC_D = calculator_details([(20001, 5131, 2), (20002, 5132, 4), (20003, 5139, 4)])  # 2/4/4


def roster_api(*calculator: Any) -> FakeApi:
    """The fixture detail call, then one calculator result per fallback character."""
    return FakeApi(detail_characters(), *(calculator or (CALC_C, CALC_D)))


def test_fetch_roster_normalizes_characters() -> None:
    api = roster_api()
    result = run(make_client(api).fetch_roster())

    assert api.calls == [("detail", 800000000), ("calculator", 90000003), ("calculator", 90000004)]
    by_id = {c.hoyo_id: c for c in result.characters}
    assert len(by_id) == 4

    first = by_id[90000001]
    assert first.name == "Fixture Three Talents"
    assert first.element == "Pyro"
    assert first.weapon_type == "Sword"
    assert first.rarity == 5
    assert (first.level, first.ascension, first.ascension_ambiguous) == (90, 6, False)
    assert first.constellation == 0
    assert first.talents == Talents(normal=9, skill=9, burst=9)
    assert first.weapon.name == "Fixture Sword"
    assert (first.weapon.level, first.weapon.ascension, first.weapon.refinement) == (90, 6, 1)
    assert result.warnings == ()


def test_constellation_bonuses_are_taken_off_the_named_talents() -> None:
    result = run(make_client(roster_api()).fetch_roster())
    sprint = next(c for c in result.characters if c.hoyo_id == 90000002)

    # Detail shows 6/8/10 at C6. C3 named the skill and C5 the burst.
    assert sprint.weapon_type == "Catalyst"
    assert sprint.talents == Talents(normal=6, skill=5, burst=7)
    assert (sprint.level, sprint.ascension, sprint.ascension_ambiguous) == (80, 5, True)


def test_calculator_fills_in_when_detail_cant_settle_base_talents() -> None:
    result = run(make_client(roster_api()).fetch_roster())
    by_id = {c.hoyo_id: c for c in result.characters}

    assert by_id[90000003].talents == Talents(normal=6, skill=8, burst=10)
    assert by_id[90000004].talents == Talents(normal=2, skill=4, burst=4)
    assert result.notes == (
        "Fixture Odd Talents: talents from the calculator "
        "(expected 3 or 4 levelable talents, got 2)",
        "Fixture Unnamed Bonus: talents from the calculator "
        "(C3 effect names 0 talents, expected 1)",
    )
    assert result.warnings == ()


def test_failed_calculator_fallback_warns_and_leaves_talents_out() -> None:
    sync_off = genshin.errors.GenshinException({"retcode": -502002, "message": "sync off"})
    result = run(make_client(roster_api(sync_off, CALC_D)).fetch_roster())
    by_id = {c.hoyo_id: c for c in result.characters}

    assert by_id[90000003].talents is None
    assert by_id[90000004].talents == Talents(normal=2, skill=4, burst=4)
    assert len(result.warnings) == 1
    warning = result.warnings[0]
    assert warning.startswith("Fixture Odd Talents: expected 3 or 4 levelable talents, got 2")
    assert "calculator fallback failed" in warning
    assert "Calculator sync is off" in warning


def test_auth_error_in_calculator_fallback_stops_the_roster() -> None:
    expired = genshin.errors.InvalidCookies({"retcode": -100, "message": "Please login"})
    with pytest.raises(HoyolabAuthError):
        run(make_client(roster_api(expired)).fetch_roster())


# Base talents from character detail


def raw_character(index: int, **changes: Any) -> genshin.models.GenshinDetailCharacter:
    data = json.loads((FIXTURES / "character_detail.json").read_text(encoding="utf-8"))
    for key, value in changes.items():
        data["list"][index][key] = value
    return genshin.models.GenshinDetailCharacters(**data).characters[index]


def test_effect_naming_a_longer_talent_name_picks_the_longer_one() -> None:
    # Character A's skill "Fixture Ember" is part of the burst "Fixture Ember Storm".
    data = json.loads((FIXTURES / "character_detail.json").read_text(encoding="utf-8"))
    constellations = data["list"][0]["constellations"]
    for c in constellations:
        c["is_actived"] = c["pos"] <= 5
    raw = raw_character(0, constellations=constellations)
    raw = raw.model_copy(update={"constellation": 5})

    talents, reason = base_talents_from_detail(raw)
    # C3 names "Fixture Ember" (skill), C5 names "Fixture Ember Storm" (burst).
    assert reason is None
    assert talents == Talents(normal=9, skill=6, burst=6)


def test_constellation_data_that_disagrees_with_the_count_needs_the_calculator() -> None:
    raw = raw_character(1).model_copy(update={"constellation": 2})
    talents, reason = base_talents_from_detail(raw)
    assert talents is None
    assert reason == "C2 but 2 of C3/C5 shown as unlocked in the constellation data"


def test_bonus_that_would_leave_a_level_below_one_needs_the_calculator() -> None:
    data = json.loads((FIXTURES / "character_detail.json").read_text(encoding="utf-8"))
    skills = data["list"][1]["skills"]
    skills[1]["level"] = 2  # C3 would take the skill to -1
    talents, reason = base_talents_from_detail(raw_character(1, skills=skills))
    assert talents is None
    assert reason == "taking off constellation bonuses leaves a level below 1"


# Error mapping and retries (DESIGN.md section 11)


def test_invalid_cookies_become_auth_error_without_retry() -> None:
    api = FakeApi(genshin.errors.InvalidCookies({"retcode": -100, "message": "Please login"}))
    sleep = RecordingSleep()
    with pytest.raises(HoyolabAuthError, match="Refresh HOYOLAB_LTUID_V2"):
        run(make_client(api, sleep).fetch_roster())
    assert sleep.delays == []


@pytest.mark.parametrize("retcode", sorted(genshin.constants.GEETEST_RETCODES))
def test_captcha_retcodes_become_captcha_error(retcode: int) -> None:
    api = FakeApi(genshin.errors.GenshinException({"retcode": retcode, "message": "check"}))
    with pytest.raises(HoyolabCaptchaError, match="cloud IP"):
        run(make_client(api).fetch_roster())


def test_geetest_error_becomes_captcha_error() -> None:
    api = FakeApi(genshin.errors.GeetestError({"retcode": 0, "message": "geetest"}))
    with pytest.raises(HoyolabCaptchaError):
        run(make_client(api).fetch_roster())


def test_transient_errors_retry_with_backoff_then_succeed() -> None:
    api = FakeApi(
        genshin.errors.VisitsTooFrequently({"retcode": -110, "message": "slow down"}),
        aiohttp.ClientConnectionError("reset"),
        TimeoutError(),
        detail_characters(),
        CALC_C,
        CALC_D,
    )
    sleep = RecordingSleep()
    result = run(make_client(api, sleep).fetch_roster())

    assert len(result.characters) == 4
    assert sleep.delays == [1.0, 2.0, 4.0]


def test_transient_errors_give_up_after_three_retries() -> None:
    api = FakeApi(*[aiohttp.ClientConnectionError("down") for _ in range(4)])
    sleep = RecordingSleep()
    with pytest.raises(HoyolabUnavailableError, match="after 3 retries"):
        run(make_client(api, sleep).fetch_roster())
    assert sleep.delays == [1.0, 2.0, 4.0]
    assert len(api.calls) == 4


def test_other_api_errors_become_hoyolab_error() -> None:
    api = FakeApi(genshin.errors.DataNotPublic({"retcode": 10102, "message": "private"}))
    with pytest.raises(HoyolabError, match="Character list: .*10102"):
        run(make_client(api).fetch_roster())


def test_changed_response_shape_becomes_hoyolab_error() -> None:
    class ShapeChangedApi(FakeApi):
        async def get_genshin_detailed_characters(self, uid: int | None = None) -> Any:
            return genshin.models.GenshinDetailCharacters(**{"list": []})

    with pytest.raises(HoyolabError, match="API probably changed"):
        run(make_client(ShapeChangedApi()).fetch_roster())


# Calculator base talents


@pytest.mark.parametrize(
    "talents",
    [
        pytest.param([ATTACK, SKILL, BURST, *PASSIVES], id="three"),
        pytest.param([ATTACK, SKILL, SPRINT, BURST, *PASSIVES], id="four-with-sprint"),
    ],
)
def test_fetch_base_talents(talents: list[tuple[int, int, int]]) -> None:
    api = FakeApi(calculator_details(talents))
    result = run(make_client(api).fetch_base_talents(90000001))
    assert result == Talents(normal=6, skill=8, burst=10)
    assert api.calls == [("calculator", 90000001)]


def test_fetch_base_talents_rejects_unexpected_count() -> None:
    # genshin.py's upgradeable_talents would quietly return a passive as the burst here.
    api = FakeApi(calculator_details([ATTACK, SKILL, *PASSIVES]))
    with pytest.raises(HoyolabError, match="expected 3 or 4 non-passive talents, got 2"):
        run(make_client(api).fetch_base_talents(90000001))


def test_fetch_base_talents_explains_sync_off() -> None:
    api = FakeApi(genshin.errors.GenshinException({"retcode": -502002, "message": "sync off"}))
    with pytest.raises(HoyolabError, match="Calculator sync is off") as info:
        run(make_client(api).fetch_base_talents(90000001))
    assert info.value.retcode == -502002


def test_sync_off_is_detected_by_retcode_not_message() -> None:
    lookalike = genshin.errors.GenshinException({"retcode": -1, "message": "see [-502002]"})
    api = FakeApi(lookalike)
    with pytest.raises(HoyolabError) as info:
        run(make_client(api).fetch_base_talents(90000001))
    assert "Calculator sync is off" not in str(info.value)
    assert info.value.retcode == -1


def test_auth_error_keeps_retcode() -> None:
    api = FakeApi(genshin.errors.InvalidCookies({"retcode": 10001, "message": "Please login"}))
    with pytest.raises(HoyolabAuthError) as info:
        run(make_client(api).fetch_roster())
    assert info.value.retcode == 10001


# Construction from settings

FULL_ENV = {
    "HOYOLAB_LTUID_V2": "1",
    "HOYOLAB_LTOKEN_V2": "v2_fake",
    "HOYOLAB_LTMID_V2": "fake",
    "GENSHIN_UID": "800000000",
}


def test_from_settings_builds_a_genshin_client() -> None:
    client = HoyolabClient.from_settings(Settings.load(FULL_ENV))
    assert client.uid == 800000000
    assert isinstance(client._api, genshin.Client)
    assert repr(client) == "HoyolabClient()"


def test_from_settings_names_missing_keys_only() -> None:
    env = {**FULL_ENV, "HOYOLAB_LTOKEN_V2": "", "GENSHIN_UID": ""}
    with pytest.raises(ConfigError) as info:
        HoyolabClient.from_settings(Settings.load(env))
    message = str(info.value)
    assert "HOYOLAB_LTOKEN_V2" in message
    assert "GENSHIN_UID" in message
    assert "v2_fake" not in message


def test_from_settings_rejects_non_numeric_uid() -> None:
    with pytest.raises(ConfigError, match="GENSHIN_UID must be a number"):
        HoyolabClient.from_settings(Settings.load({**FULL_ENV, "GENSHIN_UID": "abc"}))


# Calculator cost
#
# genshin.py's real Calculator builder runs against a fake transport, so the
# test sees the exact payload that would go to v2/compute.


class CalculatorApi(FakeApi):
    def __init__(self, *results: Any) -> None:
        super().__init__(*results)
        self.payloads: list[Any] = []

    def calculator(self) -> Calculator:
        return Calculator(self)  # type: ignore[arg-type]

    async def _execute_calculator(self, data: Any, *, lang: str | None = None) -> Any:
        self.payloads.append(data)
        result = self._next()
        if isinstance(result, dict):
            return genshin.models.CalculatorResult(**result)
        return result


def compute_result() -> dict[str, Any]:
    return json.loads((FIXTURES / "calculator_compute.json").read_text(encoding="utf-8"))


def request(**changes: Any) -> CostRequest:
    base = CostRequest(
        hoyo_id=90000001,
        element="Pyro",
        level_current=70,
        level_target=90,
        talents=(TalentStep("skill", 6, 9), TalentStep("burst", 6, 8)),
    )
    return dataclasses.replace(base, **changes)


def test_fetch_cost_sends_levels_and_talent_group_ids() -> None:
    api = CalculatorApi(
        calculator_details([ATTACK, SKILL, SPRINT, BURST, *PASSIVES]), compute_result()
    )
    costs = run(make_client(api).fetch_cost(request()))

    assert api.calls == [("calculator", 90000001)]
    (payload,) = api.payloads
    assert payload == {
        "avatar_id": 90000001,
        "avatar_level_current": 70,
        "avatar_level_target": 90,
        "skill_list": [
            # Current levels come from the request, not the details response.
            {"id": 4132, "level_current": 6, "level_target": 9},
            {"id": 4139, "level_current": 6, "level_target": 8},
        ],
    }
    # Summed across level and talents; zero quantities dropped. Each material
    # keeps how much of it went to the level and to each talent.
    level = ("level", 70, 90)
    skill = ("skill", 6, 9)
    icon = "https://example.invalid/i.png"
    assert costs == (
        MaterialCost(
            90100001,
            "Fixture Coin",
            350000,
            icon=icon,
            purposes=(CostPurpose(*level, 100000), CostPurpose(*skill, 250000)),
        ),
        MaterialCost(
            90100002, "Fixture Specialty", 46, icon=icon, purposes=(CostPurpose(*level, 46),)
        ),
        MaterialCost(
            90100003,
            "Fixture Drop I",
            24,
            icon=icon,
            purposes=(CostPurpose(*level, 18), CostPurpose(*skill, 6)),
        ),
    )


def test_total_costs_matches_talents_by_order_without_group_ids() -> None:
    result = genshin.models.CalculatorResult(**compute_result())
    costs = total_costs(result, request())
    coin = next(c for c in costs if c.item_id == 90100001)
    assert CostPurpose("skill", 6, 9, 250000) in coin.purposes


def test_total_costs_without_a_request_keeps_no_purposes() -> None:
    result = genshin.models.CalculatorResult(**compute_result())
    costs = total_costs(result)
    assert [c.quantity for c in costs] == [350000, 46, 24]
    assert all(c.purposes == () for c in costs)


def test_fetch_cost_without_talents_skips_the_details_request() -> None:
    api = CalculatorApi(compute_result())
    run(make_client(api).fetch_cost(request(talents=())))
    assert api.calls == []
    assert "skill_list" not in api.payloads[0]


def test_fetch_cost_tells_the_calculator_the_travelers_element() -> None:
    api = CalculatorApi(compute_result(), compute_result())
    client = make_client(api)
    run(client.fetch_cost(request(hoyo_id=10000007, element="Dendro", talents=())))
    run(client.fetch_cost(request(talents=())))
    assert api.payloads[0]["element_attr_id"] == 4
    assert "element_attr_id" not in api.payloads[1]


def test_fetch_cost_of_nothing_makes_no_request() -> None:
    api = CalculatorApi()
    assert run(make_client(api).fetch_cost(request(level_target=70, talents=()))) == ()
    assert api.calls == [] and api.payloads == []


def test_fetch_cost_maps_calculator_errors() -> None:
    api = CalculatorApi(genshin.errors.GenshinException({"retcode": -1, "message": "bad level"}))
    with pytest.raises(HoyolabError, match="Calculator: .*bad level"):
        run(make_client(api).fetch_cost(request(talents=())))


# Real-Time Notes


def notes_model() -> genshin.models.Notes:
    raw = json.loads((FIXTURES / "notes.json").read_text(encoding="utf-8"))
    return genshin.models.Notes(**raw)


def test_fetch_notes_never_turns_notes_on() -> None:
    api = FakeApi(notes_model())
    notes = run(make_client(api).fetch_notes())

    assert api.calls == [("notes", False)]
    assert notes == DailyNotes(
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
        transformer_ready_in_seconds=18000,
    )


def test_notes_turned_off_becomes_hoyolab_error() -> None:
    api = FakeApi(
        genshin.errors.GenshinException({"retcode": 10102}, "Real-Time notes are not enabled.")
    )
    with pytest.raises(HoyolabError, match="Real-Time Notes"):
        run(make_client(api).fetch_notes())


def test_fetch_exploration_reads_the_battle_chronicle_summary() -> None:
    raw = json.loads((FIXTURES / "index.json").read_text(encoding="utf-8"))
    api = FakeApi(genshin.models.PartialGenshinUserStats(**raw))
    stats = run(make_client(api).fetch_exploration())

    assert api.calls == [("index", 800000000)]
    assert [r.name for r in stats.regions] == ["Fixture Northland", "Fixture Old Coast"]
    assert stats.regions[0].areas[1].explored == 74.5
    assert stats.oculus("cryoculus") == 180


def test_exploration_failure_becomes_hoyolab_error() -> None:
    api = FakeApi(genshin.errors.GenshinException({"retcode": 10102}, "Data is not public."))
    with pytest.raises(HoyolabError, match="Exploration: .*not public"):
        run(make_client(api).fetch_exploration())


def test_notes_without_a_transformer() -> None:
    raw = json.loads((FIXTURES / "notes.json").read_text(encoding="utf-8"))
    raw["transformer"] = {"obtained": False, "recovery_time": {}}
    notes = run(make_client(FakeApi(genshin.models.Notes(**raw))).fetch_notes())
    assert notes.transformer_ready_in_seconds is None


# Roster artifacts, stats, icons, and v3/batch_compute (M6)


def test_normalize_character_extracts_artifacts_stats_and_icons() -> None:
    raw_data = json.loads((FIXTURES / "character_detail.json").read_text(encoding="utf-8"))
    raw_data["property_map"].update(
        {
            "2": {"property_type": 2, "name": "HP", "icon": "", "filter_name": "HP"},
            "4": {"property_type": 4, "name": "ATK", "icon": "", "filter_name": "ATK"},
            "23": {
                "property_type": 23,
                "name": "Energy Recharge",
                "icon": "",
                "filter_name": "Energy Recharge",
            },
            "28": {
                "property_type": 28,
                "name": "Elemental Mastery",
                "icon": "",
                "filter_name": "Elemental Mastery",
            },
            "2000": {"property_type": 2000, "name": "Max HP", "icon": "", "filter_name": "Max HP"},
        }
    )
    raw_data["list"][0]["relics"] = [
        {
            "id": 5001,
            "name": "Deepwood Flower",
            "icon": "https://example.invalid/flower.png",
            "pos": 1,
            "pos_name": "Flower of Life",
            "rarity": 5,
            "level": 20,
            "set": {"id": 15025, "name": "Deepwood Memories", "affixes": []},
            "main_property": {"property_type": 2, "value": "4,780", "times": 0},
            "sub_property_list": [
                {"property_type": 28, "value": "23", "times": 1},
                {"property_type": 23, "value": "11.0%", "times": 2},
            ],
        },
        {
            "id": 5002,
            "name": "Deepwood Plume",
            "icon": "https://example.invalid/plume.png",
            "pos": 2,
            "pos_name": "Plume of Death",
            "rarity": 5,
            "level": 20,
            "set": {"id": 15025, "name": "Deepwood Memories", "affixes": []},
            "main_property": {"property_type": 4, "value": "311", "times": 0},
            "sub_property_list": [],
        },
    ]
    raw_data["list"][0]["selected_properties"] = [
        {"property_type": 2000, "base": "10,000", "add": "5,000", "final": "15,000"}
    ]
    raw_data["list"][0]["extra_properties"] = [
        {"property_type": 28, "base": "0", "add": "800", "final": "800"}
    ]
    parsed = genshin.models.GenshinDetailCharacters(**raw_data)
    result = run(make_client(FakeApi(parsed, CALC_C, CALC_D)).fetch_roster())
    first = result.characters[0]

    assert first.icon == "https://example.invalid/avatar.png"
    assert first.display_image == "https://example.invalid/image.png"
    assert first.weapon.icon == "https://example.invalid/weapon.png"
    assert len(first.talent_icons) == 3
    assert len(first.artifacts) == 2
    assert first.artifacts[0].set_name == "Deepwood Memories"
    assert first.artifacts[0].main_stat.value == "4,780"
    assert first.artifacts[0].sub_stats[1].rolls == 2
    assert first.equipped_set_summary == "2pc Deepwood Memories"
    assert len(first.stats) == 2


def test_equipped_set_summary_formats_four_piece_and_two_two_piece() -> None:
    def art(set_name: str, slot: int) -> ArtifactSnapshot:
        return ArtifactSnapshot(
            slot, f"Art {slot}", "Flower", set_name, 5, 20, ArtifactStat("HP", "4780"), ()
        )

    base = CharacterSnapshot(
        hoyo_id=1,
        name="A",
        element="Dendro",
        weapon_type="Catalyst",
        rarity=5,
        level=90,
        ascension=6,
        ascension_ambiguous=False,
        constellation=0,
        talents=Talents(1, 9, 9),
        weapon=WeaponSnapshot(1, "W", 5, 90, 6, 1),
    )
    four_pc = dataclasses.replace(
        base, artifacts=tuple(art("Deepwood Memories", i) for i in range(4))
    )
    assert four_pc.equipped_set_summary == "4pc Deepwood Memories"

    two_two = dataclasses.replace(
        base,
        artifacts=(
            art("Gilded Dreams", 1),
            art("Gilded Dreams", 2),
            art("Deepwood Memories", 3),
            art("Deepwood Memories", 4),
            art("Offpiece", 5),
        ),
    )
    assert two_two.equipped_set_summary == "2pc Deepwood Memories / 2pc Gilded Dreams"


def test_parse_drop_days_converts_zero_based_weekdays() -> None:
    assert parse_drop_days(["6", "1", "4"]) == ("Tue", "Fri", "Sun")
    assert parse_drop_days([0, 3, 6, "bad"]) == ("Mon", "Thu", "Sun")


class BatchApi(FakeApi):
    def __init__(self, *results: Any) -> None:
        super().__init__(*results)
        self.batch_calls: list[tuple[str, int, Any]] = []

    async def request_calculator(
        self,
        endpoint: str,
        *,
        method: str = "POST",
        lang: str | None = None,
        params: Any = None,
        data: Any = None,
        api_version: int = 1,
    ) -> Any:
        self.batch_calls.append((endpoint, api_version, data))
        return self._next()


def test_fetch_batch_costs_sends_uid_region_weapon_and_parses_live_shortages() -> None:
    batch_raw = json.loads((FIXTURES / "batch_compute.json").read_text(encoding="utf-8"))
    api = BatchApi(
        calculator_details([ATTACK, SKILL, SPRINT, BURST, *PASSIVES]),
        batch_raw,
    )
    req = CostRequest(
        hoyo_id=90000001,
        element="Dendro",
        level_current=80,
        level_target=90,
        talents=(TalentStep("skill", 6, 8),),
        weapon_id=91000001,
        weapon_level_current=70,
        weapon_level_target=90,
    )
    result = run(make_client(api).fetch_batch_costs([req]))

    assert api.calls == [("calculator", 90000001)]
    endpoint, ver, payload = api.batch_calls[0]
    assert (endpoint, ver) == ("batch_compute", 3)
    assert payload["uid"] == "800000000"
    assert payload["region"] == "os_asia"
    assert payload["items"][0]["weapon"] == {
        "id": 91000001,
        "level_current": 70,
        "level_target": 90,
    }
    assert result.has_user_info is True
    assert result.available == {90100010: 42}
    assert result.per_character[90000001][0] == MaterialCost(
        90100001,
        "Mora",
        150000,
        icon="https://example.invalid/mora.png",
        purposes=(
            CostPurpose("level", 80, 90, 100000),
            CostPurpose("weapon", 70, 90, 50000),
        ),
    )
    books = next(c for c in result.per_character[90000001] if c.item_id == 90100005)
    assert books.purposes == (CostPurpose("skill", 6, 8, books.quantity),)
    book = result.sources[90100005]
    assert book.material_source == "MT_DUNGEON"
    assert book.domain_name == "Steeple of Fixture"
    assert book.drop_days == ("Tue", "Fri", "Sun")
    lotus = result.sources[90100003]
    assert lotus.map_url is not None
    assert "lang=en-us" in lotus.map_url and "utm_source" not in lotus.map_url


def test_parse_batch_result_skips_empty_requests() -> None:
    empty = CostRequest(90000001, "Pyro", 90, 90)
    assert empty.is_empty
    api = BatchApi()
    result = run(make_client(api).fetch_batch_costs([empty]))
    assert api.batch_calls == []
    assert result.has_user_info is False
    assert parse_batch_result({}, []).overall == ()


def test_fetch_cost_sets_weapon_and_sums_weapon_consume() -> None:
    result_raw = compute_result()
    result_raw["weapon_consume"] = [
        {
            "id": 90100001,
            "name": "Fixture Coin",
            "icon": "https://example.invalid/i.png",
            "level": 3,
            "num": 50000,
            "lack_num": 0,
            "wiki_url": "",
        },
        {
            "id": 90100020,
            "name": "Fixture Weapon Mat",
            "icon": "https://example.invalid/wmat.png",
            "level": 4,
            "num": 6,
            "lack_num": 0,
            "wiki_url": "",
        },
    ]
    api = CalculatorApi(result_raw)
    req = request(
        level_current=90,
        level_target=90,
        talents=(),
        weapon_id=11521,
        weapon_level_current=70,
        weapon_level_target=90,
    )
    assert not req.is_empty
    costs = run(make_client(api).fetch_cost(req))

    (payload,) = api.payloads
    assert payload["weapon"] == {"id": 11521, "level_current": 70, "level_target": 90}
    assert any(
        c
        == MaterialCost(
            90100020,
            "Fixture Weapon Mat",
            6,
            icon="https://example.invalid/wmat.png",
            purposes=(CostPurpose("weapon", 70, 90, 6),),
        )
        for c in costs
    )
    assert any(c.item_id == 90100001 and c.quantity == 400000 for c in costs)


@pytest.mark.parametrize("item_count", [0, 2])
def test_parse_batch_result_rejects_mismatched_item_count(item_count: int) -> None:
    req = request(talents=())
    raw = {"items": [{} for _ in range(item_count)]}
    with pytest.raises(HoyolabError, match=f"expected 1 item\\(s\\), got {item_count}"):
        parse_batch_result(raw, [req])
