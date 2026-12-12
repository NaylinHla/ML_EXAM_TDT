"""PokéScout: en PydanticAI-agent, man har åben ved siden af Pokémon LeafGreen.

Hvem gør hvad:
  * LLM   -> forstår spillerens spørgsmål, vælger værktøjer og argumenter
             (bold, HP, status, level) og skriver et forståeligt svar.
  * kode  -> henter data fra PokeAPI, retter dem til Gen 3, regner typeeffektivitet
             og fangstchancer ud, logger hvert værktøjskald og tjekker bagefter,
             at svaret stemmer med værktøjernes output (check_grounding).
"""

import os
import re
import time
import uuid
from dataclasses import dataclass, field

from dotenv import load_dotenv
from pydantic_ai import Agent, RunContext
from pydantic_ai.models import infer_model
from pydantic_ai.models.fallback import FallbackModel

import gen3
import pokeapi
from logger import ToolCall, log_tool_call
from models import CatchResult, Encounter, PokemonInfo, ScoutAnswer

load_dotenv()
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

# Kommasepareret liste: den første model bruges, resten er reserver (gratis Gemini svarer tit 503).
MODEL = os.getenv("MODEL", "google:gemini-3.5-flash-lite,google:gemini-3.1-flash-lite,google:gemini-3.8-flash")
MAX_TOOL_CALLS = 8


def build_model():
    names = [n.strip() for n in MODEL.split(",") if n.strip()]
    models = [infer_model(name) for name in names]
    return models[0] if len(models) == 1 else FallbackModel(*models)


INSTRUCTIONS = """You are PokéScout, a companion for a player who is playing Pokémon LeafGreen
(Generation 3, Game Boy Advance). The player usually just ran into a wild Pokémon
and wants to know what it is, whether and how to catch it, where to find it, or how to beat it.

Rules:
1. Always use the tools. Never state Pokémon facts (types, stats, capture rate,
   locations, moves, catch chances, matchups) from your own memory.
   - "what is it / tell me about it"       -> lookup_pokemon
   - "where can I find / catch it in the game" -> find_in_leafgreen
   - "can I catch it / which ball / odds"  -> calculate_catch_chance
   - "what is it weak to / what beats it"  -> type_matchup and/or suggest_counters
   Call several tools when the question has several parts.
2. This is GENERATION 3. The Fairy type does not exist; never mention it as a type
   or a weakness. Physical/special is decided by the move's type. Trust the tools,
   they are already corrected to Gen 3 (e.g. Clefairy is pure Normal type).
3. For catch questions, pass the ball, HP percent, status and level the player
   mentions. "Red HP"/"almost fainted" means about 10% HP, "half HP" means 50%,
   "1 HP" means 1%. If something is not stated, use the defaults
   (full HP, no status, Poké Ball) and say so in `notes`.
4. Copy names, types, capture rate, locations and percentages EXACTLY from the tool output.
   `pokemon` must be the lower-case species name the tools returned.
   `weak_to` and `resists` must come from the type_matchup/suggest_counters output.
5. If a tool says the Pokémon does not exist, is from a later generation, or
   cannot be found in the wild in LeafGreen, say that clearly. Set found=false when
   the Pokémon does not exist in Generation 3 or the question is not about Pokémon
   LeafGreen; then leave the data fields empty and explain in `notes`.
   A Pokémon that exists in Gen 3 but is not wild in LeafGreen is still found=true.
6. If a name was auto-corrected (typo), mention the correction in `notes`.
7. Keep `answer` practical for someone holding a Game Boy: 3-8 sentences,
   concrete advice (which ball, what to lower its HP with, which type to use).
8. List the tools you used in `sources`. Use at most 6 tool calls.
"""


@dataclass
class Session:
    """Følger med gennem kørslen: hvad værktøjerne faktisk sendte tilbage + logbog."""

    run_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    calls: list[ToolCall] = field(default_factory=list)
    pokemon_seen: dict[str, PokemonInfo] = field(default_factory=dict)
    encounters: dict[str, list[Encounter]] = field(default_factory=dict)
    catches: list[CatchResult] = field(default_factory=list)
    matchups_shown: dict[str, dict[str, list[str]]] = field(default_factory=dict)

    @property
    def tool_calls(self) -> int:
        return len(self.calls)


agent = Agent(
    build_model(),
    deps_type=Session,
    output_type=ScoutAnswer,
    instructions=INSTRUCTIONS,
    retries=2,
)


