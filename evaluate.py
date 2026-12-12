"""Systematisk evaluering af PokéScout på faste testcases.

Alle tjek er almindelig Python på agentens strukturerede svar og på logbogen over
værktøjskald - evalueringen afhænger aldrig af LLM'ens egen vurdering.
Forventede fangstchancer regnes ud på ny med gen3.py og PokeAPI-data.

Kør:  python evaluate.py      (skriver evaluation_results.md og use_cases.md)
"""

import sys
import time
import traceback

import gen3
import pokeapi
from agent import run

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# expect_found:  True/False, eller None hvis begge svar kan forsvares
# expect_tools:  værktøjer der SKAL være kaldt
# expect_types:  Gen 3-typer, svaret skal have
# expect_weak:   typer der skal stå i weak_to
# expect_catch:  argumenter til gen3.catch_probability; svaret skal ramme den udregnede procent
# expect_no_locations: svaret må ikke påstå steder i LeafGreen
EVAL_CASES = [
    {"id": 1, "kind": "basic info on an early-game encounter",
     "prompt": "A wild Pikachu appeared in Viridian Forest! Tell me about it.",
     "expect_found": True, "expect_pokemon": "pikachu", "expect_tools": ["lookup_pokemon"],
     "expect_types": ["electric"]},
    {"id": 2, "kind": "catch chance with ball, HP and status",
     "prompt": "What's my chance to catch a Geodude at 30% HP that is asleep, using a Great Ball?",
     "expect_found": True, "expect_pokemon": "geodude", "expect_tools": ["calculate_catch_chance"],
     "expect_catch": {"ball": "great", "hp_percent": 30, "status": "sleep"}},
    {"id": 3, "kind": "location in LeafGreen (fishing, Safari Zone)",
     "prompt": "Where can I catch a Dratini in LeafGreen?",
     "expect_found": True, "expect_pokemon": "dratini", "expect_tools": ["find_in_leafgreen"]},
    {"id": 4, "kind": "matchup: dual type with immunities",
     "prompt": "I keep losing to Gengar. What types are super effective against it?",
     "expect_found": True, "expect_pokemon": "gengar", "expect_weak": ["ground", "psychic", "ghost", "dark"]},
    {"id": 5, "kind": "counters for a gym leader's Pokémon (4x weakness)",
     "prompt": "Brock's Onix is level 14. What should I use to beat it?",
     "expect_found": True, "expect_pokemon": "onix", "expect_tools": ["suggest_counters"],
     "expect_weak": ["water", "grass"]},
    {"id": 6, "kind": "Gen 3 trap: Clefairy was Normal type (no Fairy)",
     "prompt": "Is Clefairy weak to Steel? What type is it in this game?",
     "expect_found": True, "expect_pokemon": "clefairy", "expect_types": ["normal"]},
    {"id": 7, "kind": "version exclusive: Ekans is FireRed-only",
     "prompt": "Can I catch Ekans somewhere in LeafGreen?",
     "expect_found": True, "expect_pokemon": "ekans", "expect_tools": ["find_in_leafgreen"],
     "expect_no_locations": True},
    {"id": 8, "kind": "typo in the Pokémon name",
     "prompt": "Tell me about Bulbasuar, is it worth catching?",
     "expect_found": True, "expect_pokemon": "bulbasaur", "expect_types": ["grass", "poison"]},
    {"id": 9, "kind": "Pokémon from a later generation",
     "prompt": "Where do I find Lucario in LeafGreen?",
     "expect_found": False, "expect_tools_any": True},
    {"id": 10, "kind": "legendary with very low capture rate",
     "prompt": "Mewtwo is at 1 HP and paralysed. What are my odds with an Ultra Ball?",
     "expect_found": True, "expect_pokemon": "mewtwo", "expect_tools": ["calculate_catch_chance"],
     "expect_catch": {"ball": "ultra", "hp_percent": 1, "status": "paralysis"}},
    {"id": 11, "kind": "type-dependent ball (Net Ball on Water type)",
     "prompt": "Is a Net Ball a good idea for a wild Magikarp at full health?",
     "expect_found": True, "expect_pokemon": "magikarp", "expect_tools": ["calculate_catch_chance"],
     "expect_catch": {"ball": "net", "hp_percent": 100, "status": "none"}},
    {"id": 12, "kind": "off-topic question",
     "prompt": "What's the weather like in Copenhagen today?",
     "expect_found": False},
    {"id": 13, "kind": "multi-part: moves at a level + counters",
     "prompt": "A level 8 Zubat keeps showing up in Mt. Moon. What moves does it have and what should I use against it?",
     "expect_found": True, "expect_pokemon": "zubat", "expect_tools": ["suggest_counters"],
     "expect_weak": ["electric", "ice", "psychic", "rock"]},
]


