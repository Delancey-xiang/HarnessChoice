"""Run free Choose-One edits against the frozen Step 2A-1 inputs."""

import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import time

import yaml

ROOT = Path(__file__).resolve().parent
FROZEN = ROOT.parent / "step2a1-baseline42"
TRAIN = ROOT.parent / "baseline42"
sys.path.insert(0, str(FROZEN))

from step2a1 import COMPONENTS, Snapshot, branch, load_train, make_engine
from flashrsi.core.snapshot import discard_runtime_files

H0_ID = "26a1fb7c061e3aec310e5fb266d9083c5b5ab8a754dec4b4ae292a1792357f3b"
MODEL = "deepseek-v4.1-flash-1017"
CODE = {kind: code for code, kind in COMPONENTS.items()}


def load_inputs():
    config_path = FROZEN / "step2a1.yaml"
    config = yaml.safe_load(config_path.read_text())
    worker = config["worker"]
    assert (worker["name"], worker["max_turns"], worker["permission_mode"]) == ("claude_code", 30, "acceptEdits")
    assert (worker["llm"]["model_name"], worker["llm"]["max_retries"]) == (MODEL, 0)
    assert worker["llm"]["base_url"] == "https://dashscope.aliyuncs.com/apps/anthropic"
    path, = (TRAIN / "runs" / "L01").glob("*/snapshots/" + H0_ID + ".json")
    h0 = Snapshot.load(path)
    assert h0.id == H0_ID
    task_ids = ["swebench-pro/" + line for line in (TRAIN / "train1.txt").read_text().splitlines()]
    assert len(task_ids) == len(set(task_ids)) == 10
    train = {role: load_train(TRAIN, role, h0, task_ids) for role in "SL"}
    terms = sorted(set(task_ids + [task.split("/", 1)[1] for task in task_ids] + [
        re.split(r"-[0-9a-f]{40}(?:-|$)", task.removeprefix("swebench-pro/instance_"))[0]
        .split("__")[-1] for task in task_ids
    ]))
    diagnosis = {}
    provenance = {"h0": h0.id, "config_sha256": sha256(config_path.read_bytes()).hexdigest(), "sides": {}}
    for role in "SL":
        source = FROZEN / role
        diagnosis_path = source / "diagnosis.txt"
        diagnosis[role] = diagnosis_path.read_text()
        old = source / "branches" / "Choose-One"
        review = json.loads((old / "review.json").read_text())
        assert tuple(review["paths"]) == h0.changed_paths(Snapshot.load(old / "snapshot.json"))
        provenance["sides"][role] = {
            "diagnosis_sha256": sha256(diagnosis_path.read_bytes()).hexdigest(),
            "historical_paths": review["paths"],
            "historical_choice": CODE[review["components"][0]],
        }
    return config, h0, train, terms, diagnosis, provenance


async def sample(config, key, h0, train, role, index, terms, diagnosis):
    directory = ROOT / "runs" / role / f"{index:02d}"
    directory.mkdir(parents=True)
    engine = make_engine(config, role, key, h0, train, directory)
    engine.frozen = diagnosis
    engine.worker.config.approve_checkout_mcp = True
    observed = None
    observation_error = None
    native_edit = engine.worker.edit
    native_commit = engine._commit

    def observe(checkout):
        nonlocal observed, observation_error
        try:
            attempted = h0.commit(checkout)
            paths = h0.changed_paths(attempted)
            labels = sorted({(attempted.files.get(p) or h0.files[p]).component for p in paths})
            observed = (list(paths), labels)
        except ValueError as exc:
            observation_error = str(exc).replace(key, "[redacted]")

    def commit(parent, checkout):
        observe(checkout)
        return native_commit(parent, checkout)

    async def edit(checkout, prompt):
        try:
            return await native_edit(checkout, prompt)
        except RuntimeError:
            discard_runtime_files(checkout)
            observe(checkout)
            raise

    engine._commit = commit
    engine.worker.edit = edit
    began = time.time()
    started = time.monotonic()
    error = None
    try:
        await branch(engine, config, role, train, "Choose-One", None, terms)
    except RuntimeError as exc:
        error = str(exc).replace(key, "[redacted]").splitlines()[0]
    branch_dir = directory / "branches" / "Choose-One"
    review_path = branch_dir / "review.json"
    review = json.loads(review_path.read_text()) if review_path.exists() else {}
    reason = error or review.get("problem") or observation_error
    paths, labels = observed if observed is not None else (None, [])
    if review.get("status") == "accepted":
        chosen = Snapshot.load(branch_dir / "snapshot.json")
        assert tuple(paths) == h0.changed_paths(chosen) == tuple(review["paths"])
        assert len(labels) == 1
        choice = CODE[labels[0]]
    elif (len(labels) > 1 or set(labels) - CODE.keys()
          or (reason and re.search(r"changes exceed branch scope|not writable|read.only|outside.*component|not assigned to a component|path must match exactly one component", reason, re.I))):
        choice = "out_of_scope"
    else:
        choice = "not_submitted"

    traces = list((directory / "trajectories").glob("*-worker.json"))
    if len(traces) > 1:
        raise RuntimeError(f"{role}{index:02d}: more than one Worker trace")
    usage = {}
    if traces:
        record = json.loads(traces[0].read_text())
        trajectory = record["trajectory"]
        usage = trajectory.get("usage") or {}
    row = {
        "role": role, "sample": index, "choice": choice, "paths": paths,
        "components": labels, "reason": reason, "snapshot_audit_error": observation_error,
        "started_at_epoch": began, "ended_at_epoch": time.time(),
        "wall_seconds": round(time.monotonic() - started, 3),
        "turns": usage.get("num_turns"),
        "usage": {k: v for k, v in usage.items() if k in (
            "model_usage", "input_tokens", "cache_creation_input_tokens",
            "cache_read_input_tokens", "output_tokens"
        )},
        "trace": str(traces[0].relative_to(ROOT)) if traces else None,
    }
    (directory / "result.json").write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
    print(f"{role}{index:02d} {choice} {row['wall_seconds']:.1f}s", flush=True)
    return row


async def main():
    config, h0, train, terms, diagnosis, provenance = load_inputs()
    if "--check" in sys.argv:
        print(json.dumps(provenance, ensure_ascii=False))
        return
    key = (Path.home() / ".swe-b42-key").read_text().strip()
    assert key
    (ROOT / "inputs.json").write_text(json.dumps(provenance, ensure_ascii=False, indent=2) + "\n")
    start = time.monotonic()
    print("Starting 20 independent Worker-only edits", flush=True)

    async def run_side(role):
        return [
            await sample(config, key, h0, train[role], role, index, terms, diagnosis[role])
            for index in range(1, 11)
        ]

    outcomes = await asyncio.gather(*(run_side(role) for role in "SL"), return_exceptions=True)
    if any(isinstance(outcome, BaseException) for outcome in outcomes):
        raise next(outcome for outcome in outcomes if isinstance(outcome, BaseException))
    rows = [row for side in outcomes for row in side]
    assert len(rows) == 20
    result = {"provenance": provenance, "wall_seconds": round(time.monotonic() - start, 3), "rows": rows}
    (ROOT / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("Completed 20 Worker-only edits", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

