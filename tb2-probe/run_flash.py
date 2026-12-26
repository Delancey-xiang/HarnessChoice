"""Run a Flash-only (qwen3.8-flash) H0 baseline probe on Terminal-Bench 2.0 probe10."""

import argparse
import asyncio
import json
import re
import shutil
import statistics
import time
from collections import Counter
from pathlib import Path

from flashrsi.agents.claude_code import ClaudeCode
from flashrsi.config import load_config
from flashrsi.core import Snapshot
from flashrsi.runner import _evaluate, _prepare_evaluation

ROOT = Path(__file__).resolve().parent
H0_PATH = Path("/home/vipuser/swe-step0/H0.json")
CATALOG = {row["task_id"]: row for row in json.loads((ROOT / "catalog.json").read_text())}
TASKS = (ROOT / "probe10.txt").read_text().splitlines()

UV_TB2 = dict(
    UV_PYTHON_INSTALL_DIR="/opt/managed",
    UV_FIND_LINKS="/opt/wheels",
    UV_LINK_MODE="copy",
)

BAD_VERIFIER_MARKERS = (
    "Packages were unavailable because the network was disabled",
    "No solution found when resolving tool dependencies",
)


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def flash_cny(usage):
    """Bailian Beijing list prices for qwen3.8-flash per 1M tokens (2026-12-18)."""
    if not usage["usage_entries"] or usage["usage_entries_missing_tokens"]:
        return None
    cached = usage["cache_read_tokens"]
    written = usage["cache_write_tokens"]
    uncached = usage["input_tokens"] - cached - written
    return round(
        (uncached * 0.8 + cached * 0.1 + written * 1.25 + usage["output_tokens"] * 2.7)
        / 1_000_000,
        6,
    )


def cell_config(index, key):
    name = TASKS[index - 1]
    meta = CATALOG[name]
    native_timeout = meta.get("agent_timeout_sec") or 900
    timeout = min(1800, max(900, int(native_timeout)))
    out = ROOT / "runs/L" / f"{index:02d}"
    cfg = load_config(
        None,
        overrides={
            "run": {"mode": "evaluate", "snapshot": str(H0_PATH), "output_dir": str(out)},
            "benchmark": {
                "name": "terminal_bench",
                "version": "2.0",
                "data_path": str(ROOT / "inputs" / name),
                "split": {"train": 0, "dev": 0, "test": 1},
                "seed": 42,
            },
            "agent": {
                "name": "claude_code",
                "max_turns": 80,
                "timeout": timeout,
                "permission_mode": "acceptEdits",
                "allowed_tools": [
                    "Bash",
                    "Read",
                    "Write",
                    "Edit",
                    "Glob",
                    "Grep",
                    "Skill",
                    "Agent",
                ],
                "harbor": {
                    "artifacts_dir": str(ROOT / "artifacts/L" / f"{index:02d}"),
                    "environment_env": UV_TB2,
                },
                "llm": {
                    "model_name": "qwen3.8-flash",
                    "base_url": "https://dashscope.aliyuncs.com/apps/anthropic",
                    "api_key": key,
                    "max_retries": 6,
                },
            },
        },
    )
    assert Path(cfg.benchmark.data_path, "environment/docker-compose.yaml").is_file()
    assert (ROOT / "images" / f"{index:02d}.ok").read_text().startswith("linux/amd64 ")
    assert (ROOT / "images" / f"{index:02d}.probe.ok").is_file()
    assert (cfg.agent.max_turns, cfg.agent.llm.max_retries) == (80, 6)
    return cfg, out, name, timeout