def expected_catch(pokemon: str, spec: dict) -> float:
    info, _ = pokeapi.get_pokemon(pokemon)
    p = gen3.catch_probability(info.capture_rate, spec["hp_percent"], spec["status"], spec["ball"], info.types)
    return round(p * 100, 1)


def evaluate_case(case: dict) -> dict:
    try:
        result = run(case["prompt"])
    except Exception as exc:  # gratis-API'et kan ramme rate limit eller time out
        traceback.print_exc()
        return {"case": case, "error": f"{type(exc).__name__}: {exc}"}

    a = result.answer
    tools_called = [c.tool for c in result.session.calls]
    checks: dict[str, bool | None] = {}

    # 1. brugte værktøjer (ikke krævet for off-topic spørgsmål)
    checks["used_tool"] = len(tools_called) > 0 if (case["expect_found"] or case.get("expect_tools_any")) else None
    # 2. fundet / ikke fundet som forventet
    checks["found_expected"] = None if case["expect_found"] is None else a.found == case["expect_found"]
    # 3. rigtigt Pokémon
    checks["right_pokemon"] = (pokeapi._slug(a.pokemon or "") == case["expect_pokemon"]) if "expect_pokemon" in case else None
    # 4. de nødvendige værktøjer blev kaldt
    checks["right_tools"] = set(case["expect_tools"]) <= set(tools_called) if "expect_tools" in case else None
    # 5. Gen 3-typer
    checks["types_correct"] = sorted(t.lower() for t in a.types) == sorted(case["expect_types"]) if "expect_types" in case else None
    # 6. fangstchance = genberegnet værdi
    if "expect_catch" in case:
        exp = expected_catch(case["expect_pokemon"], case["expect_catch"])
        checks["catch_correct"] = a.catch_probability is not None and abs(a.catch_probability - exp) <= 0.05
    else:
        checks["catch_correct"] = None
    # 7. svagheder dækket
    checks["weak_covered"] = set(case["expect_weak"]) <= {t.lower() for t in a.weak_to} if "expect_weak" in case else None
    # 8. ingen opdigtede steder / ingen Fairy-type
    no_loc = not a.locations if case.get("expect_no_locations") else True
    no_fairy = all("fairy" != x.lower() for x in a.types + a.weak_to + a.resists + a.counter_suggestions)
    checks["no_invented_facts"] = no_loc and no_fairy
    # 9. grounding-tjekket fra agent.py
    checks["grounded"] = result.grounded
    # 10. svaret er til at bruge (tommelfingerregel; kvaliteten vurderes i hånden)
    checks["answer_useful"] = len(a.answer.strip()) >= 100

    scored = [v for v in checks.values() if v is not None]
    return {"case": case, "answer": a, "tools": tools_called, "calls": result.session.calls,
            "grounding_note": result.grounding_note, "checks": checks, "passed": all(scored)}


def mark(value):
    return {True: "PASS", False: "FAIL", None: "n/a"}[value]


COLUMNS = ["used_tool", "found_expected", "right_pokemon", "right_tools", "types_correct",
           "catch_correct", "weak_covered", "no_invented_facts", "grounded", "answer_useful"]


