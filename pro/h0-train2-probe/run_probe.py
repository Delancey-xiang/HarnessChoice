"""Run an isolated H0 baseline probe on SWE-bench Pro V2 train2 (10 tasks x S/L)."""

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
BASE = Path("/home/vipuser/swe-step0/pro/baseline42")
H0_PATH = Path("/home/vipuser/swe-step0/H0.json")
HARD51_PATH = Path(
    "/home/vipuser/swe-step0/tmp/hf/flashrsi/upstream/SWE-bench_Pro-os/"
    "66f92766bba642462d4bbe5479e83f91f9211862/v2/hard51_ids.txt"
)
TASKS = (ROOT / "train2.txt").read_text().splitlines()
HARD51 = set(HARD51_PATH.read_text().splitlines())


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def cell_config(role, index, key):
    name = TASKS[index - 1]
    out = ROOT / "runs" / role / f"{index:02d}"
    old_key = os.environ.get("DASHSCOPE_API_KEY")
    os.environ["DASHSCOPE_API_KEY"] = key
    try:
        cfg = config(role, "pro")
    finally:
        if old_key is None:
            del os.environ["DASHSCOPE_API_KEY"]
        else:
            os.environ["DASHSCOPE_API_KEY"] = old_key
    cfg.agent.llm.max_retries = 6
    cfg.run.snapshot = str(H0_PATH)
    cfg.run.output_dir = str(out)
    cfg.benchmark.data_path = str(ROOT / "inputs" / name)
    cfg.agent.harbor.artifacts_dir = str(ROOT / "artifacts" / role / f"{index:02d}")
    cfg.agent.harbor.environment_env = UV
    assert Path(cfg.benchmark.data_path, "environment/docker-compose.yaml").is_file()
    assert (ROOT / "images" / f"{index:02d}.ok").read_text().startswith("linux/amd64 ")
    assert (ROOT / "images" / f"{index:02d}.probe.ok").is_file()
    assert (cfg.agent.max_turns, cfg.agent.timeout, cfg.agent.llm.max_retries) == (80, 3000, 6)
    return cfg, out, name


def result_row(directory, role, index, elapsed):
    row = summarize(directory)
    raw = read(directory / "trajectories/000002-test.json")["trajectories"][0]
    messages = raw["messages"]
    verifier = next(m for m in messages if m["type"] == "SWEBenchProVerifier")
    name = TASKS[index - 1]
    row.update(role=role, index=index, hard51=(name in HARD51), seconds=elapsed)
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


async def run_cell(role, index, key):
    cfg, out, name = cell_config(role, index, key)
    marker = out / "cell.json"
    if marker.exists():
        return read(marker)
    if out.exists():
        raise RuntimeError(f"Incomplete native run at {out}; review before any paid retry")
    memory_kib = int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
    if memory_kib < 2 * 1024**2 or shutil.disk_usage(ROOT).free < 15 * 1024**3:
        raise RuntimeError("Insufficient available memory or disk for the next task container")
    print(f"start {role} {index:02d} {name}", flush=True)
    begin = time.monotonic()
    directory, _ = await _evaluate(cfg)
    elapsed = round(time.monotonic() - begin, 2)
    (directory / "elapsed.txt").write_text(str(elapsed))
    row = result_row(directory, role, index, elapsed)
    assert row["task"] == "swebench-pro/" + name
    write(marker, row)
    print(
        f"done {role} {index:02d} resolved={row['official_resolved']} end={row['end']} "
        f"turns={row.get('turns')} elapsed={elapsed}s",
        flush=True,
    )
    return row


async def track_role(role, key):
    started = time.monotonic()
    try:
        for index in range(1, 11):
            row = await run_cell(role, index, key)
            if row["rate_limit"]:
                raise RuntimeError(f"{role} {index:02d} returned 429 after SDK retries")
            if not row["official_evaluation_performed"]:
                raise RuntimeError(f"{role} {index:02d} has no official verdict")
    except Exception as error:
        state = {"status": "stopped", "error": str(error)}
    else:
        state = {"status": "finished"}
    state["wall_seconds"] = round(time.monotonic() - started, 2)
    write(ROOT / f"{role}-exit.json", state)
    print(f"ROLE_EXIT {role} {state['status']} {state.get('error', '')}", flush=True)
    return state


def mean(values):
    values = [x for x in values if x is not None]
    return round(statistics.mean(values), 3) if values else None


