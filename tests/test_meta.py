"""Weekly meta schema, loader, and cache tests. No external network."""

from __future__ import annotations

import asyncio
import copy
import json
import os
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiohttp.web
import pytest

from gplanner.config import Settings
from gplanner.meta.client import (
    DEFAULT_LOCAL_META_REL,
    MetaApi,
    MetaError,
    cached_versions,
    load_meta,
    load_meta_from_settings,
)
from gplanner.meta.schema import (
    SCHEMA_VERSION,
    MetaSchemaError,
    load_meta_file,
    parse_meta,
    validate_meta_semantics,
)
from gplanner.models import AmbrArtifactSet, AmbrAvatar, AmbrData, AmbrWeapon

FIXTURES = Path(__file__).parent / "fixtures" / "meta"
VALID_PATH = FIXTURES / "meta_valid.json"


def valid_raw() -> dict[str, Any]:
    return json.loads(VALID_PATH.read_text(encoding="utf-8"))


class FakeFetch:
    def __init__(
        self,
        payload: Mapping[str, Any] | Exception | None = None,
    ) -> None:
        self.payload = valid_raw() if payload is None else payload
        self.calls = 0

    async def __call__(self) -> Mapping[str, Any]:
        self.calls += 1
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def test_parse_valid_fixture_and_lookups() -> None:
    data = load_meta_file(VALID_PATH)

    assert data.schema_version == SCHEMA_VERSION
    assert data.version == "5.3-2026w49"
    assert data.game_version == "5.3"
    assert data.generated_at == datetime(2026, 12, 6, 6, 0, tzinfo=UTC)
    assert len(data.sources) == 4
    assert len(data.characters) == 5
    assert len(data.teams) == 2

    nahida = data.character("  nAhIdA ")
    assert nahida is not None
    assert nahida.hoyo_id == 10000073
    assert nahida.tier == "S+"
    assert nahida.role == "Sub-DPS"
    assert nahida.key_constellations == (2,)
    assert nahida.stop_points.target_level == 90
    assert nahida.stop_points.talent_priority == ("skill", "burst", "normal")
    assert (
        nahida.stop_points.talent_targets.normal,
        nahida.stop_points.talent_targets.skill,
        nahida.stop_points.talent_targets.burst,
    ) == (1, 9, 9)
    assert nahida.stop_points.er_target == 130.0
    assert nahida.stop_points.stat_benchmarks[0].stat == "Elemental Mastery"
    assert nahida.stop_points.stat_benchmarks[0].min_value == 800.0
    assert len(nahida.recommended_sets) == 2
    assert nahida.recommended_sets[0].pieces[0].count == 4
    assert sum(p.count for p in nahida.recommended_sets[1].pieces) == 4
    assert nahida.recommended_sets[1].notes == ""
    assert nahida.ranked_weapons[0].name == "A Thousand Floating Dreams"
    assert data.character("Unknown Character") is None

    kuki = data.character("Kuki Shinobu")
    assert kuki is not None
    assert kuki.hoyo_id is None

    furina = data.character("Furina")
    assert furina is not None
    assert furina.stop_points.stat_benchmarks == ()
    assert furina.ranked_weapons[0].refinement is None

    team = data.team("nahida-hyperbloom")
    assert team is not None
    assert team.rank == 1
    assert team.usage_pct == 42.5
    assert team.mode == "abyss"
    assert len(team.slots) == 4
    assert team.slots[0].character == "Nahida"
    assert team.slots[0].required is True
    assert data.team("missing-team") is None

    theater_team = data.team("neuvillette-furina-hyper")
    assert theater_team is not None
    assert theater_team.usage_pct is None
    assert theater_team.mode == "theater"
    assert theater_team.notes == ""


