"""Stage 1 runner & reporter: H0 x 3 stability baseline on SWE-bench Pro V2 Train 20."""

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
H0_PATH = Path("/home/vipuser/swe-step0/H0.json")
HARD51_PATH = Path(
    "/home/vipuser/swe-step0/tmp/hf/flashrsi/upstream/SWE-bench_Pro-os/"
    "66f92766bba642462d4bbe5479e83f91f9211862/v2/hard51_ids.txt"
)
TRAIN2_ROOT = Path("/home/vipuser/swe-step0/pro/h0-train2-probe")
TRAIN3_ROOT = ROOT / "train3"

MODELS = {
    "flash": {
        "model_name": "qwen3.5-flash",
        "prices_128k": (0.20, 0.02, 0.25, 2.00),  # (uncached, cache_read, cache_write, output)
        "train2_r1_dir": Path("/home/vipuser/swe-step0/pro/h0-train2-qwen35flash/runs"),
    },
    "plus": {
        "model_name": "qwen3.5-plus-2026-04-20",
        "prices_128k": (0.80, 0.08, 1.00, 4.80),
        "train2_r1_dir": Path("/home/vipuser/swe-step0/pro/h0-train2-qwen35plus/runs"),
    },
}

SPLITS = {
    "train2": {
        "tasks": (TRAIN2_ROOT / "train2.txt").read_text().splitlines(),
        "inputs": TRAIN2_ROOT / "inputs",
        "images": TRAIN2_ROOT / "images",
        "new_reps": (2, 3),
    },
    "train3": {
        "tasks": (ROOT / "train3.txt").read_text().splitlines(),
        "inputs": TRAIN3_ROOT / "inputs",
        "images": TRAIN3_ROOT / "images",
        "new_reps": (1, 2, 3),
    },
}

HARD51 = set(HARD51_PATH.read_text().splitlines())


def read(path: Path):
    return json.loads(path.read_text())


