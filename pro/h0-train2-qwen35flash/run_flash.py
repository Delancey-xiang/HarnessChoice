"""Run an isolated H0 baseline probe for qwen3.5-flash on SWE-bench Pro V2 train2."""

import argparse
import asyncio
import json
import os
import re
import shutil
import statistics
import time
from collections import Counter
from pathlib import Path

from flashrsi.core import Snapshot
from one import UV
from smoke import ClaudeCode, config, _evaluate, _prepare_evaluation
from summarize import summarize

ROOT = Path(__file__).resolve().parent
TRAIN2_ROOT = Path("/home/vipuser/swe-step0/pro/h0-train2-probe")
PLUS_SUMMARY = Path("/home/vipuser/swe-step0/pro/h0-train2-qwen35plus/summary.json")
H0_PATH = Path("/home/vipuser/swe-step0/H0.json")
HARD51_PATH = Path(
    "/home/vipuser/swe-step0/tmp/hf/flashrsi/upstream/SWE-bench_Pro-os/"
    "66f92766bba642462d4bbe5479e83f91f9211862/v2/hard51_ids.txt"
)
MODEL_NAME = "qwen3.5-flash"
TASKS = (TRAIN2_ROOT / "train2.txt").read_text().splitlines()
HARD51 = set(HARD51_PATH.read_text().splitlines())


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def flash35_cny(usage, peak_input):
    """Bailian Beijing <=128K list prices for qwen3.5-flash (CNY/1M tokens)."""
    if usage.get("usage_entries_missing_tokens"):
        return None
    if not peak_input or peak_input > 128_000:
        return None
    inp = usage.get("input_tokens") or 0
    out = usage.get("output_tokens") or 0
    cached = usage.get("cache_read_tokens") or 0
    written = usage.get("cache_write_tokens") or 0
    uncached = max(0, inp - cached - written)
    return round((uncached * 0.20 + cached * 0.02 + written * 0.25 + out * 2.00) / 1_000_000, 6)


def cell_config(index, key):
    name = TASKS[index - 1]
    out = ROOT / "runs" / f"{index:02d}"
    old_key = os.environ.get("DASHSCOPE_API_KEY")
    os.environ["DASHSCOPE_API_KEY"] = key
    try:
        cfg = config("L", "pro")
    finally:
        if old_key is None:
            del os.environ["DASHSCOPE_API_KEY"]
        else:
            os.environ["DASHSCOPE_API_KEY"] = old_key
    cfg.agent.llm.model_name = MODEL_NAME
    cfg.agent.llm.max_retries = 6
    cfg.run.snapshot = str(H0_PATH)
    cfg.run.output_dir = str(out)
    cfg.benchmark.data_path = str(TRAIN2_ROOT / "inputs" / name)
    cfg.agent.harbor.artifacts_dir = str(ROOT / "artifacts" / f"{index:02d}")
    cfg.agent.harbor.environment_env = UV
    assert Path(cfg.benchmark.data_path, "environment/docker-compose.yaml").is_file()
    assert (TRAIN2_ROOT / "images" / f"{index:02d}.ok").read_text().startswith("linux/amd64 ")
    assert (TRAIN2_ROOT / "images" / f"{index:02d}.probe.ok").is_file()
    assert (
        cfg.agent.llm.model_name,
        cfg.agent.max_turns,
        cfg.agent.timeout,
        cfg.agent.llm.max_retries,
    ) == (MODEL_NAME, 80, 3000, 6)
    return cfg, out, name


def result_row(directory, index, elapsed):
    row = summarize(directory)
    raw = read(directory / "trajectories/000002-test.json")["trajectories"][0]
    messages = raw["messages"]
    verifier = next(m for m in messages if m["type"] == "SWEBenchProVerifier")
    name = TASKS[index - 1]
    usage = row["usage"]
    peak = row.get("peak_assistant_input_tokens") or 0
    inp = usage.get("input_tokens") or 0
    cached = usage.get("cache_read_tokens") or 0
    row.update(
        index=index,
        hard51=(name in HARD51),
        seconds=elapsed,
        cache_hit_ratio=round(cached / inp, 4) if inp > 0 else None,
        estimated_api_cny=flash35_cny(usage, peak),
    )
    archive = verifier.get("regrade_artifacts", {}).get("directory")
    if archive:
        log = Path(archive) / "verifier/test-stdout.txt"
        if log.is_file():
            tests = dict(
                re.findall(
                    r"^(Required tests(?: that passed)?): (\d+)",
                    log.read_text(errors="replace"),
                    re.MULTILINE,
                )
            )
            if len(tests) == 2:
                row["tests"] = {
                    "passed": int(tests["Required tests that passed"]),
                    "total": int(tests["Required tests"]),
                }
    error = raw["error_message"] or ""
    text = " ".join(
        [error]
        + [str(m.get("error") or "") for m in messages if m["type"] == "AssistantMessage"]
    )
    row["rate_limit"] = bool(re.search(r"\b429\b|rate_limit|Throttling", text, re.I))
    row["error"] = error
    return row


async def run_cell(index, key):
    cfg, out, name = cell_config(index, key)
    marker = out / "cell.json"
    if marker.exists():
        return read(marker)
    if out.exists():
        raise RuntimeError(f"Incomplete native run at {out}; review before any paid retry")
    memory_kib = int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
    if memory_kib < 2 * 1024**2 or shutil.disk_usage(ROOT).free < 15 * 1024**3:
        raise RuntimeError("Insufficient available memory or disk for the next task container")
    print(f"start {index:02d} {name} model={MODEL_NAME}", flush=True)
    begin = time.monotonic()
    directory, _ = await _evaluate(cfg)
    elapsed = round(time.monotonic() - begin, 2)
    (directory / "elapsed.txt").write_text(str(elapsed))
    row = result_row(directory, index, elapsed)
    assert row["task"] == "swebench-pro/" + name
    write(marker, row)
    print(
        f"done {index:02d} resolved={row['official_resolved']} end={row['end']} "
        f"turns={row.get('turns')} cache={row.get('cache_hit_ratio')} "
        f"cny={row.get('estimated_api_cny')} elapsed={elapsed}s",
        flush=True,
    )
    return row