@pytest.mark.parametrize(
    ("mutator", "expected_path"),
    [
        (lambda d: d.update({"schema_version": 2}), "schema_version"),
        (lambda d: d.update({"schema_version": True}), "schema_version"),
        (lambda d: d.update({"schema_version": "1"}), "schema_version"),
        (lambda d: d.update({"version": "../etc"}), "version"),
        (lambda d: d.update({"version": ""}), "version"),
        (lambda d: d.update({"version": "x"}), "version"),
        (lambda d: d.update({"version": "bad version"}), "version"),
        (lambda d: d.update({"generated_at": "2026-12-06T06:00:00"}), "generated_at"),
        (lambda d: d.update({"generated_at": "not-a-date"}), "generated_at"),
        (lambda d: d.update({"game_version": "   "}), "game_version"),
        (lambda d: d.update({"extra_top": 123}), "extra_top"),
        (lambda d: d.update({"sources": []}), "sources"),
        (lambda d: d.update({"characters": []}), "characters"),
        (lambda d: d.update({"teams": []}), "teams"),
        (lambda d: d["sources"][0].update({"kind": "wiki"}), "sources[0].kind"),
        (lambda d: d["sources"][0].update({"url": "ftp://example.com"}), "sources[0].url"),
        (
            lambda d: d["sources"][0].update({"fetched_at": "2026-12-06T05:45:00"}),
            "sources[0].fetched_at",
        ),
        (lambda d: d["sources"][0].update({"unknown": "x"}), "sources[0]"),
        (
            lambda d: d["characters"].append(
                {**copy.deepcopy(d["characters"][0]), "name": "nahida"}
            ),
            "characters[5].name",
        ),
        (lambda d: d["characters"][0].update({"hoyo_id": True}), "characters[0].hoyo_id"),
        (lambda d: d["characters"][0].update({"hoyo_id": 0}), "characters[0].hoyo_id"),
        (lambda d: d["characters"][0].update({"tier": "SS"}), "characters[0].tier"),
        (lambda d: d["characters"][0].update({"role": "Healer"}), "characters[0].role"),
        (
            lambda d: d["characters"][0].update({"key_constellations": [0]}),
            "characters[0].key_constellations",
        ),
        (
            lambda d: d["characters"][0].update({"key_constellations": [7]}),
            "characters[0].key_constellations",
        ),
        (
            lambda d: d["characters"][0].update({"key_constellations": [2, 2]}),
            "characters[0].key_constellations",
        ),
        (
            lambda d: d["characters"][0].update({"key_constellations": [4, 2]}),
            "characters[0].key_constellations",
        ),
        (
            lambda d: d["characters"][0].update({"key_constellations": [True]}),
            "characters[0].key_constellations",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update({"target_level": 0}),
            "characters[0].stop_points.target_level",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update({"target_level": 91}),
            "characters[0].stop_points.target_level",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update({"target_level": True}),
            "characters[0].stop_points.target_level",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update({"talent_priority": []}),
            "characters[0].stop_points.talent_priority",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update(
                {"talent_priority": ["skill", "skill"]}
            ),
            "characters[0].stop_points.talent_priority",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update({"talent_priority": ["ult"]}),
            "characters[0].stop_points.talent_priority",
        ),
        (
            lambda d: d["characters"][0]["stop_points"]["talent_targets"].update({"normal": 0}),
            "characters[0].stop_points.talent_targets.normal",
        ),
        (
            lambda d: d["characters"][0]["stop_points"]["talent_targets"].update({"burst": 11}),
            "characters[0].stop_points.talent_targets.burst",
        ),
        (
            lambda d: d["characters"][0]["stop_points"]["talent_targets"].update({"skill": True}),
            "characters[0].stop_points.talent_targets.skill",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update({"er_target": 99.0}),
            "characters[0].stop_points.er_target",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update({"er_target": 401.0}),
            "characters[0].stop_points.er_target",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update({"er_target": True}),
            "characters[0].stop_points.er_target",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update({"er_target": float("nan")}),
            "characters[0].stop_points.er_target",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update({"er_target": float("inf")}),
            "characters[0].stop_points.er_target",
        ),
        (
            lambda d: d["characters"][0]["stop_points"].update({"substat_targets": []}),
            "characters[0].stop_points.substat_targets",
        ),
        (
            lambda d: d["characters"][0]["stop_points"]["stat_benchmarks"][0].update(
                {"min_value": -1.0}
            ),
            "characters[0].stop_points.stat_benchmarks[0].min_value",
        ),
        (
            lambda d: d["characters"][0]["stop_points"]["stat_benchmarks"][0].update(
                {"min_value": True}
            ),
            "characters[0].stop_points.stat_benchmarks[0].min_value",
        ),
        (
            lambda d: d["characters"][0]["stop_points"]["stat_benchmarks"][0].update(
                {"min_value": float("nan")}
            ),
            "characters[0].stop_points.stat_benchmarks[0].min_value",
        ),
        (
            lambda d: d["characters"][0].update({"recommended_sets": []}),
            "characters[0].recommended_sets",
        ),
        (
            lambda d: d["characters"][0]["recommended_sets"][0].update(
                {"pieces": [{"set_name": "Deepwood Memories", "count": 2}]}
            ),
            "characters[0].recommended_sets[0].pieces",
        ),
        (
            lambda d: d["characters"][0]["recommended_sets"][0].update(
                {"pieces": [{"set_name": "Deepwood Memories", "count": 3}]}
            ),
            "characters[0].recommended_sets[0].pieces",
        ),
        (
            lambda d: d["characters"][0]["main_stats"].update({"sands": []}),
            "characters[0].main_stats.sands",
        ),
        (
            lambda d: d["characters"][0]["ranked_weapons"][0].update({"rarity": 6}),
            "characters[0].ranked_weapons[0].rarity",
        ),
        (
            lambda d: d["characters"][0]["ranked_weapons"][0].update({"rarity": True}),
            "characters[0].ranked_weapons[0].rarity",
        ),
        (
            lambda d: d["characters"][0]["ranked_weapons"][0].update({"refinement": 6}),
            "characters[0].ranked_weapons[0].refinement",
        ),
        (
            lambda d: d["characters"][0]["ranked_weapons"][0].update({"refinement": 0}),
            "characters[0].ranked_weapons[0].refinement",
        ),
        (
            lambda d: d["characters"][0]["ranked_weapons"][1].update({"rank": 1}),
            "characters[0].ranked_weapons[1].rank",
        ),
        (
            lambda d: d["teams"].append(
                {**copy.deepcopy(d["teams"][0]), "key": "nahida-hyperbloom"}
            ),
            "teams[2].key",
        ),
        (lambda d: d["teams"][0].update({"key": "Bad Key"}), "teams[0].key"),
        (lambda d: d["teams"][0].update({"mode": "coop"}), "teams[0].mode"),
        (lambda d: d["teams"][0].update({"rank": 0}), "teams[0].rank"),
        (lambda d: d["teams"][0].update({"usage_pct": 100.5}), "teams[0].usage_pct"),
        (lambda d: d["teams"][0].update({"usage_pct": True}), "teams[0].usage_pct"),
        (lambda d: d["teams"][0].update({"usage_pct": float("inf")}), "teams[0].usage_pct"),
        (lambda d: d["teams"][0]["slots"].pop(), "teams[0].slots"),
        (
            lambda d: d["teams"][0]["slots"][1].update({"character": "nahida"}),
            "teams[0].slots[1].character",
        ),
        (
            lambda d: d["teams"][0]["slots"][0].update({"required": 1}),
            "teams[0].slots[0].required",
        ),
        (
            lambda d: d["teams"][0]["slots"][0].update({"role": "Carry"}),
            "teams[0].slots[0].role",
        ),
    ],
)
def test_parse_meta_rejects_invalid_payloads(
    mutator: Any,
    expected_path: str,
) -> None:
    payload = valid_raw()
    mutator(payload)
    with pytest.raises(MetaSchemaError) as exc_info:
        parse_meta(payload)
    assert expected_path in str(exc_info.value)


