"""Deterministisk spillogik for Generation 3 (FireRed/LeafGreen). Ingen LLM, ingen netværk.

* Typetabellen er hardcodet, fordi PokeAPI kun giver den nuværende tabel
  (med Fairy og ændringerne fra Gen 6, hvor Steel mistede sin resistens mod Ghost/Dark).
* Fangstformlen er Gen 3-formlen, så procenterne regnes ud - LLM'en må aldrig gætte dem.
"""

import math

TYPES = [
    "normal", "fire", "water", "electric", "grass", "ice", "fighting", "poison", "ground",
    "flying", "psychic", "bug", "rock", "ghost", "dragon", "dark", "steel",
]

# angriber -> {forsvarer: multiplikator}; alt der ikke står her er 1x
_SUPER = {
    "fire": ["grass", "ice", "bug", "steel"],
    "water": ["fire", "ground", "rock"],
    "electric": ["water", "flying"],
    "grass": ["water", "ground", "rock"],
    "ice": ["grass", "ground", "flying", "dragon"],
    "fighting": ["normal", "ice", "rock", "dark", "steel"],
    "poison": ["grass"],
    "ground": ["fire", "electric", "poison", "rock", "steel"],
    "flying": ["grass", "fighting", "bug"],
    "psychic": ["fighting", "poison"],
    "bug": ["grass", "psychic", "dark"],
    "rock": ["fire", "ice", "flying", "bug"],
    "ghost": ["psychic", "ghost"],
    "dragon": ["dragon"],
    "dark": ["psychic", "ghost"],
    "steel": ["ice", "rock"],
}
_NOT_VERY = {
    "normal": ["rock", "steel"],
    "fire": ["fire", "water", "rock", "dragon"],
    "water": ["water", "grass", "dragon"],
    "electric": ["electric", "grass", "dragon"],
    "grass": ["fire", "grass", "poison", "flying", "bug", "dragon", "steel"],
    "ice": ["fire", "water", "ice", "steel"],
    "fighting": ["poison", "flying", "psychic", "bug"],
    "poison": ["poison", "ground", "rock", "ghost"],
    "ground": ["grass", "bug"],
    "flying": ["electric", "rock", "steel"],
    "psychic": ["psychic", "steel"],
    "bug": ["fire", "fighting", "poison", "flying", "ghost", "steel"],
    "rock": ["fighting", "ground", "steel"],
    "ghost": ["dark", "steel"],
    "dragon": ["steel"],
    "dark": ["fighting", "dark", "steel"],
    "steel": ["fire", "water", "electric", "steel"],
}
_IMMUNE = {
    "normal": ["ghost"],
    "electric": ["ground"],
    "fighting": ["ghost"],
    "poison": ["steel"],
    "ground": ["flying"],
    "psychic": ["dark"],
    "ghost": ["normal"],
}

TYPE_CHART: dict[str, dict[str, float]] = {}
for _atk in TYPES:
    row = {d: 1.0 for d in TYPES}
    for d in _SUPER.get(_atk, []):
        row[d] = 2.0
    for d in _NOT_VERY.get(_atk, []):
        row[d] = 0.5
    for d in _IMMUNE.get(_atk, []):
        row[d] = 0.0
    TYPE_CHART[_atk] = row

# I Gen 3 bestemmer typen, om et angreb er fysisk eller specielt
PHYSICAL_TYPES = {"normal", "fighting", "flying", "poison", "ground", "rock", "bug", "ghost", "steel"}


def move_category(move_type: str, damage_class: str) -> str:
    if damage_class == "status":
        return "status"
    return "physical" if move_type in PHYSICAL_TYPES else "special"


def validate_types(types: list[str]) -> list[str]:
    """Deterministisk tjek af typer: små bogstaver, kendt i Gen 3, 1-2 styk."""
    clean = [t.strip().lower() for t in types if t.strip()]
    unknown = [t for t in clean if t not in TYPE_CHART]
    if unknown:
        raise ValueError(f"Unknown Gen 3 type(s): {', '.join(unknown)} (Fairy did not exist in Gen 3).")
    if not 1 <= len(clean) <= 2:
        raise ValueError("A Pokémon has one or two types.")
    return clean


def effectiveness(attack_type: str, defender_types: list[str]) -> float:
    mult = 1.0
    for d in defender_types:
        mult *= TYPE_CHART[attack_type][d]
    return mult


def defensive_profile(defender_types: list[str]) -> dict[str, list[str]]:
    """Hvor meget hver angrebstype gør mod forsvareren, grupperet efter multiplikator."""
    groups = {"4x": [], "2x": [], "0.5x": [], "0.25x": [], "0x": []}
    for atk in TYPES:
        m = effectiveness(atk, defender_types)
        key = {4.0: "4x", 2.0: "2x", 0.5: "0.5x", 0.25: "0.25x", 0.0: "0x"}.get(m)
        if key:
            groups[key].append(atk)
    return groups


