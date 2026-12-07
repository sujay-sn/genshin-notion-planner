"""Tests for data/artifact_domains.yaml coverage and Ambr reliquary alignment."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gplanner.planner.classify import ArtifactDomainMap, load_artifact_domains
from gplanner.planner.resin import NON_DOMAIN_ARTIFACT_SETS

ROOT = Path(__file__).parent.parent
ARTIFACT_DOMAINS_PATH = ROOT / "data" / "artifact_domains.yaml"
AMBR_RELIQUARY_PATH = ROOT / ".cache" / "ambr" / "72f1" / "reliquary.json"

POST_NATLAN_SETS: tuple[tuple[str, str, str, str], ...] = (
    ("15041", "Night of the Sky's Unveiling", "Frostladen Machinery", "Nod-Krai"),
    ("15042", "Silken Moon's Serenade", "Frostladen Machinery", "Nod-Krai"),
    ("15043", "Aubade of Morningstar and Moon", "Moonchild's Treasures", "Nod-Krai"),
    ("15044", "A Day Carved From Rising Winds", "Moonchild's Treasures", "Nod-Krai"),
    ("15045", "Celestial Gift", "Thorny Crown of the Mountain Wind", "Mondstadt"),
    ("15046", "Disenchantment in Deep Shadow", "Thorny Crown of the Mountain Wind", "Mondstadt"),
    ("15047", "Scarlet Proof", "Inverted Glacier", "Snezhnaya"),
    ("15048", "Heart of the Furnace", "Inverted Glacier", "Snezhnaya"),
)


def test_load_artifact_domains_parses_cleanly() -> None:
    domains = load_artifact_domains(ARTIFACT_DOMAINS_PATH)
    assert isinstance(domains, ArtifactDomainMap)
    assert len(domains.domains) == 22

    # Strongbox/boss-only 5-star sets stay unmapped.
    for set_name in ("Gladiator's Finale", "Wanderer's Troupe"):
        assert domains.find(set_name) is None


@pytest.mark.parametrize(
    ("_set_id", "set_name", "expected_domain", "expected_region"),
    POST_NATLAN_SETS,
)
def test_post_natlan_artifact_sets_resolve_to_exact_domain_and_region(
    _set_id: str,
    set_name: str,
    expected_domain: str,
    expected_region: str,
) -> None:
    domains = load_artifact_domains(ARTIFACT_DOMAINS_PATH)

    match = domains.find(set_name)
    assert match is not None, f"missing domain mapping for {set_name}"
    assert match.domain == expected_domain
    assert match.region == expected_region

    normalized = domains.find(f"  {set_name.lower()}  ")
    assert normalized == match


def test_post_natlan_sets_and_five_star_coverage_match_cached_ambr_reliquary() -> None:
    if not AMBR_RELIQUARY_PATH.is_file():
        pytest.skip("Ambr 72f1 reliquary cache not present")

    raw = json.loads(AMBR_RELIQUARY_PATH.read_text(encoding="utf-8"))
    items: dict[str, dict[str, object]] = raw["items"]
    domains = load_artifact_domains(ARTIFACT_DOMAINS_PATH)

    for set_id, set_name, expected_domain, expected_region in POST_NATLAN_SETS:
        assert set_id in items, f"missing set id {set_id} in cached reliquary.json"
        entry = items[set_id]
        assert entry["name"] == set_name
        assert 5 in entry["levelList"]  # type: ignore[operator]
        resolved = domains.find(str(entry["name"]))
        assert resolved is not None
        assert (resolved.domain, resolved.region) == (expected_domain, expected_region)

    five_star_sets = [
        str(item["name"])
        for item in items.values()
        if 5 in item.get("levelList", ())  # type: ignore[operator]
    ]
    unmapped = [
        name
        for name in five_star_sets
        if name.casefold() not in NON_DOMAIN_ARTIFACT_SETS and domains.find(name) is None
    ]
    assert unmapped == []