def result_row(directory, index, elapsed, timeout):
    name = TASKS[index - 1]
    meta = CATALOG[name]
    record = read(directory / "trajectories/000002-test.json")
    (trajectory,) = record["trajectories"]
    messages = trajectory["messages"]
    latest = {m["type"]: m for m in messages}
    verdict = latest.get("HarborVerifier", {})
    result = latest.get("ResultMessage", {})
    usage = read(directory / "end-summary.json")["usage"]["total"]
    test_score = read(directory / "result.json")["test_score"]
    rewards = verdict.get("rewards")
    reward = rewards.get("reward") if isinstance(rewards, dict) else test_score
    resolved = bool(reward is not None and reward >= 1.0)
    error = trajectory["error_message"] or ""
    text = " ".join(
        [error]
        + [str(m.get("error") or "") for m in messages if m["type"] == "AssistantMessage"]
    )
    tools = Counter(
        block["name"]
        for msg in messages
        if msg["type"] == "AssistantMessage"
        for block in msg["content"]
        if block["type"] == "ToolUseBlock"
    )
    return {
        "index": index,
        "task": name,
        "category": meta["category"],
        "difficulty": meta["difficulty"],
        "timeout_sec": timeout,
        "snapshot": record["snapshot_id"],
        "model": latest["RunConfig"]["config"]["llm"]["model_name"],
        "status": trajectory["status"],
        "end": result.get("terminal_reason") or result.get("subtype") or trajectory["status"],
        "reward": reward,
        "test_score": test_score,
        "rewards_raw": rewards,
        "resolved": resolved,
        "turns": trajectory["usage"].get("num_turns"),
        "tools": dict(tools),
        "seconds": elapsed,
        "usage": {
            k: usage[k]
            for k in (
                "input_tokens",
                "output_tokens",
                "cache_read_tokens",
                "cache_write_tokens",
                "usage_entries",
                "usage_entries_missing_tokens",
            )
        },
        "estimated_api_cny": flash_cny(usage),
        "rate_limit": bool(re.search(r"\b429\b|rate_limit|Throttling", text, re.I)),
        "error": error,
        "verifier_error": verdict.get("error"),
        "verifier_stdout_tail": (verdict.get("stdout") or "")[-1000:],
        "native_run": str(directory.relative_to(ROOT)),
    }


def is_ready(index):
    name = TASKS[index - 1]
    ok = ROOT / "images" / f"{index:02d}.ok"
    probe = ROOT / "images" / f"{index:02d}.probe.ok"
    compose = ROOT / "inputs" / name / "environment/docker-compose.yaml"
    return (
        ok.is_file()
        and ok.stat().st_size > 0
        and probe.is_file()
        and probe.stat().st_size > 0
        and compose.is_file()
    )


async def run_cell(index, key):
    cfg, out, name, timeout = cell_config(index, key)
    marker = out / "cell.json"
    if marker.exists():
        return read(marker)
    if out.exists():
        raise RuntimeError(f"Incomplete native run at {out}; review before any paid retry")
    memory_kib = int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
    if memory_kib < 2 * 1024**2 or shutil.disk_usage(ROOT).free < 15 * 1024**3:
        raise RuntimeError("Insufficient available memory or disk for the next task container")
    print(f"start L {index:02d} {name} (timeout={timeout}s)", flush=True)
    begin = time.monotonic()
    directory, _ = await _evaluate(cfg)
    elapsed = round(time.monotonic() - begin, 2)
    (directory / "elapsed.txt").write_text(str(elapsed))
    row = result_row(directory, index, elapsed, timeout)
    assert row["task"] == name
    write(marker, row)
    print(
        f"done L {index:02d} {name} resolved={row['resolved']} reward={row['reward']} "
        f"end={row['end']} turns={row['turns']} elapsed={elapsed}s",
        flush=True,
    )
    return row


def mean(values):
    values = [x for x in values if x is not None]
    return round(statistics.mean(values), 3) if values else None


def build_summary():
    rows = [read(p) for p in sorted(ROOT.glob("runs/L/*/cell.json"))]
    by_diff = {}
    for d in ("easy", "medium", "hard"):
        sub = [r for r in rows if r["difficulty"] == d]
        if sub:
            by_diff[d] = {
                "resolved": sum(r["resolved"] for r in sub),
                "total": len(sub),
            }
    return {
        "benchmark": "terminal_bench",
        "version": "2.0",
        "model": "qwen3.8-flash",
        "planned": 10,
        "completed": len(rows),
        "resolved": sum(r["resolved"] for r in rows),
        "score": mean(r["test_score"] for r in rows),
        "by_difficulty": by_diff,
        "turns": mean(r.get("turns") for r in rows),
        "seconds": round(sum(r.get("seconds") or 0 for r in rows), 2),
        "terminations": dict(Counter(r["end"] for r in rows)),
        "rate_limit_hits": sum(bool(r.get("rate_limit")) for r in rows),
        "known_fee_cny": round(sum(r.get("estimated_api_cny") or 0 for r in rows), 4),
        "fee_missing_runs": sum(r.get("estimated_api_cny") is None for r in rows),
        "rows": rows,
    }


