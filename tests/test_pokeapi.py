"""Test af datalaget mod PokeAPI (bruger netværk første gang, derefter cachen i .cache/)."""

import pytest

import pokeapi


def test_typo_is_resolved():
    name, pid, correction = pokeapi.resolve_name("Bulbasuar")
    assert (name, pid) == ("bulbasaur", 1)
    assert correction is not None


def test_special_names():
    assert pokeapi.resolve_name("Mr. Mime")[0] == "mr-mime"
    assert pokeapi.resolve_name("Farfetch'd")[0] == "farfetchd"
    assert pokeapi.resolve_name("nidoran female")[0] == "nidoran-f"


def test_later_generation_is_rejected():
    with pytest.raises(pokeapi.PokeAPIError, match="after Generation 3"):
        pokeapi.resolve_name("Lucario")


def test_unknown_name_is_rejected():
    with pytest.raises(pokeapi.PokeAPIError):
        pokeapi.resolve_name("Agumon")


def test_clefairy_is_normal_in_gen3():
    info, _ = pokeapi.get_pokemon("clefairy")
    assert info.types == ["normal"]
    assert info.abilities == ["cute-charm"]


def test_gen3_stats_are_used():
    info, _ = pokeapi.get_pokemon("butterfree")
    assert info.base_stats["special-attack"] == 80  # 90 fra Gen 6


def test_ekans_not_in_leafgreen_but_sandshrew_is():
    assert pokeapi.get_encounters(23) == []
    assert any(e.location == "Route 4" for e in pokeapi.get_encounters(27))


def test_wild_moves_use_gen3_types():
    moves = pokeapi.get_wild_moves(41, 8)  # Zubat lv 8
    assert 1 <= len(moves) <= 4
    assert all(m.level_learned <= 8 for m in moves)
    assert all(m.type != "fairy" for m in moves)