def _execute(ctx: RunContext[Session], tool: str, args: dict, fn) -> str:
    """Kører et værktøj: budget, fejlhåndtering og logning ét sted."""
    started = time.perf_counter()
    if ctx.deps.tool_calls >= MAX_TOOL_CALLS:
        result, ok = "ERROR: tool budget exhausted. Answer with the data you already have.", False
    else:
        try:
            result, ok = fn(), True
        except (pokeapi.PokeAPIError, ValueError) as exc:
            # fejlen sendes tilbage som tekst, så LLM'en kan reagere på den i stedet for at crashe
            result, ok = f"ERROR: {exc}", False
    ctx.deps.calls.append(log_tool_call(ctx.deps.run_id, tool, args, ok, started, result))
    return result


def _load(ctx: RunContext[Session], name: str) -> tuple[PokemonInfo, str]:
    info, correction = pokeapi.get_pokemon(name)
    ctx.deps.pokemon_seen[info.name] = info
    note = f"(note: {correction})\n" if correction else ""
    return info, note


@agent.tool
def lookup_pokemon(ctx: RunContext[Session], name: str) -> str:
    """Look up a Pokémon as it is in Generation 3 / LeafGreen: types, base stats,
    abilities, capture rate, evolution chain and the LeafGreen Pokédex entry.

    Args:
        name: The Pokémon's name as the player wrote it (typos are tolerated).
    """
    def run() -> str:
        info, note = _load(ctx, name)
        stats = ", ".join(f"{k}={v}" for k, v in info.base_stats.items())
        return (
            f"{note}name: {info.name} (National Dex #{info.id})\n"
            f"types (Gen 3): {' / '.join(info.types)}\n"
            f"base stats: {stats} (total {sum(info.base_stats.values())})\n"
            f"abilities (Gen 3): {', '.join(info.abilities)}\n"
            f"capture_rate: {info.capture_rate} (255 = easiest, 3 = hardest)\n"
            f"growth rate: {info.growth_rate}\n"
            f"evolution chain: {' -> '.join(info.evolution_chain)}\n"
            f"LeafGreen Pokédex: {info.pokedex_entry}\n"
            f"source: {info.source}"
        )
    return _execute(ctx, "lookup_pokemon", {"name": name}, run)


_METHOD_TEXT = {
    "walk": "walking in grass/caves", "surf": "surfing", "old-rod": "Old Rod", "good-rod": "Good Rod",
    "super-rod": "Super Rod", "rock-smash": "Rock Smash", "gift": "gift (received from an NPC)",
    "static": "one-time static encounter", "pokeflute": "wake it with the Poké Flute (one-time)",
}
_ONE_TIME = {"gift", "static", "pokeflute"}


@agent.tool
def find_in_leafgreen(ctx: RunContext[Session], name: str) -> str:
    """Find where a Pokémon can be encountered in Pokémon LeafGreen, with method,
    level range and encounter chance. Says so if it cannot be found in LeafGreen
    (e.g. FireRed exclusives, evolution-only or trade-only Pokémon).

    Args:
        name: The Pokémon's name.
    """
    def run() -> str:
        info, note = _load(ctx, name)
        enc = pokeapi.get_encounters(info.id)
        ctx.deps.encounters[info.name] = enc
        if not enc:
            return (
                f"{note}{info.name} has NO wild/gift/static encounter in LeafGreen according to PokeAPI. "
                f"It may be a FireRed exclusive (trade needed), only obtainable by evolution "
                f"(evolution chain: {' -> '.join(info.evolution_chain)}), or not obtainable in this game."
            )
        lines = [f"{note}{info.name} in LeafGreen ({len(enc)} location/method combinations):"]
        for e in sorted(enc, key=lambda e: (e.min_level, e.location)):
            lv = f"lv {e.min_level}" if e.min_level == e.max_level else f"lv {e.min_level}-{e.max_level}"
            rate = "" if e.method in _ONE_TIME else f", {e.chance}% encounter rate"
            lines.append(f"- {e.location}: {_METHOD_TEXT.get(e.method, e.method)}, {lv}{rate}")
        lines.append(f"source: PokeAPI /pokemon/{info.id}/encounters (version=leafgreen)")
        return "\n".join(lines)
    return _execute(ctx, "find_in_leafgreen", {"name": name}, run)


