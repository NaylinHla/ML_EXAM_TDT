"""Pydantic-modeller for data fra værktøjerne og agentens strukturerede svar."""

from pydantic import BaseModel, Field


class PokemonInfo(BaseModel):
    """Et Pokémon, som det ser ud i Generation 3 (FireRed/LeafGreen)."""

    id: int
    name: str
    types: list[str]
    base_stats: dict[str, int]
    abilities: list[str]
    capture_rate: int
    growth_rate: str
    evolution_chain: list[str]
    pokedex_entry: str
    source: str


class Encounter(BaseModel):
    """Ét sted i LeafGreen, hvor Pokémonet kan findes."""

    location: str
    method: str
    min_level: int
    max_level: int
    chance: int


class Move(BaseModel):
    name: str
    type: str
    power: int | None
    accuracy: int | None
    category: str  # i Gen 3 afgøres fysisk/speciel af typen, ikke af angrebet
    level_learned: int


class CatchResult(BaseModel):
    pokemon: str
    capture_rate: int
    ball: str
    hp_percent: float
    status: str
    probability_percent: float
    balls_for_90_percent: int | None


class ScoutAnswer(BaseModel):
    """Det endelige svar til spilleren. Alle tal og typer skal komme fra værktøjerne."""

    found: bool = Field(
        description="True if the question was about a Pokémon that exists in Generation 3 and "
        "the tools returned data for it. False for unknown/later-generation Pokémon or off-topic questions."
    )
    pokemon: str | None = Field(
        default=None, description="Lower-case species name exactly as the tools returned it, e.g. 'geodude'."
    )
    types: list[str] = Field(default_factory=list, description="Gen 3 types copied from the tool output.")
    capture_rate: int | None = Field(default=None, description="Base capture rate (0-255) copied from the tool output.")
    catch_probability: float | None = Field(
        default=None,
        description="Catch probability in percent copied EXACTLY from calculate_catch_chance, if it was called.",
    )
    best_ball_advice: str | None = Field(default=None, description="Short advice on how to catch it, if relevant.")
    locations: list[str] = Field(
        default_factory=list, description="LeafGreen locations copied from find_in_leafgreen, if called."
    )
    weak_to: list[str] = Field(default_factory=list, description="Attacking types that are super effective (Gen 3 chart).")
    resists: list[str] = Field(
        default_factory=list, description="Attacking types it resists or is immune to (Gen 3 chart)."
    )
    counter_suggestions: list[str] = Field(
        default_factory=list, description="Suggested counter Pokémon or types, taken from suggest_counters."
    )
    answer: str = Field(description="A helpful answer to the player in 3-8 sentences, grounded in the tool output.")
    sources: list[str] = Field(default_factory=list, description="Which tools/data sources the answer is based on.")
    notes: str | None = Field(
        default=None, description="Assumptions (e.g. full HP, Poké Ball), caveats, or why nothing was found."
    )