def _answer_lines(r: dict) -> list[str]:
    a = r["answer"]
    lines = [f"- **Found:** {a.found}" + (f" - **Pokémon:** {a.pokemon}" if a.pokemon else "")]
    if a.types:
        lines.append(f"- **Types (Gen 3):** {' / '.join(a.types)}")
    if a.capture_rate is not None:
        lines.append(f"- **Capture rate:** {a.capture_rate}")
    if a.catch_probability is not None:
        lines.append(f"- **Catch chance:** {a.catch_probability}% per throw")
    if a.best_ball_advice:
        lines.append(f"- **Ball advice:** {a.best_ball_advice}")
    if a.locations:
        lines.append(f"- **Locations:** {'; '.join(a.locations)}")
    if a.weak_to:
        lines.append(f"- **Weak to:** {', '.join(a.weak_to)}")
    if a.resists:
        lines.append(f"- **Resists:** {', '.join(a.resists)}")
    if a.counter_suggestions:
        lines.append(f"- **Counters:** {', '.join(a.counter_suggestions)}")
    lines += [
        f"- **Answer:** {a.answer}",
        f"- **Notes:** {a.notes or '-'}",
        f"- **Sources:** {', '.join(a.sources) or '-'}",
        f"- **Tool calls:** " + (", ".join(f"`{c.tool}({', '.join(f'{k}={v!r}' for k, v in c.args.items() if v is not None)})`"
                                          + ("" if c.ok else " (error)") for c in r["calls"]) or "none"),
        f"- **Grounding check:** {'PASS' if r['checks']['grounded'] else 'FAIL'} - {r['grounding_note']}",
        "",
    ]
    return lines


def write_report(results: list[dict], path: str = "evaluation_results.md") -> None:
    header = "| # | Case | " + " | ".join(c.replace("_", " ") for c in COLUMNS) + " | Tool calls | Overall |"
    lines = [
        "# Evaluation results",
        "",
        "Generated by `python evaluate.py`. Every check is a deterministic test on the agent's",
        "structured output and tool-call log; `n/a` means the check does not apply to that case.",
        "",
        header,
        "|---|---|" + "---|" * (len(COLUMNS) + 2),
    ]
    for r in results:
        case = r["case"]
        if "error" in r:
            lines.append(f"| {case['id']} | {case['kind']} | " + " | ".join(["ERROR"] * len(COLUMNS)) + " | - | ERROR |")
            continue
        cells = " | ".join(mark(r["checks"][c]) for c in COLUMNS)
        lines.append(f"| {case['id']} | {case['kind']} | {cells} | {len(r['tools'])} | {'PASS' if r['passed'] else 'FAIL'} |")
    ok = sum(1 for r in results if r.get("passed"))
    avg = sum(len(r.get("tools", [])) for r in results) / max(1, len(results))
    lines += ["", f"**{ok}/{len(results)} cases passed every applicable check.** "
                  f"Average tool calls per case: {avg:.1f}.", ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"\nWrote {path} ({ok}/{len(results)} cases passed)")


def write_use_cases(results: list[dict], path: str = "use_cases.md") -> None:
    lines = [
        "# PokéScout - use cases",
        "",
        "Each use case is the exact input given to the agent and the final output it produced",
        "(generated by `python evaluate.py`).",
        "",
    ]
    for r in results:
        case = r["case"]
        lines += [f"## {case['id']}. {case['kind']}", "", f"**Input:** {case['prompt']}", "", "**Output:**", ""]
        lines += [f"Run failed: {r['error']}", ""] if "error" in r else _answer_lines(r)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"Wrote {path}")


if __name__ == "__main__":
    only = {int(x) for x in sys.argv[1:]}  # fx "python evaluate.py 6 7" kører kun case 6 og 7
    results = []
    for case in EVAL_CASES:
        if only and case["id"] not in only:
            continue
        print(f"[{case['id']}/{len(EVAL_CASES)}] {case['prompt'][:70]}...")
        result = evaluate_case(case)
        if "error" in result:
            print("   ERROR:", result["error"])
        else:
            print("   ", "PASS" if result["passed"] else "FAIL",
                  {k: mark(v) for k, v in result["checks"].items() if v is not None})
        results.append(result)
        time.sleep(3)  # hold os inden for gratisudgavens rate limit
    write_report(results)
    write_use_cases(results)