def weaknesses(defender_types: list[str]) -> list[str]:
    p = defensive_profile(defender_types)
    return p["4x"] + p["2x"]


def resistances(defender_types: list[str]) -> list[str]:
    p = defensive_profile(defender_types)
    return p["0.25x"] + p["0.5x"] + p["0x"]


def offensive_coverage(attack_type: str) -> dict[str, list[str]]:
    """Hvilke enkelttyper et angreb af denne type rammer hårdt/svagt."""
    row = TYPE_CHART[attack_type]
    return {
        "super_effective_against": [d for d, m in row.items() if m == 2.0],
        "resisted_by": [d for d, m in row.items() if m == 0.5],
        "no_effect_on": [d for d, m in row.items() if m == 0.0],
    }


# --- fangst ---------------------------------------------------------------

BALLS = {
    "poke": 1.0, "great": 1.5, "ultra": 2.0, "safari": 1.5, "master": 255.0,
    "net": 1.0, "nest": 1.0, "premier": 1.0, "luxury": 1.0,
}
STATUS = {"none": 1.0, "sleep": 2.0, "freeze": 2.0, "paralysis": 1.5, "poison": 1.5, "burn": 1.5}

_BALL_ALIASES = {"pokeball": "poke", "poké": "poke", "pokéball": "poke", "greatball": "great",
                 "ultraball": "ultra", "masterball": "master", "netball": "net", "nestball": "nest",
                 "safariball": "safari"}
_STATUS_ALIASES = {"asleep": "sleep", "sleeping": "sleep", "frozen": "freeze", "paralyzed": "paralysis",
                   "paralysed": "paralysis", "par": "paralysis", "slp": "sleep", "poisoned": "poison",
                   "badly poisoned": "poison", "toxic": "poison", "burned": "burn", "burnt": "burn",
                   "psn": "poison", "brn": "burn", "frz": "freeze", "healthy": "none", "": "none"}


def normalise_ball(ball: str) -> str:
    b = ball.strip().lower().replace(" ", "").replace("-", "")
    b = _BALL_ALIASES.get(b, b.removesuffix("ball"))
    b = {"pok": "poke", "poké": "poke"}.get(b, b)
    if b not in BALLS:
        raise ValueError(f"Unknown ball '{ball}'. Known: {', '.join(BALLS)}.")
    return b


def normalise_status(status: str) -> str:
    s = status.strip().lower()
    s = _STATUS_ALIASES.get(s, s)
    if s not in STATUS:
        raise ValueError(f"Unknown status '{status}'. Known: {', '.join(STATUS)}.")
    return s


def ball_multiplier(ball: str, types: list[str], level: int | None) -> float:
    if ball == "net":
        return 3.0 if ("water" in types or "bug" in types) else 1.0
    if ball == "nest":
        if level is None:
            return 1.0
        return max(1.0, (40 - level) / 10)
    return BALLS[ball]


def catch_probability(
    capture_rate: int,
    hp_percent: float = 100.0,
    status: str = "none",
    ball: str = "poke",
    types: list[str] | None = None,
    level: int | None = None,
) -> float:
    """Sandsynlighed (0-1) for at fange med ét kast, Gen 3-formlen.

    a = (3*maxHP - 2*HP) * rate * ball / (3*maxHP) * status
    a >= 255 -> sikker fangst; ellers b = 1048560 / sqrt(sqrt(16711680 / a)) og
    der skal lykkes 4 rystetjek med chancen b/65536 hver.
    HP gives som procent, så maxHP går ud af brøken (lille afrunding ignoreres).
    """
    if not 0 < hp_percent <= 100:
        raise ValueError("hp_percent must be between 0 (exclusive) and 100.")
    if not 1 <= capture_rate <= 255:
        raise ValueError("capture_rate must be between 1 and 255.")
    ball = normalise_ball(ball)
    status = normalise_status(status)
    if ball == "master":
        return 1.0
    h = hp_percent / 100
    a = (3 - 2 * h) / 3 * capture_rate * ball_multiplier(ball, types or [], level) * STATUS[status]
    if a >= 255:
        return 1.0
    b = 1048560 / math.sqrt(math.sqrt(16711680 / a))
    return min(1.0, (b / 65536) ** 4)


def balls_needed(probability: float, target: float = 0.9) -> int | None:
    """Antal kast, før den samlede chance er mindst `target`."""
    if probability >= 1.0:
        return 1
    if probability <= 0:
        return None
    return math.ceil(math.log(1 - target) / math.log(1 - probability))