def build_summary():
    rows = [read(p) for p in sorted(ROOT.glob("runs/*/*/cell.json"))]
    by_role = {}
    for role in ("S", "L"):
        matched = [r for r in rows if r["role"] == role]
        hard_rows = [r for r in matched if r.get("hard51")]
        by_role[role] = {
            "completed": len(matched),
            "resolved": sum(r["official_resolved"] is True for r in matched),
            "score": mean(r["final_score"] for r in matched),
            "hard51_resolved": sum(r["official_resolved"] is True for r in hard_rows),
            "hard51_total": len(hard_rows),
            "turns": mean(r.get("turns") for r in matched),
            "seconds": round(sum(r.get("seconds") or 0 for r in matched), 2),
            "terminations": dict(Counter(r["end"] for r in matched)),
            "rate_limit_hits": sum(bool(r.get("rate_limit")) for r in matched),
            "known_fee_cny": round(sum(r.get("estimated_api_cny") or 0 for r in matched), 4),
            "fee_missing_runs": sum(r.get("estimated_api_cny") is None for r in matched),
        }
    return {
        "planned": 20,
        "completed": len(rows),
        "by_role": by_role,
        "known_fee_cny": round(sum(r.get("estimated_api_cny") or 0 for r in rows), 4),
        "fee_missing_runs": sum(r.get("estimated_api_cny") is None for r in rows),
        "rows": rows,
    }


def print_table(summary):
    by_key = {(r["role"], r["index"]): r for r in summary["rows"]}
    print("\n=== train2 H0 Probe Summary ===")
    print(f"{'#':>2s} {'Repo':14s} {'H51':3s} | {'S (35B)':24s} | {'L (Flash)':24s}")
    print("-" * 78)
    for i, name in enumerate(TASKS, 1):
        repo = name.split("__")[-1].split("-")[0][:14]
        h51 = "YES" if name in HARD51 else "no"
        cols = []
        for role in ("S", "L"):
            r = by_key.get((role, i))
            if not r:
                cols.append(f"{'MISSING':24s}")
                continue
            ok = "PASS" if r["official_resolved"] else "FAIL"
            t = r.get("tests") or {}
            tstr = f"{t.get('passed','?')}/{t.get('total','?')}"
            turns = r.get("turns")
            end = r.get("end", "?")
            cols.append(f"{ok} {tstr:>7s} t={str(turns):>4s} {end[:4]}")
        print(f"{i:2d} {repo:14s} {h51:3s} | {cols[0]:24s} | {cols[1]:24s}")
    print("-" * 78)
    for role in ("S", "L"):
        info = summary["by_role"][role]
        print(
            f"{role}: resolved={info['resolved']}/{info['completed']} "
            f"(hard51={info['hard51_resolved']}/{info['hard51_total']}) "
            f"mean_turns={info['turns']} fee=¥{info['known_fee_cny']} (missing={info['fee_missing_runs']}) "
            f"terms={info['terminations']}"
        )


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


async def track_role_stream(role, key, max_idle_seconds=4 * 3600):
    started = time.monotonic()
    last_progress = started
    remaining = list(range(1, 11))
    try:
        while remaining:
            ready = next((idx for idx in remaining if is_ready(idx)), None)
            if ready is None:
                if time.monotonic() - last_progress > max_idle_seconds:
                    raise TimeoutError(
                        f"{role} waited over {max_idle_seconds}s for remaining tasks {remaining}"
                    )
                await asyncio.sleep(15)
                continue
            row = await run_cell(role, ready, key)
            write(ROOT / "summary.json", build_summary())
            if row["rate_limit"]:
                raise RuntimeError(f"{role} {ready:02d} returned 429 after SDK retries")
            if not row["official_evaluation_performed"]:
                raise RuntimeError(f"{role} {ready:02d} has no official verdict")
            remaining.remove(ready)
            last_progress = time.monotonic()
    except Exception as error:
        state = {"status": "stopped", "error": str(error), "remaining": remaining}
    else:
        state = {"status": "finished", "remaining": []}
    state["wall_seconds"] = round(time.monotonic() - started, 2)
    write(ROOT / f"{role}-exit.json", state)
    print(f"ROLE_EXIT {role} {state['status']} {state.get('error', '')}", flush=True)
    return state


async def main(mode):
    assert len(TASKS) == len(set(TASKS)) == 10
    if mode == "check":
        expected_id = ClaudeCode().snapshot.id
        assert Snapshot.load(H0_PATH).id == expected_id
        for role in ("S", "L"):
            for index in range(1, 11):
                cfg, _, name = cell_config(role, index, "offline")
                target, benchmark = await _prepare_evaluation(cfg)
                assert target.snapshot.id == expected_id
                assert [t.task_id for t in benchmark.test] == ["swebench-pro/" + name]
        print(f"Prepared all 20 cells OK. H0={expected_id} (max_turns=80, timeout=3000, max_retries=6)", flush=True)
        return
    if mode in ("run", "stream"):
        expected_id = ClaudeCode().snapshot.id
        assert Snapshot.load(H0_PATH).id == expected_id
        key = (Path.home() / ".swe-b42-key").read_text().strip()
        started = time.monotonic()
        runner = track_role if mode == "run" else track_role_stream
        states = await asyncio.gather(runner("S", key), runner("L", key))
        exit_doc = dict(zip(("S", "L"), states, strict=True))
        exit_doc["wall_seconds"] = round(time.monotonic() - started, 2)
        write(ROOT / "exit.json", exit_doc)
    summary = build_summary()
    write(ROOT / "summary.json", summary)
    print_table(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "run", "stream", "report"))
    asyncio.run(main(parser.parse_args().mode))