def write(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def estimate_cny(model_key: str, usage: dict, peak_input: int):
    """Bailian Beijing <=128K list prices (CNY/1M tokens)."""
    if usage.get("usage_entries_missing_tokens"):
        return None
    if not peak_input or peak_input > 128_000:
        return None
    p_in, p_cache_r, p_cache_w, p_out = MODELS[model_key]["prices_128k"]
    inp = usage.get("input_tokens") or 0
    out = usage.get("output_tokens") or 0
    cached = usage.get("cache_read_tokens") or 0
    written = usage.get("cache_write_tokens") or 0
    uncached = max(0, inp - cached - written)
    return round(
        (uncached * p_in + cached * p_cache_r + written * p_cache_w + out * p_out) / 1_000_000,
        6,
    )


def cell_config(model_key: str, split: str, rep: int, index: int, key: str):
    meta = SPLITS[split]
    name = meta["tasks"][index - 1]
    model_name = MODELS[model_key]["model_name"]
    out = ROOT / "runs" / model_key / split / f"r{rep}" / f"{index:02d}"
    art = ROOT / "artifacts" / model_key / split / f"r{rep}" / f"{index:02d}"
    old_key = os.environ.get("DASHSCOPE_API_KEY")
    os.environ["DASHSCOPE_API_KEY"] = key
    try:
        cfg = config("L", "pro")
    finally:
        if old_key is None:
            del os.environ["DASHSCOPE_API_KEY"]
        else:
            os.environ["DASHSCOPE_API_KEY"] = old_key
    cfg.agent.llm.model_name = model_name
    cfg.agent.llm.max_retries = 6
    cfg.run.snapshot = str(H0_PATH)
    cfg.run.output_dir = str(out)
    cfg.benchmark.data_path = str(meta["inputs"] / name)
    cfg.agent.harbor.artifacts_dir = str(art)
    cfg.agent.harbor.environment_env = UV
    assert Path(cfg.benchmark.data_path, "environment/docker-compose.yaml").is_file()
    assert (meta["images"] / f"{index:02d}.ok").read_text().startswith("linux/amd64 ")
    assert (meta["images"] / f"{index:02d}.probe.ok").is_file()
    assert (
        cfg.agent.llm.model_name,
        cfg.agent.max_turns,
        cfg.agent.timeout,
        cfg.agent.llm.max_retries,
    ) == (model_name, 80, 3000, 6)
    return cfg, out, name


def result_row(directory: Path, model_key: str, split: str, rep: int, index: int, elapsed: float):
    row = summarize(directory)
    raw = read(directory / "trajectories/000002-test.json")["trajectories"][0]
    messages = raw["messages"]
    verifier = next(m for m in messages if m["type"] == "SWEBenchProVerifier")
    name = SPLITS[split]["tasks"][index - 1]
    usage = row["usage"]
    peak = row.get("peak_assistant_input_tokens") or 0
    inp = usage.get("input_tokens") or 0
    cached = usage.get("cache_read_tokens") or 0
    row.update(
        model_key=model_key,
        model=MODELS[model_key]["model_name"],
        split=split,
        rep=rep,
        index=index,
        hard51=(name in HARD51),
        seconds=elapsed,
        cache_hit_ratio=round(cached / inp, 4) if inp > 0 else None,
        estimated_api_cny=estimate_cny(model_key, usage, peak),
        reused_readonly=False,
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


async def wait_for_train3_image(index: int, max_wait_seconds: int = 6 * 3600):
    probe_file = TRAIN3_ROOT / "images" / f"{index:02d}.probe.ok"
    ok_file = TRAIN3_ROOT / "images" / f"{index:02d}.ok"
    exit_file = TRAIN3_ROOT / "prepare_exit.json"
    started = time.monotonic()
    logged = False
    while not (probe_file.is_file() and ok_file.is_file()):
        if exit_file.is_file():
            state = read(exit_file)
            if state.get("status") != "finished":
                raise RuntimeError(f"train3 prepare aborted: {state.get('error')}")
            if not (probe_file.is_file() and ok_file.is_file()):
                raise RuntimeError(f"train3 prepare finished without {index:02d}.probe.ok/.ok")
        if time.monotonic() - started > max_wait_seconds:
            raise RuntimeError(f"Timed out waiting for train3 image {index:02d}")
        if not logged:
            print(f"waiting for train3 image {index:02d}...", flush=True)
            logged = True
        await asyncio.sleep(15)


async def run_cell(model_key: str, split: str, rep: int, index: int, key: str, wait_train3: bool):
    if split == "train3" and wait_train3:
        await wait_for_train3_image(index)
    cfg, out, name = cell_config(model_key, split, rep, index, key)
    marker = out / "cell.json"
    if marker.exists():
        return read(marker)
    if out.exists():
        raise RuntimeError(f"Incomplete native run at {out}; review before any paid retry")
    memory_kib = int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
    if memory_kib < 2 * 1024**2 or shutil.disk_usage(ROOT).free < 15 * 1024**3:
        raise RuntimeError("Insufficient available memory or disk for the next task container")
    print(
        f"start [{model_key}] {split} r{rep} {index:02d} {name} "
        f"model={MODELS[model_key]['model_name']}",
        flush=True,
    )
    begin = time.monotonic()
    directory, _ = await _evaluate(cfg)
    elapsed = round(time.monotonic() - begin, 2)
    (directory / "elapsed.txt").write_text(str(elapsed))
    row = result_row(directory, model_key, split, rep, index, elapsed)
    assert row["task"] == "swebench-pro/" + name
    write(marker, row)
    print(
        f"done [{model_key}] {split} r{rep} {index:02d} resolved={row['official_resolved']} "
        f"end={row['end']} turns={row.get('turns')} cache={row.get('cache_hit_ratio')} "
        f"cny={row.get('estimated_api_cny')} elapsed={elapsed}s",
        flush=True,
    )
    return row


def load_model_rows(model_key: str):
    rows = []
    # Read-only reuse of train2 r1
    r1_dir = MODELS[model_key]["train2_r1_dir"]
    for idx in range(1, 11):
        p = r1_dir / f"{idx:02d}" / "cell.json"
        if p.is_file():
            r = dict(read(p))
            r["model_key"] = model_key
            r["model"] = MODELS[model_key]["model_name"]
            r["split"] = "train2"
            r["rep"] = 1
            r["index"] = idx
            r["reused_readonly"] = True
            rows.append(r)
    # New Stage 1 rows
    for split in ("train2", "train3"):
        for rep in SPLITS[split]["new_reps"]:
            for idx in range(1, 11):
                p = ROOT / "runs" / model_key / split / f"r{rep}" / f"{idx:02d}" / "cell.json"
                if p.is_file():
                    rows.append(read(p))
    return rows


def mean(values):
    values = [x for x in values if x is not None]
    return round(statistics.mean(values), 4) if values else None


def summarize_subset(rows: list, planned_tasks: int):
    by_rep = {}
    for rep in (1, 2, 3):
        rep_rows = [r for r in rows if r.get("rep") == rep]
        if rep_rows:
            by_rep[f"r{rep}"] = {
                "completed": len(rep_rows),
                "resolved": sum(r.get("official_resolved") is True for r in rep_rows),
                "rate": round(
                    sum(r.get("official_resolved") is True for r in rep_rows) / len(rep_rows), 4
                ),
            }
    complete_rates = [
        v["rate"] for v in by_rep.values() if v["completed"] == planned_tasks
    ]
    # Per-task pass/3 distribution (only for tasks with all 3 reps)
    task_counts = {}
    for r in rows:
        key = (r["split"], r["index"])
        task_counts.setdefault(key, []).append(r.get("official_resolved") is True)
    full3 = [sum(v) for v in task_counts.values() if len(v) == 3]
    dist = {f"{k}/3": sum(x == k for x in full3) for k in (0, 1, 2, 3)}
    return {
        "planned_runs": planned_tasks * 3,
        "completed_runs": len(rows),
        "reused_r1_runs": sum(bool(r.get("reused_readonly")) for r in rows),
        "resolved_runs": sum(r.get("official_resolved") is True for r in rows),
        "by_rep": by_rep,
        "complete_3rep_mean_rate": (
            round(statistics.mean(complete_rates), 4) if len(complete_rates) == 3 else None
        ),
        "complete_3rep_std_rate": (
            round(statistics.stdev(complete_rates), 4) if len(complete_rates) == 3 else None
        ),
        "tasks_with_3_reps": len(full3),
        "pass_per_3_dist": dist,
        "mean_turns": mean([r.get("turns") for r in rows]),
        "mean_cache_hit_ratio": mean([r.get("cache_hit_ratio") for r in rows]),
        "rate_limit_hits": sum(bool(r.get("rate_limit")) for r in rows),
        "terminations": dict(Counter(r.get("end") for r in rows)),
        "known_fee_cny": round(sum(r.get("estimated_api_cny") or 0 for r in rows), 4),
        "fee_missing_runs": sum(r.get("estimated_api_cny") is None for r in rows),
    }


def build_summary():
    out = {"models": {}}
    for model_key, meta in MODELS.items():
        rows = load_model_rows(model_key)
        t2 = [r for r in rows if r["split"] == "train2"]
        t3 = [r for r in rows if r["split"] == "train3"]
        out["models"][model_key] = {
            "model_name": meta["model_name"],
            "train2": summarize_subset(t2, 10),
            "train3": summarize_subset(t3, 10),
            "train20": summarize_subset(rows, 20),
            "per_task": build_per_task(rows),
        }
    return out


def build_per_task(rows: list):
    idx_map = {}
    for r in rows:
        key = (r["split"], r["index"])
        idx_map.setdefault(key, {})[r["rep"]] = r
    items = []
    for split in ("train2", "train3"):
        for index, name in enumerate(SPLITS[split]["tasks"], 1):
            reps = idx_map.get((split, index), {})
            verdicts = [
                ("P" if reps[k]["official_resolved"] else "F") if k in reps else "-"
                for k in (1, 2, 3)
            ]
            items.append(
                {
                    "split": split,
                    "index": index,
                    "task": name,
                    "hard51": name in HARD51,
                    "verdicts": "".join(verdicts),
                    "passes": sum(v == "P" for v in verdicts),
                    "completed": sum(v != "-" for v in verdicts),
                }
            )
    return items


def print_report(summary: dict):
    print("\n=== Stage 1: H0 x 3 Stability Summary (Train 20) ===")
    for model_key in ("flash", "plus"):
        m = summary["models"][model_key]
        print(f"\n[{model_key}] {m['model_name']}")
        for scope in ("train2", "train3", "train20"):
            s = m[scope]
            reps_str = " ".join(
                f"{k}={v['resolved']}/{v['completed']}" for k, v in s["by_rep"].items()
            )
            print(
                f"  {scope:7s}: runs={s['completed_runs']:2d}/{s['planned_runs']} "
                f"(reused={s['reused_r1_runs']}) {reps_str} | "
                f"dist={s['pass_per_3_dist']} | "
                f"mean={s['complete_3rep_mean_rate']} std={s['complete_3rep_std_rate']} | "
                f"turns={s['mean_turns']} cache={s['mean_cache_hit_ratio']} "
                f"429={s['rate_limit_hits']} fee=¥{s['known_fee_cny']} (miss={s['fee_missing_runs']})"
            )


def parse_splits(raw: str):
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    for p in parts:
        if p not in SPLITS:
            raise ValueError(f"Unknown split: {p}")
    return parts


async def main(args):
    for split, meta in SPLITS.items():
        assert len(meta["tasks"]) == len(set(meta["tasks"])) == 10, f"Bad task list for {split}"
    if args.mode == "report":
        summary = build_summary()
        write(ROOT / "summary.json", summary)
        print_report(summary)
        return

    model_key = args.model
    splits = parse_splits(args.splits)
    expected_id = ClaudeCode().snapshot.id
    assert Snapshot.load(H0_PATH).id == expected_id

    if args.mode == "check":
        checked = 0
        for split in splits:
            rep = SPLITS[split]["new_reps"][0]
            for index in range(1, 11):
                cfg, _, name = cell_config(model_key, split, rep, index, "offline")
                target, benchmark = await _prepare_evaluation(cfg)
                assert target.snapshot.id == expected_id
                assert [t.task_id for t in benchmark.test] == ["swebench-pro/" + name]
                checked += 1
        print(
            f"Prepared {checked} cells OK. model={MODELS[model_key]['model_name']} "
            f"splits={splits} H0={expected_id} (80, 3000, 6)",
            flush=True,
        )
        return

    # mode == "run"
    key = (Path.home() / ".swe-b42-key").read_text().strip()
    started = time.monotonic()
    try:
        for split in splits:
            for rep in SPLITS[split]["new_reps"]:
                for index in range(1, 11):
                    row = await run_cell(model_key, split, rep, index, key, args.wait_train3)
                    write(ROOT / "summary.json", build_summary())
                    if row["rate_limit"]:
                        raise RuntimeError(
                            f"[{model_key}] {split} r{rep} {index:02d} returned 429 after SDK retries"
                        )
                    if not row["official_evaluation_performed"]:
                        raise RuntimeError(
                            f"[{model_key}] {split} r{rep} {index:02d} has no official verdict"
                        )
    except Exception as error:
        state = {"status": "stopped", "model": model_key, "splits": splits, "error": str(error)}
    else:
        state = {"status": "finished", "model": model_key, "splits": splits}
    state["wall_seconds"] = round(time.monotonic() - started, 2)
    write(ROOT / f"exit_{model_key}.json", state)
    print(f"EXIT [{model_key}] {state['status']} {state.get('error', '')}", flush=True)
    summary = build_summary()
    write(ROOT / "summary.json", summary)
    print_report(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "run", "report"))
    parser.add_argument("--model", choices=("flash", "plus"), default="plus")
    parser.add_argument("--splits", default="train2,train3")
    parser.add_argument("--wait-train3", action="store_true")
    asyncio.run(main(parser.parse_args()))