@agent.tool
def calculate_catch_chance(
    ctx: RunContext[Session],
    name: str,
    ball: str = "poke",
    hp_percent: float = 100.0,
    status: str = "none",
    level: int | None = None,
) -> str:
    """Calculate the chance to catch a wild Pokémon with ONE throw, using the
    Generation 3 catch formula. Also compares the other common balls.

    Args:
        name: The Pokémon's name.
        ball: poke, great, ultra, safari, net, nest, premier, luxury or master.
        hp_percent: The wild Pokémon's remaining HP in percent (1-100). Default full HP.
        status: none, sleep, freeze, paralysis, poison or burn.
        level: The wild Pokémon's level (only matters for the Nest Ball).
    """
    def run() -> str:
        info, note = _load(ctx, name)
        requested = gen3.normalise_ball(ball)
        st = gen3.normalise_status(status)
        balls = [requested] + [b for b in ("poke", "great", "ultra") if b != requested]
        if ("water" in info.types or "bug" in info.types) and "net" not in balls:
            balls.append("net")
        if level is not None and level < 30 and "nest" not in balls:
            balls.append("nest")
        lines = [f"{note}{info.name}: capture_rate {info.capture_rate}, HP {hp_percent:g}%, status {st}"
                 + (f", level {level}" if level else "")]
        for b in balls:
            p = gen3.catch_probability(info.capture_rate, hp_percent, st, b, info.types, level)
            result = CatchResult(pokemon=info.name, capture_rate=info.capture_rate, ball=b, hp_percent=hp_percent,
                                 status=st, probability_percent=round(p * 100, 1),
                                 balls_for_90_percent=gen3.balls_needed(p))
            ctx.deps.catches.append(result)
            tag = " (requested)" if b == requested else ""
            lines.append(f"- {b} ball{tag}: {result.probability_percent}% per throw; "
                         f"~{result.balls_for_90_percent} throws for 90% overall")
        lines.append("Tips: sleep/freeze x2, paralysis/poison/burn x1.5; lower HP raises the chance. "
                     "Formula: Gen 3 catch formula (computed in gen3.py).")
        return "\n".join(lines)
    args = {"name": name, "ball": ball, "hp_percent": hp_percent, "status": status, "level": level}
    return _execute(ctx, "calculate_catch_chance", args, run)


def _profile_text(types: list[str]) -> str:
    p = gen3.defensive_profile(types)
    return (
        f"takes 4x from: {', '.join(p['4x']) or '-'}\n"
        f"takes 2x from: {', '.join(p['2x']) or '-'}\n"
        f"takes 0.5x from: {', '.join(p['0.5x']) or '-'}\n"
        f"takes 0.25x from: {', '.join(p['0.25x']) or '-'}\n"
        f"immune (0x) to: {', '.join(p['0x']) or '-'}"
    )


@agent.tool
def type_matchup(ctx: RunContext[Session], pokemon_or_types: str) -> str:
    """Defensive type matchup using the Generation 3 type chart: which attacking
    types are super effective, resisted, or have no effect.

    Args:
        pokemon_or_types: A Pokémon name ("geodude") or one/two types ("rock/ground").
    """
    def run() -> str:
        tokens = [t for t in re.split(r"[/,\s]+", pokemon_or_types.lower()) if t]
        if tokens and all(t in gen3.TYPE_CHART or t == "fairy" for t in tokens):
            types, label, note = gen3.validate_types(tokens), "/".join(tokens), ""
        else:
            info, note = _load(ctx, pokemon_or_types)
            types, label = info.types, info.name
        ctx.deps.matchups_shown[label] = gen3.defensive_profile(types)
        offence = [f"  {t} attacks are super effective against: "
                   f"{', '.join(gen3.offensive_coverage(t)['super_effective_against']) or '-'}" for t in types]
        return (f"{note}{label} ({' / '.join(types)}) - Gen 3 type chart\n{_profile_text(types)}\n"
                f"Its own STAB coverage:\n" + "\n".join(offence) + "\nsource: Gen 3 type chart (gen3.py)")
    return _execute(ctx, "type_matchup", {"pokemon_or_types": pokemon_or_types}, run)


