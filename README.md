# PokéScout: a Pokémon LeafGreen companion agent

PokéScout is an AI agent built with [PydanticAI](https://ai.pydantic.dev/). You keep it open next to **Pokémon LeafGreen**. When a wild Pokémon appears, you ask it things like:

> A wild Geodude appeared! What's my chance to catch it at 30% HP with a Great Ball, and what beats it?

The agent never answers Pokémon facts from the model's memory. Types, stats, capture rates and LeafGreen locations come from **PokeAPI**, corrected back to Generation 3. Catch probabilities and type matchups are **computed in plain Python** with the Gen 3 formula and type chart. A deterministic grounding check then verifies the final answer against what the tools returned.

Machine Learning mini project, Fall 2026, LLMs & AI Agents track. The design document is [`DESIGN.md`](DESIGN.md).

---

## 1. Project structure

| File | Role |
|---|---|
| `models.py` | Pydantic models for the tool data (`PokemonInfo`, `Encounter`, `Move`, `CatchResult`) and the structured agent output (`ScoutAnswer`). |
| `pokeapi.py` | **Data layer.** PokeAPI client with a disk cache, name resolution (typos, Gen 4+ rejection), Gen 3 corrections and LeafGreen encounters. No LLM. |
| `gen3.py` | **Deterministic game logic.** Gen 3 type chart (17 types, no Fairy) and the Gen 3 catch formula. No LLM, no network. |
| `agent.py` | The PydanticAI agent: instructions, 5 tools, tool budget, error handling and `check_grounding()`. |
| `logger.py` | Tool-call logging to `logs/tool_calls.jsonl`. |
| `main.py` | CLI: `python main.py "question"`, or interactive mode while you play. |
| `evaluate.py` | 13 fixed test cases with deterministic scoring. Writes `evaluation_results.md` and `use_cases.md`. |
| `tests/` | 31 pytest unit tests for the deterministic parts. |
| `DESIGN.md` | The hand-in design document (tools and LLM instructions). |
| `use_cases.md` | Generated: every test input and the agent's final output. |
| `evaluation_results.md` | Generated: the results table. |

## 2. Setup

Requires Python 3.10+.

```bash
# 1. clone and enter the repo
git clone <repo-url>
cd <repo-folder>

# 2. virtual environment
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux

# 3. dependencies
pip install -r requirements.txt
```

### API key

1. Get a free Google AI Studio key at <https://aistudio.google.com/apikey>.
2. Copy `.env.example` to `.env` and set `GOOGLE_API_KEY=...`.

The optional `MODEL` setting is a comma-separated list of PydanticAI model names. The first is the main model and the others are fallbacks, used when the free tier answers 503 "high demand". Any provider PydanticAI supports works, as long as you install its extra (e.g. `groq:llama-3.3-70b-versatile`). `MODEL=test` runs the agent offline with PydanticAI's `TestModel`, which only checks that everything is wired correctly.

PokeAPI needs no key. Responses are cached in `.cache/`, so the first lookup of a Pokémon takes about 1–3 seconds and later lookups are instant.

## 3. Running

```bash
# a single question
python main.py "A wild Geodude appeared! Can I catch it with a Great Ball at 30% HP, and what beats it?"

# interactive (keep it open while you play)
python main.py

# unit tests for the deterministic code (no API key needed)
python -m pytest

# full evaluation (writes evaluation_results.md and use_cases.md)
python evaluate.py
python evaluate.py 6 7      # only cases 6 and 7
```

Example questions:

- "Tell me about the Pikachu I just found in Viridian Forest."
- "Mewtwo is at 1 HP and paralysed, odds with an Ultra Ball?"
- "Where can I find Dratini?"
- "Brock's Onix is level 14, what should I use?"
- "Is a Net Ball good for Magikarp?"

The CLI prints the answer, its structured fields, every tool call (name, arguments, ok/error, duration) and the grounding result. Every tool call is also appended to `logs/tool_calls.jsonl`.

## 4. LLM and model choice

Google Gemini (free tier) through PydanticAI's `FallbackModel`, which is the same setup as my earlier Research Scout project. The task needs reliable tool calling and structured output, not deep reasoning, because all the hard facts and numbers come from tools. So a small, fast "flash-lite" model is enough. It also keeps latency low, which matters when you are in the middle of a battle.

## 5. Tools and data

| Tool | What it does |
|---|---|
| `lookup_pokemon(name)` | Gen 3 types, base stats, abilities, capture rate, evolution chain, LeafGreen Pokédex text |
| `find_in_leafgreen(name)` | LeafGreen locations, method (grass, surf, rods, gift, static), levels, encounter rate |
| `calculate_catch_chance(name, ball, hp_percent, status, level)` | Gen 3 catch formula, comparing balls, throws for 90% |
| `type_matchup(pokemon_or_types)` | Gen 3 weaknesses, resistances and immunities, plus STAB coverage |
| `suggest_counters(name, level)` | Likely moves at that level (FRLG learnset), safe counter types, example Kanto Pokémon |

**Why the Gen 3 corrections matter.** PokeAPI describes the current games. Without corrections the agent would say Clefairy is Fairy type, use Butterfree's Gen 6 stats, give Steel no resistance to Ghost/Dark, and list hidden abilities that didn't exist. `pokeapi.py` uses `past_types`, `past_stats`, `past_abilities` and the moves' `past_values`. `gen3.py` has its own hardcoded type chart.

## 6. Agent workflow

1. The player asks a question in the CLI.
2. The LLM reads the instructions, picks one or more tools and fills in the arguments (e.g. "asleep" → `status="sleep"`).
3. The tools fetch and correct the data, or compute results, and log each call. Errors come back as text, such as "lucario was introduced after Generation 3…".
4. The LLM writes a `ScoutAnswer`, which Pydantic validates.
5. `check_grounding()` compares every structured field with what the tools returned in this run.
6. The CLI prints the answer, the tool calls and the grounding status.

See [`DESIGN.md`](DESIGN.md) for the diagram, the LLM-vs-code responsibility table and the full instructions.

## 7. Evaluation

`evaluate.py` runs 13 fixed cases. Each case is scored with up to 10 deterministic checks (no LLM-as-judge):

| Check | Meaning |
|---|---|
| `used_tool` | At least one tool was called (n/a for off-topic questions) |
| `found_expected` | `found` matches the expected outcome |
| `right_pokemon` | The correct species, including after a typo |
| `right_tools` | The tools the question needs were actually called (from the log) |
| `types_correct` | The Gen 3 types, e.g. Clefairy = Normal |
| `catch_correct` | The catch % equals an independent recomputation with PokeAPI + `gen3.py` |
| `weak_covered` | The expected weaknesses are all listed |
| `no_invented_facts` | No Fairy type, and no locations claimed for a Pokémon that isn't in LeafGreen |
| `grounded` | `check_grounding()` passed |
| `answer_useful` | The answer is at least 100 characters (quality is judged by hand) |

The cases cover normal use and failure modes: basic info, catch odds with ball/HP/status, a fishing-only location, dual-type matchups, gym-leader counters, the **Clefairy Gen 3 type trap**, a **FireRed exclusive** (Ekans), a **typo**, a **Gen 4 Pokémon**, a **3/255 legendary**, the **Net Ball type condition**, an **off-topic question**, and a **multi-part** question.

### Results

See [`evaluation_results.md`](evaluation_results.md) for the table, and [`use_cases.md`](use_cases.md) for each input with the agent's full output.

## 8. Reflection

- **What the LLM is trusted with:** only understanding the question and phrasing the answer. Every fact and number is produced by code and then re-checked by code.
- **Known limitations:**
  - The catch formula uses HP as a percentage, so the game's integer rounding is ignored. The result can differ from the real game by a fraction of a percent.
  - The Safari Zone's bait/rock mechanics are not modelled.
  - Counter examples are Kanto Pokémon of the right type. The agent does not check whether you own them, which is deliberate: the project has no team awareness.
  - PokeAPI's encounter data for FRLG includes a few odd entries, such as a Japanese bonus disc, which are filtered out.
- **With more time:**
  - an optional saved team, so the agent can say which of *your* Pokémon to send out;
  - damage calculations;
  - trainer and gym-leader rosters as an extra tool.

## 9. Contributions

Individual project.

## 10. Video demonstration

*(link to be added)*