def print_table(summary):
    by_idx = {r["index"]: r for r in summary["rows"]}
    print("\n=== Terminal-Bench 2.0 Flash-Only H0 Probe ===")
    print(f"{'#':>2s} {'Task':32s} {'Diff':6s} {'Category':20s} | {'Res':4s} {'Rew':4s} {'Turn':4s} {'End':10s} {'Sec':6s} {'CNY':6s}")
    print("-" * 108)
    for i, name in enumerate(TASKS, 1):
        meta = CATALOG[name]
        r = by_idx.get(i)
        if not r:
            print(f"{i:2d} {name[:32]:32s} {meta['difficulty']:6s} {meta['category'][:20]:20s} | MISSING")
            continue
        res = "PASS" if r["resolved"] else "FAIL"
        rew = "-" if r["reward"] is None else f"{r['reward']:g}"
        trn = "-" if r["turns"] is None else str(r["turns"])
        fee = "-" if r["estimated_api_cny"] is None else f"{r['estimated_api_cny']:.2f}"
        print(
            f"{i:2d} {name[:32]:32s} {meta['difficulty']:6s} {meta['category'][:20]:20s} | "
            f"{res:4s} {rew:>4s} {trn:>4s} {r['end'][:10]:10s} {r['seconds']:6.0f} {fee:>6s}"
        )
    print("-" * 108)
    print(
        f"Flash: resolved={summary['resolved']}/{summary['completed']} "
        f"by_diff={summary['by_difficulty']} mean_turns={summary['turns']} "
        f"fee=¥{summary['known_fee_cny']} (missing={summary['fee_missing_runs']}) "
        f"terms={summary['terminations']}"
    )


async def run_stream(key, max_idle_seconds=6 * 3600):
    started = time.monotonic()
    last_progress = started
    remaining = list(range(1, 11))
    try:
        while remaining:
            ready = next((idx for idx in remaining if is_ready(idx)), None)
            if ready is None:
                if time.monotonic() - last_progress > max_idle_seconds:
                    raise TimeoutError(f"Waited over {max_idle_seconds}s for {remaining}")
                await asyncio.sleep(15)
                continue
            row = await run_cell(ready, key)
            write(ROOT / "summary.json", build_summary())
            if row["rate_limit"]:
                raise RuntimeError(f"L {ready:02d} returned 429 after SDK retries")
            if row["status"] == "finished" and row["rewards_raw"] is None:
                raise RuntimeError(f"L {ready:02d} finished without HarborVerifier rewards")
            vtext = row.get("verifier_stdout_tail") or ""
            art_dir = ROOT / "artifacts/L" / f"{ready:02d}"
            for log in art_dir.glob("*/verifier/test-stdout.txt"):
                vtext += "\n" + log.read_text(errors="replace")
            for marker in BAD_VERIFIER_MARKERS:
                if marker in vtext:
                    raise RuntimeError(f"L {ready:02d} verifier dependency failure: {marker}")
            remaining.remove(ready)
            last_progress = time.monotonic()
    except Exception as error:
        state = {"status": "stopped", "error": str(error), "remaining": remaining}
    else:
        state = {"status": "finished", "remaining": []}
    state["wall_seconds"] = round(time.monotonic() - started, 2)
    write(ROOT / "exit.json", state)
    print(f"EXIT {state['status']} {state.get('error', '')}", flush=True)


async def main(mode):
    assert len(TASKS) == len(set(TASKS)) == 10
    if mode == "check":
        expected_id = ClaudeCode().snapshot.id
        assert Snapshot.load(H0_PATH).id == expected_id
        for index in range(1, 11):
            if not is_ready(index):
                print(f"skip check {index:02d} (image not ready yet)")
                continue
            cfg, _, name, timeout = cell_config(index, "offline")
            target, benchmark = await _prepare_evaluation(cfg)
            assert target.snapshot.id == expected_id
            assert [t.task_id for t in benchmark.test] == [name]
            print(f"check OK {index:02d} {name} timeout={timeout}s")
        return
    if mode in ("run", "stream"):
        expected_id = ClaudeCode().snapshot.id
        assert Snapshot.load(H0_PATH).id == expected_id
        key = (Path.home() / ".swe-b42-key").read_text().strip()
        if mode == "run":
            for index in range(1, 11):
                assert is_ready(index), f"Image {index:02d} not ready"
        await run_stream(key)
    summary = build_summary()
    write(ROOT / "summary.json", summary)
    print_table(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "run", "stream", "report"))
    asyncio.run(main(parser.parse_args().mode))