@agent.tool
def suggest_counters(ctx: RunContext[Session], name: str, level: int | None = None) -> str:
    """Suggest how to beat a Pokémon: its weaknesses, the moves it likely knows at
    the given level (FireRed/LeafGreen level-up learnset), the types that resist those
    moves, and example Kanto Pokémon of the best counter types.

    Args:
        name: The opposing Pokémon's name.
        level: Its level, if known (used to list the moves it probably knows).
    """
    def run() -> str:
        info, note = _load(ctx, name)
        ctx.deps.matchups_shown[info.name] = gen3.defensive_profile(info.types)
        weak = gen3.weaknesses(info.types)
        lines = [f"{note}{info.name} ({' / '.join(info.types)})", _profile_text(info.types)]

        attack_types = set(info.types)
        if level:
            moves = pokeapi.get_wild_moves(info.id, level)
            lines.append(f"Likely moves at lv {level} (FireRed/LeafGreen level-up):")
            for m in moves:
                lines.append(f"  - {m.name}: {m.type}, {m.category}, power {m.power or '-'}, "
                             f"accuracy {m.accuracy or '-'}")
                if m.category != "status":
                    attack_types.add(m.type)

        # en god modspiller rammer super effektivt OG tager højst 1x fra modstanderens angreb
        safe = []
        for t in weak:
            worst = max(gen3.effectiveness(a, [t]) for a in attack_types)
            if worst <= 1.0:
                safe.append(t)
        lines.append(f"Recommended attacking types: {', '.join(weak) or 'none (no weaknesses)'}")
        lines.append(f"Safest counter types (super effective and not hit super effectively by "
                     f"{', '.join(sorted(attack_types))}): {', '.join(safe) or '-'}")
        for t in (safe or weak)[:3]:
            lines.append(f"  Kanto {t}-types: {', '.join(pokeapi.kanto_pokemon_of_type(t))}")
        lines.append("source: Gen 3 type chart (gen3.py) + PokeAPI learnset/type lists")
        return "\n".join(lines)
    return _execute(ctx, "suggest_counters", {"name": name, "level": level}, run)


# --- deterministisk efterkontrol ------------------------------------------

@dataclass
class AgentRun:
    answer: ScoutAnswer
    session: Session
    grounded: bool
    grounding_note: str


def _norm(text: str) -> str:
    """Små bogstaver; tegnsætning og mellemrum bliver til ét mellemrum, så ordgrænser bevares."""
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _location_ok(claim: str, known: list[str]) -> bool:
    """'Route 4 (walking)' matcher 'Route 4', men 'Route 1' matcher ikke 'Route 12'.
    'Victory Road' matcher 'Victory Road 2 1F' (mellemrummet før tallet bevares)."""
    c = _norm(claim)
    for k in map(_norm, known):
        if re.match(re.escape(k) + r"(?!\d)", c) or re.match(re.escape(c) + r"(?!\d)", k):
            return True
    return False


def check_grounding(ans: ScoutAnswer, session: Session) -> tuple[bool, str]:
    """Fast tjek mod hallucinationer: alt i de strukturerede felter skal komme fra værktøjerne."""
    if not ans.found:
        if ans.types or ans.capture_rate is not None or ans.catch_probability is not None or ans.locations:
            return False, "found=false but data fields were filled in."
        return True, "Nothing claimed (found=false)."
    if session.tool_calls == 0:
        return False, "Answered without calling any tool."
    problems = []
    name = pokeapi._slug(ans.pokemon or "")
    info = session.pokemon_seen.get(name)
    if info is None:
        return False, f"Pokémon '{ans.pokemon}' was never returned by a tool."

    claimed = [ans.types, ans.weak_to, ans.resists, ans.counter_suggestions]
    if any("fairy" in (x.lower() for x in field_) for field_ in claimed):
        problems.append("mentions the Fairy type, which does not exist in Gen 3")
    if ans.types and sorted(t.lower() for t in ans.types) != sorted(info.types):
        problems.append(f"types {ans.types} != tool types {info.types}")
    if ans.capture_rate is not None and ans.capture_rate != info.capture_rate:
        problems.append(f"capture rate {ans.capture_rate} != {info.capture_rate}")
    if ans.catch_probability is not None:
        computed = [c.probability_percent for c in session.catches if c.pokemon == info.name]
        if not any(abs(ans.catch_probability - p) <= 0.05 for p in computed):
            problems.append(f"catch probability {ans.catch_probability}% not among computed {computed}")
    weak = set(gen3.weaknesses(info.types))
    if bad := [t for t in ans.weak_to if t.lower() not in weak]:
        problems.append(f"{bad} are not weaknesses of {'/'.join(info.types)}")
    resist = set(gen3.resistances(info.types))
    if bad := [t for t in ans.resists if t.lower() not in resist]:
        problems.append(f"{bad} are not resisted by {'/'.join(info.types)}")
    if ans.locations:
        known = [e.location for e in session.encounters.get(info.name, [])]
        if bad := [loc for loc in ans.locations if not _location_ok(loc, known)]:
            problems.append(f"locations {bad} not in find_in_leafgreen output")
    if problems:
        return False, "; ".join(problems)
    return True, "Pokémon, types, numbers, matchups and locations all match the tool output."


def run(request: str) -> AgentRun:
    """Kører agenten på ét spørgsmål fra spilleren."""
    session = Session()
    result = agent.run_sync(request, deps=session)
    grounded, note = check_grounding(result.output, session)
    return AgentRun(result.output, session, grounded, note)