def test_parse_meta_rejects_non_object_and_bad_file(tmp_path: Path) -> None:
    with pytest.raises(MetaSchemaError):
        parse_meta(["not", "an", "object"])

    missing = tmp_path / "missing.json"
    with pytest.raises(MetaSchemaError):
        load_meta_file(missing)

    broken = tmp_path / "broken.json"
    broken.write_text("{bad json", encoding="utf-8")
    with pytest.raises(MetaSchemaError):
        load_meta_file(broken)


def test_load_meta_from_file_caches_atomically_and_respects_dry_run(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    meta_file = tmp_path / "meta.json"
    meta_file.write_text(VALID_PATH.read_text(encoding="utf-8"), encoding="utf-8")

    dry = asyncio.run(load_meta(cache_dir, meta_file=meta_file, dry_run=True))
    assert dry.source == "file"
    assert dry.data is not None and dry.data.version == "5.3-2026w49"
    assert not cache_dir.exists()

    written = asyncio.run(load_meta(cache_dir, meta_file=meta_file, dry_run=False))
    assert written.source == "file"
    assert [p.name for p in cached_versions(cache_dir)] == ["5.3-2026w49"]
    assert (cache_dir / "5.3-2026w49" / "meta.json").is_file()
    assert not [p for p in cache_dir.iterdir() if p.name.startswith(".partial")]


def test_load_meta_fetches_reuses_cache_and_updates_when_changed(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    fetch = FakeFetch()

    first = asyncio.run(load_meta(cache_dir, fetch=fetch))
    assert first.source == "fetched"
    assert first.data is not None and first.data.version == "5.3-2026w49"
    assert fetch.calls == 1
    assert [p.name for p in cached_versions(cache_dir)] == ["5.3-2026w49"]
    assert not [p for p in cache_dir.iterdir() if p.name.startswith(".partial")]

    second = asyncio.run(load_meta(cache_dir, fetch=FakeFetch()))
    assert second.source == "cached"
    assert second.data == first.data

    updated_payload = valid_raw()
    updated_payload["game_version"] = "5.4"
    third = asyncio.run(load_meta(cache_dir, fetch=FakeFetch(updated_payload)))
    assert third.source == "fetched"
    assert third.data is not None and third.data.game_version == "5.4"


def test_load_meta_falls_back_to_newest_valid_cache_on_error(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    old_payload = valid_raw()
    old_payload["version"] = "5.2-2026w45"
    new_payload = valid_raw()
    new_payload["version"] = "5.3-2026w49"

    asyncio.run(load_meta(cache_dir, fetch=FakeFetch(old_payload)))
    asyncio.run(load_meta(cache_dir, fetch=FakeFetch(new_payload)))
    os.utime(cache_dir / "5.2-2026w45", (1, 1))

    # Remote fetch error falls back to newest cache.
    fallback = asyncio.run(load_meta(cache_dir, fetch=FakeFetch(MetaError("HTTP 500"))))
    assert fallback.source == "old cache"
    assert fallback.data is not None and fallback.data.version == "5.3-2026w49"
    assert any("HTTP 500" in w for w in fallback.warnings)
    assert any("5.3-2026w49" in w for w in fallback.warnings)

    # Corrupt newest cache is skipped in favor of older valid cache.
    (cache_dir / "5.3-2026w49" / "meta.json").write_text("{corrupt", encoding="utf-8")
    bad_schema = valid_raw()
    bad_schema["version"] = "5.4-2026w50"
    bad_schema["schema_version"] = 99
    fallback2 = asyncio.run(load_meta(cache_dir, fetch=FakeFetch(bad_schema)))
    assert fallback2.source == "old cache"
    assert fallback2.data is not None and fallback2.data.version == "5.2-2026w45"
    assert any("schema_version" in w for w in fallback2.warnings)


def test_load_meta_with_no_source_and_no_cache_returns_none(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    result = asyncio.run(load_meta(cache_dir))
    assert result.data is None
    assert result.source is None
    assert any("neither META_FILE nor META_URL" in w for w in result.warnings)
    assert any("No cached meta data available" in w for w in result.warnings)


def test_load_meta_from_settings_resolves_relative_meta_file_against_project_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    other_cwd = tmp_path / "other"
    home.mkdir()
    other_cwd.mkdir()
    local_meta = home / "fixtures" / "meta.json"
    local_meta.parent.mkdir(parents=True)
    local_meta.write_text(VALID_PATH.read_text(encoding="utf-8"), encoding="utf-8")

    monkeypatch.setenv("GPLANNER_HOME", str(home))
    monkeypatch.chdir(other_cwd)

    settings = Settings.load({"META_FILE": "fixtures/meta.json"})
    result = asyncio.run(load_meta_from_settings(settings, tmp_path / "cache"))
    assert result.source == "file"
    assert result.data is not None and result.data.version == "5.3-2026w49"


def test_meta_api_sends_bearer_token_and_redacts_secret_in_errors() -> None:
    secret = "super-secret-meta-token-value"
    seen_headers: list[dict[str, str]] = []
    mode = {"status": 200, "body": VALID_PATH.read_text(encoding="utf-8")}

    async def handler(request: aiohttp.web.Request) -> aiohttp.web.Response:
        seen_headers.append(dict(request.headers))
        return aiohttp.web.Response(
            status=mode["status"],
            text=mode["body"],
            content_type="application/json",
        )

    async def exercise() -> None:
        app = aiohttp.web.Application()
        app.router.add_get("/meta.json", handler)
        runner = aiohttp.web.AppRunner(app)
        await runner.setup()
        site = aiohttp.web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        assert site._server is not None
        port = site._server.sockets[0].getsockname()[1]
        url = f"http://127.0.0.1:{port}/meta.json"

        try:
            async with MetaApi(url, token=secret) as api:
                payload = await api()
                assert payload["version"] == "5.3-2026w49"
                assert seen_headers[-1]["Authorization"] == f"Bearer {secret}"
                assert seen_headers[-1]["Accept"] == "application/json"
                assert seen_headers[-1]["User-Agent"] == "gplanner/0.1"

                mode["status"] = 500
                mode["body"] = "internal error"
                with pytest.raises(MetaError) as err_500:
                    await api()
                assert "500" in str(err_500.value)
                assert secret not in str(err_500.value)

                mode["status"] = 200
                mode["body"] = "{not valid json"
                with pytest.raises(MetaError) as err_json:
                    await api()
                assert secret not in str(err_json.value)

                mode["body"] = "[]"
                with pytest.raises(MetaError) as err_shape:
                    await api()
                assert secret not in str(err_shape.value)
        finally:
            await runner.cleanup()

    asyncio.run(exercise())


def _sample_ambr_data() -> AmbrData:
    return AmbrData(
        version="72f1",
        avatars={
            10000005: AmbrAvatar(
                id=10000005,
                name="Traveler",
                element="Cryo",
                weapon_type="Sword",
                rarity=5,
                region="Mainactor",
                icon_url="",
            ),
            10000047: AmbrAvatar(
                id=10000047,
                name="Kaedehara Kazuha",
                element="Anemo",
                weapon_type="Sword",
                rarity=5,
                region="Inazuma",
                icon_url="",
            ),
            10000073: AmbrAvatar(
                id=10000073,
                name="Nahida",
                element="Dendro",
                weapon_type="Catalyst",
                rarity=5,
                region="Sumeru",
                icon_url="",
            ),
            10000089: AmbrAvatar(
                id=10000089,
                name="Furina",
                element="Hydro",
                weapon_type="Sword",
                rarity=5,
                region="Fontaine",
                icon_url="",
            ),
            10000096: AmbrAvatar(
                id=10000096,
                name="Arlecchino",
                element="Pyro",
                weapon_type="Polearm",
                rarity=5,
                region="Fatui",
                icon_url="",
            ),
        },
        weapons={
            11521: AmbrWeapon(11521, "Exaiphanes Blade", "Sword", 5, ""),
            390002: AmbrWeapon(390002, "Exaiphanes Blade", "Sword", 4, ""),
            11513: AmbrWeapon(11513, "Splendor of Tranquil Waters", "Sword", 5, ""),
            11503: AmbrWeapon(11503, "Freedom-Sworn", "Sword", 5, ""),
            13512: AmbrWeapon(13512, "Crimson Moon's Semblance", "Polearm", 5, ""),
            14511: AmbrWeapon(14511, "A Thousand Floating Dreams", "Catalyst", 5, ""),
            14403: AmbrWeapon(14403, "Sacrificial Fragments", "Catalyst", 4, ""),
            14302: AmbrWeapon(14302, "Magic Guide", "Catalyst", 3, ""),
            14402: AmbrWeapon(14402, "The Widsith", "Catalyst", 4, ""),
            13415: AmbrWeapon(13415, '"The Catch"', "Polearm", 4, ""),
            12502: AmbrWeapon(12502, "Wolf's Gravestone", "Claymore", 5, ""),
        },
        artifact_sets={
            15025: AmbrArtifactSet(15025, "Deepwood Memories", ""),
            15026: AmbrArtifactSet(15026, "Gilded Dreams", ""),
            15003: AmbrArtifactSet(15003, "Wanderer's Troupe", ""),
            15032: AmbrArtifactSet(15032, "Golden Troupe", ""),
            15035: AmbrArtifactSet(15035, "Fragment of Harmonic Whimsy", ""),
            15002: AmbrArtifactSet(15002, "Viridescent Venerer", ""),
            15046: AmbrArtifactSet(15046, "Disenchantment in Deep Shadow", ""),
        },
        domains_by_item={},
    )


def _semantic_clean_raw() -> dict[str, Any]:
    base = valid_raw()
    nahida = copy.deepcopy(base["characters"][0])
    furina = copy.deepcopy(base["characters"][1])
    furina["ranked_weapons"] = [{"name": "Splendor of Tranquil Waters", "rarity": 5, "rank": 1}]

    kazuha = copy.deepcopy(furina)
    kazuha["name"] = "Kaedehara Kazuha"
    kazuha["hoyo_id"] = 10000047
    kazuha["recommended_sets"] = [{"pieces": [{"set_name": "Viridescent Venerer", "count": 4}]}]
    kazuha["ranked_weapons"] = [{"name": "Freedom-Sworn", "rarity": 5, "rank": 1}]

    traveler = copy.deepcopy(furina)
    traveler["name"] = "Traveler (Cryo)"
    traveler["hoyo_id"] = None
    traveler["recommended_sets"] = [
        {"pieces": [{"set_name": "Disenchantment in Deep Shadow", "count": 4}]}
    ]
    traveler["ranked_weapons"] = [{"name": "Exaiphanes Blade", "rarity": 5, "rank": 1}]

    arlecchino = copy.deepcopy(nahida)
    arlecchino["name"] = "Arlecchino"
    arlecchino["hoyo_id"] = 10000096
    arlecchino["recommended_sets"] = [
        {"pieces": [{"set_name": "Fragment of Harmonic Whimsy", "count": 4}]}
    ]
    arlecchino["ranked_weapons"] = [{"name": "Crimson Moon's Semblance", "rarity": 5, "rank": 1}]

    base["characters"] = [nahida, furina, kazuha, traveler, arlecchino]
    base["teams"] = [
        {
            "key": "team-one",
            "name": "Team One",
            "archetype": "Vaporize",
            "rank": 1,
            "usage_pct": 30.0,
            "mode": "abyss",
            "slots": [
                {
                    "character": "Arlecchino",
                    "role": "On-Field DPS",
                    "required": True,
                    "substitutes": [],
                },
                {"character": "Furina", "role": "Sub-DPS", "required": True, "substitutes": []},
                {"character": "Kazuha", "role": "Support", "required": False, "substitutes": []},
                {
                    "character": "Pyro Traveler",
                    "role": "Sub-DPS",
                    "required": False,
                    "substitutes": [],
                },
            ],
        },
        {
            "key": "team-two",
            "name": "Team Two",
            "archetype": "Bloom",
            "rank": 2,
            "usage_pct": 20.0,
            "mode": "stygian",
            "slots": [
                {"character": "Nahida", "role": "Sub-DPS", "required": True, "substitutes": []},
                {"character": "Furina", "role": "Support", "required": True, "substitutes": []},
                {
                    "character": "Kaedehara Kazuha",
                    "role": "Support",
                    "required": False,
                    "substitutes": [],
                },
                {"character": "Traveler", "role": "Sub-DPS", "required": False, "substitutes": []},
            ],
        },
    ]
    return base


def test_validate_meta_semantics_passes_with_aliases_traveler_and_duplicate_weapons() -> None:
    ambr = _sample_ambr_data()
    meta = parse_meta(_semantic_clean_raw())
    assert validate_meta_semantics(meta, ambr) == ()


def test_validate_meta_semantics_flags_all_defect_classes() -> None:
    ambr = _sample_ambr_data()

    # Missing team slot character + degenerate ranks + weapon name in recommended_sets
    raw = _semantic_clean_raw()
    raw["teams"][0]["slots"][2]["character"] = "Zhongli"
    raw["teams"].append({**copy.deepcopy(raw["teams"][1]), "key": "team-three", "rank": 1})
    raw["teams"][1]["rank"] = 1
    raw["characters"][0]["recommended_sets"][0]["pieces"][0]["set_name"] = (
        "A Thousand Floating Dreams"
    )
    issues_no_ambr = validate_meta_semantics(parse_meta(raw))
    assert any("Zhongli" in msg for msg in issues_no_ambr)
    assert any("degenerate" in msg for msg in issues_no_ambr)
    assert any("weapon name" in msg for msg in issues_no_ambr)

    # With AmbrData: unknown set, weapon type/rarity mismatch, bad hoyo_id, unknown char
    raw2 = _semantic_clean_raw()
    raw2["characters"][0]["recommended_sets"][0]["pieces"][0]["set_name"] = "Galleries"
    raw2["characters"][0]["ranked_weapons"][0] = {
        "name": "Wolf's Gravestone",
        "rarity": 5,
        "rank": 1,
    }
    raw2["characters"][1]["ranked_weapons"][0] = {
        "name": "Exaiphanes Blade",
        "rarity": 3,
        "rank": 1,
    }
    raw2["characters"][2]["hoyo_id"] = 10000073  # Nahida's ID on Kazuha
    bad_char = copy.deepcopy(raw2["characters"][0])
    bad_char["name"] = "Invented Character"
    bad_char["hoyo_id"] = None
    bad_char["recommended_sets"] = [{"pieces": [{"set_name": "Deepwood Memories", "count": 4}]}]
    bad_char["ranked_weapons"] = [{"name": "Missing Sword", "rarity": 4, "rank": 1}]
    raw2["characters"].append(bad_char)

    issues = validate_meta_semantics(parse_meta(raw2), ambr)
    assert any("unknown artifact set 'Galleries'" in msg for msg in issues)
    assert any("Claymore, expected Catalyst" in msg for msg in issues)
    assert any("rarity 3*, expected 4, 5*" in msg for msg in issues)
    assert any("belongs to 'Nahida'" in msg for msg in issues)
    assert any("Unknown character 'Invented Character'" in msg for msg in issues)
    assert any("unknown ranked weapon 'Missing Sword'" in msg for msg in issues)

    # Unique "The "-stripped fallback catches weapon type mismatch while resolving "Widsith"
    raw3 = _semantic_clean_raw()
    raw3["characters"][0]["ranked_weapons"][0] = {"name": "Widsith", "rarity": 4, "rank": 1}
    assert validate_meta_semantics(parse_meta(raw3), ambr) == ()
    raw3["characters"][1]["ranked_weapons"][0] = {"name": "Widsith", "rarity": 4, "rank": 1}
    issues_the = validate_meta_semantics(parse_meta(raw3), ambr)
    assert any("Catalyst, expected Sword" in msg for msg in issues_the)

    # Quote-stripped fallback resolves 'The Catch' against Ambr '"The Catch"'
    raw4 = _semantic_clean_raw()
    # Arlecchino (Polearm) with unquoted 'The Catch' passes with zero issues
    raw4["characters"][4]["ranked_weapons"][0] = {"name": "The Catch", "rarity": 4, "rank": 1}
    assert validate_meta_semantics(parse_meta(raw4), ambr) == ()
    # Furina (Sword) with unquoted 'The Catch' catches Polearm vs Sword mismatch
    raw4["characters"][1]["ranked_weapons"][0] = {"name": "The Catch", "rarity": 4, "rank": 1}
    issues_catch = validate_meta_semantics(parse_meta(raw4), ambr)
    assert any("Polearm, expected Sword" in msg for msg in issues_catch)


def test_load_meta_from_settings_falls_back_to_default_local_meta_when_present(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    default_meta = home / DEFAULT_LOCAL_META_REL
    default_meta.parent.mkdir(parents=True)
    default_meta.write_text(VALID_PATH.read_text(encoding="utf-8"), encoding="utf-8")

    monkeypatch.setenv("GPLANNER_HOME", str(home))
    settings = Settings.load({})
    assert settings.meta_file is None
    assert settings.meta_url is None

    res = asyncio.run(load_meta_from_settings(settings, tmp_path / "cache", dry_run=True))
    assert res.source == "file"
    assert res.warnings == ()
    assert res.data is not None and res.data.version == "5.3-2026w49"

    # Without default_meta, preserves missing-config warning behavior.
    default_meta.unlink()
    missing = asyncio.run(load_meta_from_settings(settings, tmp_path / "cache2", dry_run=True))
    assert missing.source is None
    assert missing.data is None
    assert any("neither META_FILE nor META_URL" in w for w in missing.warnings)
