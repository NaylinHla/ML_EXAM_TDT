"""Indgang fra kommandolinjen: python main.py "jeg mødte en vild Geodude, skal jeg fange den?"."""

import sys

from agent import run

# Pokémon-navne har "é", og Windows-konsollens standard-encoding kan ikke altid skrive det.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def print_run(request: str) -> None:
    result = run(request)
    a = result.answer

    print(f"\nQuestion: {request}")
    print("-" * 70)
    if a.found:
        print(f"Pokémon         : {a.pokemon}")
        if a.types:
            print(f"Types (Gen 3)   : {' / '.join(a.types)}")
        if a.capture_rate is not None:
            print(f"Capture rate    : {a.capture_rate}")
        if a.catch_probability is not None:
            print(f"Catch chance    : {a.catch_probability}% per throw")
        if a.best_ball_advice:
            print(f"Ball advice     : {a.best_ball_advice}")
        if a.locations:
            print(f"Where           : {'; '.join(a.locations)}")
        if a.weak_to:
            print(f"Weak to         : {', '.join(a.weak_to)}")
        if a.resists:
            print(f"Resists         : {', '.join(a.resists)}")
        if a.counter_suggestions:
            print(f"Counters        : {', '.join(a.counter_suggestions)}")
    else:
        print("No Generation 3 Pokémon data for this question.")
    print(f"\n{a.answer}")
    if a.notes:
        print(f"\nNotes           : {a.notes}")
    print("-" * 70)
    print(f"Tool calls ({result.session.tool_calls}):")
    for c in result.session.calls:
        args = ", ".join(f"{k}={v!r}" for k, v in c.args.items() if v is not None)
        print(f"  {'ok ' if c.ok else 'ERR'} {c.tool}({args})  {c.duration_ms} ms")
    print(f"Grounded        : {result.grounded} ({result.grounding_note})")
    print("Log             : logs/tool_calls.jsonl")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print_run(" ".join(sys.argv[1:]))
    else:
        print('Example: python main.py "A wild Geodude appeared! What beats it and can I catch it with a Great Ball?"')
        while True:
            try:
                request = input("\nWhat did you encounter? (empty to quit): ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not request:
                break
            try:
                print_run(request)
            except Exception as exc:  # fx 503 fra gratis-API'et; programmet skal ikke dø midt i et spil
                print(f"Something went wrong: {type(exc).__name__}: {exc}")
