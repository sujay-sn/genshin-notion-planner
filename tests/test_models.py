from __future__ import annotations

import pytest

from gplanner.models import (
    ArtifactDomain,
    FarmCharacter,
    FarmMaterial,
    FarmTeam,
    ascension_for_level,
)


@pytest.mark.parametrize(
    ("level", "expected"),
    [
        (1, (0, False)),
        (19, (0, False)),
        (20, (0, True)),
        (21, (1, False)),
        (40, (1, True)),
        (41, (2, False)),
        (50, (2, True)),
        (60, (3, True)),
        (70, (4, True)),
        (79, (5, False)),
        (80, (5, True)),
        (81, (6, False)),
        (90, (6, False)),
    ],
)
def test_ascension_for_level(level: int, expected: tuple[int, bool]) -> None:
    assert ascension_for_level(level) == expected


def test_ascension_rejects_level_zero() -> None:
    with pytest.raises(ValueError):
        ascension_for_level(0)


def test_farm_models_keep_backward_compatible_defaults() -> None:
    mat = FarmMaterial("mat-1", "Glaze Lily", "Local specialty")
    assert (mat.icon, mat.item_id, mat.resin_cost) == (None, None, None)

    mat_full = FarmMaterial(
        "mat-2",
        "Quelled Creeper",
        "Boss drop",
        "Dendro Hypostasis",
        "Sumeru",
        ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
        None,
        12,
        None,
        "https://example.invalid/creeper.png",
        113040,
        40,
    )
    assert mat_full.item_id == 113040
    assert mat_full.resin_cost == 40

    char = FarmCharacter("char-1", "Nahida", 1, "https://example.invalid/icon.png", None)
    assert char.hoyo_id is None
    assert char.building is True
    assert char.build_status is None
    assert char.recommended_set == ""
    assert char.build_check == ""

    team = FarmTeam("team-1", "Hyperbloom", "nahida-hyperbloom", True)
    assert team.member_pages == ()
    assert team.readiness_pct is None
    assert team.archetype == ""
    assert team.notes == ""

    domain = ArtifactDomain("Spire of Solitary Enlightenment")
    assert domain.region is None
    assert domain.sets == ()
