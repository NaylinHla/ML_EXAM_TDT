# PokéScout: agent design

*Machine Learning mini project, Fall 2026, LLMs & AI Agents track.*

**Repository:** <https://github.com/NaylinHla/ML_EXAM_TDT>

## 1. Problem

When you play **Pokémon LeafGreen** (Generation 3, GBA) and a wild Pokémon appears, you usually want quick answers to a few questions:

- What is it?
- Is it worth catching, and with which ball?
- Where else can I find it?
- What beats it?

Asking a chatbot is unreliable for this. LLMs mix up game generations: Clefairy is listed as Fairy type even though the Fairy type didn't exist until Gen 6. They also invent capture odds and give locations from other games. PokéScout is an agent that answers these questions **only from retrieved data and deterministic calculations**, and it checks its own answer before showing it.

The task is bounded on purpose. The agent covers one game (LeafGreen), one generation (Pokémon #1–386) and four kinds of question: info, catching, location and matchups.

## 2. Architecture

```
player question
      │
      ▼
┌───────────────────────── PydanticAI agent (Gemini, fallback chain) ─────────────────────────┐
│ LLM: understands the question, picks tools + arguments, writes the answer in ScoutAnswer     │
│                                                                                              │
│  lookup_pokemon   find_in_leafgreen   calculate_catch_chance   type_matchup   suggest_counters│
└──────┬────────────────┬──────────────────────┬───────────────────────┬──────────────┬────────┘
       │                │                      │                       │              │
       ▼                ▼                      ▼                       ▼              ▼
  pokeapi.py: PokeAPI + disk cache + Gen 3 corrections      gen3.py: type chart + catch formula
       │                                                    (pure Python, unit-tested)
       ▼
  logger.py: every call → logs/tool_calls.jsonl
      │
      ▼
check_grounding(): deterministic validation of the structured answer against the tool outputs
```

| Responsibility | LLM | Deterministic code |
|---|---|---|
| Understand the question ("red HP", "asleep", "Brock's Onix lv 14") | ✔ | |
| Choose tools and arguments | ✔ | |
| Resolve names (typos, "Mr. Mime", Gen 4+ rejection) | | ✔ `pokeapi.resolve_name` |
| Types, stats, abilities, capture rate, Pokédex text (corrected to Gen 3) | | ✔ `pokeapi.get_pokemon` |
| LeafGreen locations and level ranges | | ✔ `pokeapi.get_encounters` |
| Type effectiveness (Gen 3 chart, no Fairy) | | ✔ `gen3.py` |
| Catch probability (Gen 3 formula) | | ✔ `gen3.catch_probability` |
| Writing the helpful explanation | ✔ | |
| Checking the answer matches the data | | ✔ `check_grounding` |

**External data:** [PokeAPI](https://pokeapi.co) (free, no key). PokeAPI always describes the *latest* generation, so `pokeapi.py` rolls the data back to Gen 3 using `past_types`, `past_stats`, `past_abilities` and the moves' `past_values`. It uses only `version = leafgreen` / `version_group = firered-leafgreen` data. Responses are cached on disk in `.cache/`.

## 3. Tools

All tools take simple typed arguments. PydanticAI turns their docstrings into the tool schema the LLM sees. Every tool returns plain text with a `source:` line. Errors are returned as `ERROR: …` text instead of being raised, so the LLM can react to them. Examples are an unknown name, a Gen 4+ Pokémon, an unknown ball, the Fairy type, or PokeAPI being down.

| Tool | Arguments | Returns |
|---|---|---|
| `lookup_pokemon` | `name` | Gen 3 types, base stats, abilities, capture rate, growth rate, evolution chain, LeafGreen Pokédex entry |
| `find_in_leafgreen` | `name` | Every LeafGreen location with method (grass, surf, rods, gift, static), level range and encounter rate. If there are none, an explicit message (e.g. FireRed exclusives) |
| `calculate_catch_chance` | `name, ball, hp_percent, status, level` | Catch % per throw for the requested ball plus Poké/Great/Ultra (and Net/Nest when relevant), and the number of throws for 90% overall |
| `type_matchup` | `pokemon_or_types` | 4x / 2x / ½ / ¼ / 0x attacking types (Gen 3 chart) plus its own STAB coverage |
| `suggest_counters` | `name, level` | Weaknesses; the moves it likely knows at that level (FRLG level-up learnset, Gen 3 move types); "safe" counter types that hit it super-effectively and don't take super-effective damage from its moves; example Kanto Pokémon |

**Catch formula (Gen 3):** `a = (3·M − 2·H)/(3·M) · rate · ball · status`. If `a ≥ 255` the catch is guaranteed. Otherwise `b = 1048560 / √√(16711680 / a)` and `P = (b / 65536)^4` (four shake checks). The ball multipliers are Poké 1, Great 1.5, Ultra 2, Safari 1.5, Net 3 vs Water/Bug, Nest `(40 − lvl)/10`, and Master always catches. The status multipliers are sleep/freeze ×2 and paralysis/poison/burn ×1.5.

## 4. Instructions given to the LLM

The full text is `INSTRUCTIONS` in `agent.py`. In summary:

1. **Always use the tools.** Never state types, stats, capture rate, locations, moves, odds or matchups from memory. The prompt includes a mapping from question type to tool, and the agent calls several tools for multi-part questions.
2. **It is Generation 3.** The Fairy type does not exist, physical/special depends on the move's type, and the tool data is already corrected.
3. **Turn catch phrasing into arguments.** "Red HP" ≈ 10%, "half" = 50%, "1 HP" = 1%. Anything not stated takes the defaults (full HP, no status, Poké Ball), and the defaults used are stated in `notes`.
4. **Copy names, types, numbers and locations exactly** from the tool output.
5. **`found=false`** for Pokémon that don't exist in Gen 3 and for off-topic questions, with the data fields left empty. A Pokémon that exists but isn't wild in LeafGreen is still `found=true`, and the answer says so.
6. Mention typo corrections. Give 3–8 practical sentences and at most 6 tool calls (the code enforces a hard limit of 8).

The output is forced into a Pydantic model, `ScoutAnswer`, with these fields: `found, pokemon, types, capture_rate, catch_probability, best_ball_advice, locations, weak_to, resists, counter_suggestions, answer, sources, notes`. If the output doesn't validate, PydanticAI asks the model to retry (`retries=2`).

## 5. Deterministic validation, failure handling and logging

**`check_grounding()`** runs after every run. It never uses the LLM. It checks that:

- the Pokémon was actually returned by a tool;
- the types are the same as the tool's Gen 3 types;
- the capture rate is identical;
- the catch % is one of the percentages computed in this run (±0.05);
- every `weak_to` / `resists` entry holds under the Gen 3 chart;
- every location appears in the `find_in_leafgreen` output ("Route 1" does not match "Route 12");
- the Fairy type is not mentioned in the structured fields;
- `found=false` answers carry no data.

The result is printed in the CLI and scored in the evaluation.

**Failure handling:**

- Typos are fixed with `difflib`, and the agent is told about the correction.
- Gen 4+ Pokémon, unknown names, unknown balls or statuses, and the Fairy type all return explicit errors the LLM can explain.
- Network/HTTP errors are turned into a readable message.
- There is a tool-call budget.
- The free-tier Gemini 503 errors are handled by a `FallbackModel` chain.
- The CLI catches exceptions so a crash doesn't interrupt a play session.

**Logging:** `logger.py` appends one JSON line per tool call to `logs/tool_calls.jsonl`, with these fields: `run_id`, `timestamp`, `tool`, `args`, `ok`, `duration_ms`, `result_preview`. The CLI also prints the calls after each answer.

## 6. Evaluation

`evaluate.py` runs **13 fixed test cases** and applies up to 10 deterministic checks to each:

- `used_tool`
- `found_expected`
- `right_pokemon`
- `right_tools`
- `types_correct`
- `catch_correct`: the expected percentage is recomputed independently from PokeAPI + `gen3.py`
- `weak_covered`
- `no_invented_facts`
- `grounded`
- `answer_useful`

The cases cover the normal tasks (info, catch odds, locations, matchups, counters) and the traps:

- Clefairy's Gen 3 Normal type
- Ekans as a FireRed exclusive
- a typo
- a Gen 4 Pokémon
- a near-uncatchable legendary
- a type-dependent ball
- an off-topic question
- a multi-part question

The unit tests in `tests/` (31 tests) cover the type chart, the catch formula, name resolution and the Gen 3 data corrections. The results are in `evaluation_results.md`, and every input/output pair is in `use_cases.md`.
