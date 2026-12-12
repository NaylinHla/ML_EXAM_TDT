"""Datalaget: PokeAPI + lokal cache + rettelser til Generation 3. Ingen LLM her.

PokeAPI beskriver altid den nyeste generation. Derfor retter vi selv tilbage til
Gen 3 med felterne `past_types`, `past_stats`, `past_abilities` og (for angreb)
`past_values`, og vi bruger kun data for versionen "leafgreen" /
versionsgruppen "firered-leafgreen".
"""

import difflib
import hashlib
import json
import re
from pathlib import Path

import httpx

import gen3
from models import Encounter, Move, PokemonInfo

BASE_URL = "https://pokeapi.co/api/v2"
CACHE_DIR = Path(__file__).parent / ".cache"
GEN3_MAX_ID = 386  # Deoxys er det sidste Pokémon i Gen 3
KANTO_MAX_ID = 151
VERSION = "leafgreen"
VERSION_GROUP = "firered-leafgreen"

# versionsgrupper fra Gen 1-3; en ændring i past_values, der skete i en af dem, er ældre end LeafGreen
_GEN3_OR_OLDER_GROUPS = {
    "red-blue", "yellow", "gold-silver", "crystal", "ruby-sapphire", "emerald",
    "firered-leafgreen", "colosseum", "xd",
}
_GEN_NUMBER = {f"generation-{r}": i for i, r in enumerate(
    ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix"], start=1)}

_client = httpx.Client(timeout=20, headers={"User-Agent": "pokescout-student-project"})


class PokeAPIError(Exception):
    """Fejl, som værktøjerne oversætter til en forståelig besked til LLM'en."""


def _get(path_or_url: str) -> dict:
    """GET mod PokeAPI med cache på disken, så gentagne opslag er gratis og hurtige."""
    url = path_or_url if path_or_url.startswith("http") else f"{BASE_URL}/{path_or_url.lstrip('/')}"
    CACHE_DIR.mkdir(exist_ok=True)
    key = hashlib.sha1(url.encode()).hexdigest()
    cache_file = CACHE_DIR / f"{key}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    try:
        resp = _client.get(url)
    except httpx.HTTPError as exc:
        raise PokeAPIError(f"PokeAPI could not be reached ({type(exc).__name__}). Try again later.") from exc
    if resp.status_code == 404:
        raise PokeAPIError(f"PokeAPI has no entry at {url}.")
    if resp.status_code != 200:
        raise PokeAPIError(f"PokeAPI returned HTTP {resp.status_code}.")
    data = resp.json()
    cache_file.write_text(json.dumps(data), encoding="utf-8")
    return data


def _id_from_url(url: str) -> int:
    return int(url.rstrip("/").split("/")[-1])


# --- navne ------------------------------------------------------------------

def _all_species() -> dict[str, int]:
    """Alle arter (alle generationer) -> nationalt Pokédex-nummer."""
    data = _get("pokemon-species?limit=2000")
    return {s["name"]: _id_from_url(s["url"]) for s in data["results"]}


def _slug(text: str) -> str:
    t = text.strip().lower()
    t = t.replace("♀", "-f").replace("♂", "-m").replace("é", "e")
    t = re.sub(r"\bnidoran\s*(female|f)\b", "nidoran-f", t)
    t = re.sub(r"\bnidoran\s*(male|m)\b", "nidoran-m", t)
    t = t.replace("'", "").replace(".", "").replace("’", "")
    t = re.sub(r"\s+", "-", t)
    return t.strip("-")


def resolve_name(text: str) -> tuple[str, int, str | None]:
    """Gør spillerens tekst til et artsnavn. Returnerer (navn, id, rettelse eller None).

    Kaster PokeAPIError, hvis navnet ikke findes, eller hvis arten er fra Gen 4+.
    """
    species = _all_species()
    slug = _slug(text)
    correction = None
    if slug not in species:
        close = difflib.get_close_matches(slug, list(species), n=3, cutoff=0.75)
        if not close:
            raise PokeAPIError(f"'{text}' is not a known Pokémon name.")
        correction = f"interpreted '{text}' as '{close[0]}'"
        slug = close[0]
    pid = species[slug]
    if pid > GEN3_MAX_ID:
        raise PokeAPIError(
            f"{slug} (National Dex #{pid}) was introduced after Generation 3, so it does not exist in "
            f"Pokémon LeafGreen and cannot be caught or traded for there."
        )
    return slug, pid, correction


# --- Gen 3-rettelser ------------------------------------------------------

def _gen3_override(past_entries: list[dict], key: str) -> list | None:
    """Vælg den ældste `past_*`-post, der gælder i Gen 3.

    En post med generation X betyder "sådan var det til og med generation X".
    Den, der gælder for Gen 3, er derfor posten med det laveste X >= 3.
    """
    candidates = [p for p in past_entries if _GEN_NUMBER.get(p["generation"]["name"], 0) >= 3]
    if not candidates:
        return None
    return min(candidates, key=lambda p: _GEN_NUMBER[p["generation"]["name"]])[key]


def _gen3_types(poke: dict) -> list[str]:
    override = _gen3_override(poke.get("past_types", []), "types")
    entries = override if override is not None else poke["types"]
    return [t["type"]["name"] for t in sorted(entries, key=lambda t: t["slot"])]


def _gen3_stats(poke: dict) -> dict[str, int]:
    stats = {s["stat"]["name"]: s["base_stat"] for s in poke["stats"]}
    # past_stats indeholder kun de stats, der blev ændret; hver stat rettes for sig
    for stat_name in list(stats):
        relevant = [p for p in poke.get("past_stats", [])
                    if any(s["stat"]["name"] == stat_name for s in p["stats"])]
        override = _gen3_override(relevant, "stats")
        if override:
            for s in override:
                if s["stat"]["name"] == stat_name:
                    stats[stat_name] = s["base_stat"]
    return stats


def _gen3_abilities(poke: dict) -> list[str]:
    slots = {a["slot"]: a["ability"]["name"] for a in poke["abilities"] if not a["is_hidden"]}
    override = _gen3_override(poke.get("past_abilities", []), "abilities")
    for a in override or []:
        if a["is_hidden"]:
            continue
        if a["ability"] is None:
            slots.pop(a["slot"], None)  # pladsen fandtes ikke endnu
        else:
            slots[a["slot"]] = a["ability"]["name"]
    return [slots[k] for k in sorted(slots)]  # skjulte evner fandtes ikke i Gen 3


def _evolution_chain(species: dict) -> list[str]:
    chain = _get(species["evolution_chain"]["url"])["chain"]
    out: list[str] = []

    def walk(node: dict, how: str | None) -> None:
        name = node["species"]["name"]
        if _id_from_url(node["species"]["url"]) <= GEN3_MAX_ID:
            out.append(f"{name} ({how})" if how else name)
        for child in node["evolves_to"]:
            walk(child, _describe_evolution(child["evolution_details"]))

    walk(chain, None)
    return out


def _describe_evolution(details: list[dict]) -> str:
    if not details:
        return "evolves"
    d = details[0]
    trigger = d["trigger"]["name"]
    if trigger == "level-up":
        if d.get("min_level"):
            return f"level {d['min_level']}"
        if d.get("min_happiness"):
            return "level up with high friendship"
        return "level up (special condition)"
    if trigger == "use-item" and d.get("item"):
        return f"use {d['item']['name']}"
    if trigger == "trade":
        return f"trade holding {d['held_item']['name']}" if d.get("held_item") else "trade"
    return trigger


def _leafgreen_flavor_text(species: dict) -> str:
    for version in (VERSION, "firered"):
        for f in species["flavor_text_entries"]:
            if f["language"]["name"] == "en" and f["version"]["name"] == version:
                return " ".join(f["flavor_text"].split())
    return "No LeafGreen Pokédex entry available."


# --- offentlige funktioner (bruges af værktøjerne) ---------------------------

def get_pokemon(name: str) -> tuple[PokemonInfo, str | None]:
    slug, pid, correction = resolve_name(name)
    species = _get(f"pokemon-species/{pid}")
    poke = _get(f"pokemon/{pid}")  # id giver standardformen (fx deoxys-normal)
    info = PokemonInfo(
        id=pid,
        name=slug,
        types=_gen3_types(poke),
        base_stats=_gen3_stats(poke),
        abilities=_gen3_abilities(poke),
        capture_rate=species["capture_rate"],
        growth_rate=species["growth_rate"]["name"],
        evolution_chain=_evolution_chain(species),
        pokedex_entry=_leafgreen_flavor_text(species),
        source=f"PokeAPI /pokemon/{pid} + /pokemon-species/{pid} (corrected to Gen 3)",
    )
    return info, correction


def pretty_location(area: str) -> str:
    a = area.removeprefix("kanto-").removesuffix("-area")
    words = []
    for w in a.split("-"):
        words.append(w.upper() if re.fullmatch(r"b?\d+f", w) else w.capitalize())
    return " ".join(words)


_SKIP_METHODS = {"colosseum-bonus-disc-jpn"}  # bonus-disk fra Japan, ikke en del af det normale spil


def get_encounters(pid: int) -> list[Encounter]:
    """Steder i LeafGreen, grupperet efter (sted, metode)."""
    grouped: dict[tuple[str, str], Encounter] = {}
    for loc in _get(f"pokemon/{pid}/encounters"):
        for vd in loc["version_details"]:
            if vd["version"]["name"] != VERSION:
                continue
            for d in vd["encounter_details"]:
                method = d["method"]["name"]
                if method in _SKIP_METHODS:
                    continue
                key = (pretty_location(loc["location_area"]["name"]), method)
                if key not in grouped:
                    grouped[key] = Encounter(location=key[0], method=method, min_level=d["min_level"],
                                             max_level=d["max_level"], chance=0)
                e = grouped[key]
                e.min_level = min(e.min_level, d["min_level"])
                e.max_level = max(e.max_level, d["max_level"])
                e.chance = min(100, e.chance + d["chance"])
    return list(grouped.values())


def _gen3_move(move_url: str, level: int) -> Move:
    m = _get(move_url)
    mtype, power, accuracy = m["type"]["name"], m["power"], m["accuracy"]
    # past_values-posten for versionsgruppe V viser værdierne FØR V. Den ældste ændring efter Gen 3 gælder.
    later = [p for p in m.get("past_values", []) if p["version_group"]["name"] not in _GEN3_OR_OLDER_GROUPS]
    if later:
        p = min(later, key=lambda p: _id_from_url(p["version_group"]["url"]))
        mtype = p["type"]["name"] if p.get("type") else mtype
        power = p["power"] if p.get("power") is not None else power
        accuracy = p["accuracy"] if p.get("accuracy") is not None else accuracy
    return Move(name=m["name"], type=mtype, power=power, accuracy=accuracy,
                category=gen3.move_category(mtype, m["damage_class"]["name"]), level_learned=level)


def get_wild_moves(pid: int, level: int) -> list[Move]:
    """De (op til) 4 seneste level-up-angreb ved et givent level = hvad et vildt Pokémon kender."""
    poke = _get(f"pokemon/{pid}")
    learned = []
    for m in poke["moves"]:
        for vgd in m["version_group_details"]:
            if (vgd["version_group"]["name"] == VERSION_GROUP
                    and vgd["move_learn_method"]["name"] == "level-up"
                    and vgd["level_learned_at"] <= level):
                learned.append((vgd["level_learned_at"], m["move"]["url"]))
    learned.sort(key=lambda x: x[0])
    return [_gen3_move(url, lvl) for lvl, url in learned[-4:]]


def kanto_pokemon_of_type(type_name: str, limit: int = 8) -> list[str]:
    """Eksempler på Kanto-Pokémon (#1-151) med en given type, med Gen 3-typer."""
    data = _get(f"type/{type_name}")
    names = []
    for p in data["pokemon"]:
        pid = _id_from_url(p["pokemon"]["url"])
        if pid <= KANTO_MAX_ID:
            names.append(p["pokemon"]["name"])
    # sidste i listen er ofte de fuldt udviklede, som er bedst til at kæmpe; vis et udsnit fra begge ender
    if len(names) > limit:
        names = names[: limit // 2] + names[-(limit - limit // 2):]
    return names
