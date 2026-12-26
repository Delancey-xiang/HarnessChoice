"""Backfill missing/429-interrupted qwen3.5-35b-a3b (S) tasks on train2: 01 -> 10 -> 03."""

import asyncio
import time
from pathlib import Path

from run_probe import (
    H0_PATH,
    ROOT,
    ClaudeCode,
    Snapshot,
    build_summary,
    print_table,
    run_cell,
    write,
)

ORDER = [1, 10, 3]


async def main():
    expected_id = ClaudeCode().snapshot.id
    assert Snapshot.load(H0_PATH).id == expected_id
    key = (Path.home() / ".swe-b42-key").read_text().strip()
    started = time.monotonic()
    completed = []
    try:
        for idx in ORDER:
            row = await run_cell("S", idx, key)
            write(ROOT / "summary.json", build_summary())
            completed.append(idx)
            if row["rate_limit"]:
                raise RuntimeError(f"S {idx:02d} returned 429 after SDK retries")
            if not row["official_evaluation_performed"]:
                raise RuntimeError(f"S {idx:02d} has no official verdict")
    except Exception as error:
        state = {"status": "stopped", "error": str(error), "completed": completed}
    else:
        state = {"status": "finished", "completed": completed}
    state["wall_seconds"] = round(time.monotonic() - started, 2)
    write(ROOT / "S-fill-exit.json", state)
    print(f"S_FILL_EXIT {state['status']} {state.get('error', '')}", flush=True)
    summary = build_summary()
    write(ROOT / "summary.json", summary)
    print_table(summary)


if __name__ == "__main__":
    asyncio.run(main())
