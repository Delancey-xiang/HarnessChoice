"""RQ1 standalone rankings or the original Option B with blind edits."""
import argparse
import asyncio
import json
import time
from pathlib import Path

import choice
import probe
import stage

ROOT = stage.ROOT
OUT = ROOT / "rq1"
MODELS = {"ds": stage.WORKER, "flash": stage.MODELS["S"], "plus": stage.MODELS["L"]}
ROLES = "SL"


def sample_dir(name, role, i):
    if name == "ds":
        return ROOT / role if i == 1 else ROOT / role / "extra" / f"{i:02}"
    return OUT / name / role / f"{i:02}"


def reference(role, i):
    base = sample_dir("ds", role, i) / "trajectories"
    return json.loads((base / ("00023-worker.json" if i == 1 else "00001-worker.json")).read_text())


def frozen():
    texts = {r: (ROOT / r / "diagnosis.txt").read_text() for r in ROLES}
    for role, text in texts.items():
        for i in range(1, 4):
            previous = reference(role, i)["prompt"]
            if text not in previous or choice.decision(i) not in previous:
                raise ValueError(f"Check frozen diagnosis and component order: {role} {i}")
    return texts


async def rankings(texts, key, *, paths_dir=None, mode="shuffled_rank"):
    out = paths_dir or OUT
    count = len(choice.WILLIAMS) if mode == "williams_rank" else 5
    for i in range(1, count + 1):
        for r in ROLES:
            await stage.ahe.both(
                asyncio.to_thread(choice.rank_one, out/name/r/"ranks"/f"{i:02}.json",
                                  r, i, texts[r], key, model, paths_only=paths_dir is not None, mode=mode)
                for name, model in MODELS.items()
            )


async def blind(name, role, i, train, text, key, h0):
    directory = sample_dir(name, role, i)
    if (directory / "branches/Choose-One/review.json").exists():
        return
    if (directory / "started.txt").exists():
        raise RuntimeError(f"Inspect unfinished session before resuming: {directory}")
    cfg = stage.configuration()
    cfg["worker"]["llm"]["model_name"] = MODELS[name]
    e = stage.engine(cfg, role, key, h0, train, directory)
    e.frozen = text
    (directory / "started.txt").write_text(str(time.time()))
    print("blind", name, role, i, flush=True)
    await stage.edit(e, cfg, role, train, "Choose-One", stage.ahe.audit_terms(list(train.per_task)), i)
    actual = json.loads((directory / "trajectories/00001-worker.json").read_text())
    if actual["prompt"] != reference(role, i)["prompt"]:
        raise ValueError(f"Prompt mismatch: {directory}")


def load_check(task):
    folders = {(role, f"{name}-{i}"): sample_dir(name, role, i) / "branches/Choose-One"
               for name in MODELS for role in ROLES for i in range(1, 4)}
    compose = stage.TRAIN2 / "inputs" / task / "environment/docker-compose.yaml"
    probe.run(ROOT, task, compose, folders)


async def main(run, *, paths_only=None, williams=False):
    if paths_only or williams:
        if paths_only == "train1":
            source = ROOT.parent / "step2a1-baseline42"
            texts = {r: (source / r / "diagnosis.txt").read_text() for r in ROLES}
            out = ROOT.parent / "qwen-proposers-train1" / "rq1-paths"
        else:
            texts = frozen()
            out = ROOT / ("rq1-williams" if williams else "rq1-paths")
        mode = "williams_rank" if williams else "shuffled_rank"
        print(paths_only or "train20", MODELS, mode, "paths only, no edits or evaluations", out)
        if run:
            key = (Path.home() / ".swe-b42-key").read_text().strip()
            await rankings(texts, key, paths_dir=out, mode=mode)
        return
    texts = frozen()
    tasks = ["swebench-pro/" + t for p in [stage.TRAIN2/"train2.txt", stage.STAGE1/"train3.txt"]
             for t in p.read_text().splitlines()]
    h0 = stage.Snapshot.load(stage.PRO.parent / "H0.json")
    trains = {r: stage.inputs(r, tasks) for r in ROLES}
    if h0.id != stage.BASE or any(len(t.per_task) != 20 for t in trains.values()):
        raise ValueError("Expected Train 20 on the original H0")
    print("B", MODELS, "6 reused blind sessions, 30 rankings, 12 new blind sessions")
    if not run:
        return
    OUT.mkdir(exist_ok=True)
    start = OUT / "started.txt"
    if not start.exists():
        start.write_text(str(time.time()))
    key = (Path.home() / ".swe-b42-key").read_text().strip()
    await rankings(texts, key)
    for i in range(1, 4):
        for r in ROLES:
            await stage.ahe.both(blind(name, r, i, trains[r], texts[r], key, h0)
                                 for name in ("flash", "plus"))
    load_check(tasks[3].split("/", 1)[1])
    (OUT / "finished.txt").write_text(str(time.time()))
    print("Option B finished. No Target evaluation.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true")
    ranks = parser.add_mutually_exclusive_group()
    ranks.add_argument("--paths-only", nargs="?", const="train20", choices=["train20", "train1"],
                       help="Only rank with names and paths on the selected frozen diagnoses")
    ranks.add_argument("--williams", action="store_true",
                       help="Train 20 only: ten Williams rankings per group using names and paths")
    args = parser.parse_args()
    asyncio.run(main(args.run, paths_only=args.paths_only, williams=args.williams))
