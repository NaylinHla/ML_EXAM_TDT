"""Enhedstest af de deterministiske dele (ingen LLM). Kør: python -m pytest"""

import pytest

import gen3


def test_chart_has_17_types_and_no_fairy():
    assert len(gen3.TYPES) == 17
    assert "fairy" not in gen3.TYPE_CHART


@pytest.mark.parametrize("atk,defender,expected", [
    ("ground", ["flying"], 0.0),
    ("water", ["rock", "ground"], 4.0),      # Geodude/Onix
    ("grass", ["rock", "ground"], 4.0),
    ("ghost", ["normal"], 0.0),
    ("normal", ["ghost"], 0.0),
    ("electric", ["ground"], 0.0),
    ("psychic", ["dark"], 0.0),
    ("ghost", ["steel"], 0.5),               # Gen 3: Steel resisted Ghost (changed in Gen 6)
    ("dark", ["steel"], 0.5),
    ("dragon", ["dragon", "flying"], 2.0),
    ("fire", ["grass", "bug"], 4.0),         # Paras
    ("electric", ["water", "flying"], 4.0),  # Gyarados
    ("fighting", ["ghost", "poison"], 0.0),
])
def test_effectiveness(atk, defender, expected):
    assert gen3.effectiveness(atk, defender) == expected


def test_gengar_weaknesses_gen3():
    assert sorted(gen3.weaknesses(["ghost", "poison"])) == ["dark", "ghost", "ground", "psychic"]


def test_validate_types_rejects_fairy():
    with pytest.raises(ValueError):
        gen3.validate_types(["fairy"])


def test_master_ball_always_catches():
    assert gen3.catch_probability(3, 100, "none", "master") == 1.0


def test_easy_pokemon_guaranteed_at_low_hp():
    # capture rate 255, 10% HP, Great Ball: a = 2.8/3 * 255 * 1.5 > 255 -> sikker fangst
    assert gen3.catch_probability(255, 10, "none", "great") == 1.0
    # fuld HP + Poké Ball: a = 85 -> ca. 1/3 (kendt værdi for fx Caterpie)
    assert gen3.catch_probability(255, 100, "none", "poke") == pytest.approx(1 / 3, abs=0.01)


def test_catch_chance_is_monotone():
    full = gen3.catch_probability(45, 100, "none", "poke")
    low = gen3.catch_probability(45, 10, "none", "poke")
    asleep = gen3.catch_probability(45, 10, "sleep", "poke")
    ultra = gen3.catch_probability(45, 10, "sleep", "ultra")
    assert full < low < asleep < ultra


def test_mewtwo_is_hard():
    p = gen3.catch_probability(3, 100, "none", "poke")
    assert p < 0.02


def test_net_ball_only_for_water_and_bug():
    water = gen3.catch_probability(45, 100, "none", "net", ["water"])
    rock = gen3.catch_probability(45, 100, "none", "net", ["rock"])
    assert water > rock == gen3.catch_probability(45, 100, "none", "poke")


def test_aliases():
    assert gen3.normalise_ball("Ultra Ball") == "ultra"
    assert gen3.normalise_ball("Poké Ball") == "poke"
    assert gen3.normalise_status("asleep") == "sleep"
    with pytest.raises(ValueError):
        gen3.normalise_ball("dusk")


def test_balls_needed():
    assert gen3.balls_needed(1.0) == 1
    assert gen3.balls_needed(0.5) == 4  # 1 - 0.5^4 = 93.75%
