"""Train 2 single-step BalancedAHE. Default to read-only H0 inspection."""

import argparse
import asyncio
import json
from pathlib import Path

import yaml

from flashrsi.core import Results, Snapshot, Task, Trajectory
from step2a1 import INFRA, REUSABLE, audit_terms, make_engine, next_target, run_branches, write

HERE = Path(__file__).resolve().parent
PRO = HERE.parent if HERE.name == "ahe-balanced" else HERE


def completed(source, role, model, h0, tasks):
    rows = []
    for index, task_id in enumerate(tasks, 1):
        slot = f"{role}{index:02}"
        folder = source / "runs" / role / f"{index:02}"
        marker = folder / "cell.json"
        if not marker.is_file():
            continue
        cell = json.loads(marker.read_text())
        run = folder / Path(cell["native_run"]).name
        record = json.loads((run / "trajectories/000002-test.json").read_text())
        (raw,) = record["trajectories"]
        verifier = next(m for m in raw["messages"] if m["type"] == "SWEBenchProVerifier")
        if not (
            cell["role"] == role and cell["index"] == index and cell["model"] == model
            and cell["snapshot"] == record["snapshot_id"] == h0.id
            and cell["task"] == raw["task"]["task_id"] == task_id
            and cell["official_evaluation_performed"] and verifier["official_evaluation_performed"]
            and cell["official_resolved"] == verifier["resolved"] == raw["metrics"]["resolved"]
        ):
            raise ValueError(f"{slot} does not match the Train 2 H0 record or official grade")
        note = None
        if cell["rate_limit"]:
            note = "Rate limit (429) reported by this run."
        elif cell["end"] == "error":
            note = "Solver ended with an error. Check the available trace before attribution."
        raw["task"] = Task(task_id, raw["task"]["question"], metadata={
            "slot": slot, "termination": cell["end"], "infra_note": note,
        })
        rows.append(Trajectory(**raw))
    return Results(rows, metric="resolved")


async def main(pro, key_file=None):
    source = pro / "h0-train2-probe"
    output = pro / "step2a1-train2"
    config = yaml.safe_load((HERE / "step2a1.yaml").read_text())
    tasks = ["swebench-pro/" + t for t in (source / "train2.txt").read_text().splitlines()]
    if len(tasks) != 10 or len(set(tasks)) != 10:
        raise ValueError("Expected 10 distinct Train 2 tasks")
    h0 = Snapshot.load(pro.parent / "H0.json")
    train = {r: completed(source, r, config["target_models"][r], h0, tasks) for r in "SL"}
    ready = all(len(rows) == len(tasks) for rows in train.values())
    print("Train 2 H0", {r: len(rows) for r, rows in train.items()}, "ready", ready)
    if key_file is None:
        return
    if not ready:
        raise SystemExit("Train 2 requires 20 completed H0 grades. No Worker started.")

    key = key_file.read_text().strip()
    engines = {}
    for role, rows in train.items():
        engine = make_engine(config, role, key, h0, rows, output / role)
        engine.split_name = "Train 2"
        engine.boundary = INFRA + REUSABLE
        engines[role] = engine
        write(output / role / "target-h0.json", next_target(config, role, h0))
    await run_branches(engines, config, train, audit_terms(tasks), output, approve_tool=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Inspect completed cells only (default)")
    mode.add_argument("--run", action="store_true", help="Start paid Worker calls on complete H0")
    parser.add_argument("--key-file", type=Path)
    args = parser.parse_args()
    if args.run != bool(args.key_file):
        parser.error("--run and --key-file must be supplied together")
    asyncio.run(main(PRO, args.key_file))
