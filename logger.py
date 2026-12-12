"""Logning af værktøjskald: hver kald skrives som én JSON-linje i logs/tool_calls.jsonl."""

import json
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

LOG_FILE = Path(__file__).parent / "logs" / "tool_calls.jsonl"


@dataclass
class ToolCall:
    run_id: str
    timestamp: str
    tool: str
    args: dict
    ok: bool
    duration_ms: int
    result_preview: str


def log_tool_call(run_id: str, tool: str, args: dict, ok: bool, started: float, result: str) -> ToolCall:
    call = ToolCall(
        run_id=run_id,
        timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        tool=tool,
        args=args,
        ok=ok,
        duration_ms=round((time.perf_counter() - started) * 1000),
        result_preview=result[:300],
    )
    LOG_FILE.parent.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(call), ensure_ascii=False) + "\n")
    return call