def mean(values):
    values = [x for x in values if x is not None]
    return round(statistics.mean(values), 3) if values else None


def build_summary():
    rows = [read(p) for p in sorted(ROOT.glob("runs/*/cell.json"))]
    hard_rows = [r for r in rows if r.get("hard51")]
    return {
        "model": MODEL_NAME,
        "planned": 10,
        "completed": len(rows),
        "resolved": sum(r["official_resolved"] is True for r in rows),
        "score": mean(r["final_score"] for r in rows),
        "hard51_resolved": sum(r["official_resolved"] is True for r in hard_rows),
        "hard51_total": len(hard_rows),
        "turns": mean(r.get("turns") for r in rows),
        "mean_cache_hit_ratio": mean(r.get("cache_hit_ratio") for r in rows),
        "seconds": round(sum(r.get("seconds") or 0 for r in rows), 2),
        "terminations": dict(Counter(r["end"] for r in rows)),
        "rate_limit_hits": sum(bool(r.get("rate_limit")) for r in rows),
        "known_fee_cny": round(sum(r.get("estimated_api_cny") or 0 for r in rows), 4),
        "fee_missing_runs": sum(r.get("estimated_api_cny") is None for r in rows),
        "rows": rows,
    }


def fmt_cell(r):
    if not r:
        return f"{'MISSING':22s}"
    ok = "PASS" if r["official_resolved"] else "FAIL"
    t = r.get("tests") or {}
    tstr = f"{t.get('passed','?')}/{t.get('total','?')}"
    turns = r.get("turns")
    end = r.get("end", "?")
    return f"{ok} {tstr:>7s} t={str(turns):>4s} {end[:4]}"


def print_table(summary):
    prev_path = TRAIN2_ROOT / "summary.json"
    prev_rows = read(prev_path)["rows"] if prev_path.is_file() else []
    plus_rows = read(PLUS_SUMMARY)["rows"] if PLUS_SUMMARY.is_file() else []
    s_map = {r["index"]: r for r in prev_rows if r["role"] == "S"}
    f38_map = {r["index"]: r for r in prev_rows if r["role"] == "L"}
    p_map = {r["index"]: r for r in plus_rows}
    f35_map = {r["index"]: r for r in summary["rows"]}

    print(f"\n=== train2 H0 4-Model Comparison ({MODEL_NAME}) ===")
    print(
        f"{'#':>2s} {'Repo':13s} {'H51':3s} | {'35B-A3B':22s} | "
        f"{'3.5-Flash':22s} | {'3.5-Plus-0420':22s} | {'3.8-Flash':22s}"
    )
    print("-" * 123)
    for i, name in enumerate(TASKS, 1):
        repo = name.split("__")[-1].split("-")[0][:13]
        h51 = "YES" if name in HARD51 else "no"
        print(
            f"{i:2d} {repo:13s} {h51:3s} | {fmt_cell(s_map.get(i)):22s} | "
            f"{fmt_cell(f35_map.get(i)):22s} | {fmt_cell(p_map.get(i)):22s} | "
            f"{fmt_cell(f38_map.get(i)):22s}"
        )
    print("-" * 123)
    print(
        f"{MODEL_NAME}: resolved={summary['resolved']}/{summary['completed']} "
        f"(hard51={summary['hard51_resolved']}/{summary['hard51_total']}) "
        f"mean_turns={summary['turns']} mean_cache={summary['mean_cache_hit_ratio']} "
        f"fee=¥{summary['known_fee_cny']} (missing={summary['fee_missing_runs']}) "
        f"terms={summary['terminations']}"
    )


async def main(mode):
    assert len(TASKS) == len(set(TASKS)) == 10
    if mode == "check":
        expected_id = ClaudeCode().snapshot.id
        assert Snapshot.load(H0_PATH).id == expected_id
        for index in range(1, 11):
            cfg, _, name = cell_config(index, "offline")
            target, benchmark = await _prepare_evaluation(cfg)
            assert target.snapshot.id == expected_id
            assert [t.task_id for t in benchmark.test] == ["swebench-pro/" + name]
        print(f"Prepared all 10 cells OK. model={MODEL_NAME} H0={expected_id} (80, 3000, 6)", flush=True)
        return
    if mode == "run":
        expected_id = ClaudeCode().snapshot.id
        assert Snapshot.load(H0_PATH).id == expected_id
        key = (Path.home() / ".swe-b42-key").read_text().strip()
        started = time.monotonic()
        try:
            for index in range(1, 11):
                row = await run_cell(index, key)
                write(ROOT / "summary.json", build_summary())
                if row["rate_limit"]:
                    raise RuntimeError(f"{index:02d} returned 429 after SDK retries")
                if not row["official_evaluation_performed"]:
                    raise RuntimeError(f"{index:02d} has no official verdict")
        except Exception as error:
            state = {"status": "stopped", "error": str(error)}
        else:
            state = {"status": "finished"}
        state["wall_seconds"] = round(time.monotonic() - started, 2)
        write(ROOT / "exit.json", state)
        print(f"EXIT {state['status']} {state.get('error', '')}", flush=True)
    summary = build_summary()
    write(ROOT / "summary.json", summary)
    print_table(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "run", "report"))
    asyncio.run(main(parser.parse_args().mode))
