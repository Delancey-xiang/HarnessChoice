"""Run exactly one Train 1 evaluation with the original Pro smoke settings."""
import argparse
import asyncio
import os
import shutil
import time
from pathlib import Path

import yaml
from smoke import config, ClaudeCode, _evaluate, _prepare_evaluation

BASE = Path(__file__).resolve().parent
TASKS = (BASE / "train1.txt").read_text().splitlines()
UV = dict(UV_PYTHON_INSTALL_DIR="/opt/managed", UV_PYTHON_DOWNLOADS="never",
          UV_OFFLINE="1", UV_NO_INDEX="1", UV_FIND_LINKS="/opt/wheels", UV_LINK_MODE="copy")
MOUNTS = [
    f"{BASE}/pkg/bin/uv:/opt/flashrsi-lite/bin/uv:ro",
    f"{os.environ['N']}/nativepy/python:/opt/managed/cpython-3.12.16-linux-x86_64-gnu:ro",
    f"{BASE}/cache42:/opt/wheels:ro",
]


def prepare(name):
    task = BASE / "inputs" / name
    if not task.exists():
        shutil.copytree(Path(os.environ["V2"]) / "v2/tasks" / name, task, symlinks=True)
        compose = {"services": {"main": {"pull_policy": "never", "volumes": MOUNTS}}}
        (task / "environment/docker-compose.yaml").write_text(yaml.safe_dump(compose))
    return task


async def run(role, index, check):
    name = TASKS[index - 1]
    job = f"{role}{index:02d}"
    output = BASE / "runs" / job
    if not check and output.exists():
        if any(output.glob("*/elapsed.txt")):
            return
        raise SystemExit(f"Inspect incomplete attempt {job} before resuming")
    os.environ["DASHSCOPE_API_KEY"] = "offline" if check else (
        Path.home() / ".swe-b42-key").read_text().strip()
    try:
        cfg = config(role, "pro")
    finally:
        del os.environ["DASHSCOPE_API_KEY"]
    cfg.run.snapshot = str(BASE.parents[1] / "H0.json")
    cfg.run.output_dir = str(output)
    cfg.benchmark.data_path = str(prepare(name))
    cfg.agent.harbor.artifacts_dir = str(BASE / "artifacts" / job)
    cfg.agent.harbor.environment_env = UV
    agent, benchmark = await _prepare_evaluation(cfg)
    assert agent.snapshot.id == ClaudeCode().snapshot.id
    assert [t.task_id for t in benchmark.test] == ["swebench-pro/" + name]
    assert (cfg.agent.max_turns, cfg.agent.timeout, cfg.agent.llm.max_retries) == (80, 3000, 0)
    print(job, cfg.agent.llm.model_name, name, flush=True)
    if check:
        return
    assert (BASE / f"images/{index}.ok").read_text().startswith("linux/amd64 ")
    start = time.monotonic()
    directory, result = await _evaluate(cfg)
    elapsed = round(time.monotonic() - start, 2)
    (directory / "elapsed.txt").write_text(str(elapsed))
    print(job, result["test_score"], elapsed, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=["S", "L"])
    parser.add_argument("index", type=int, choices=range(1, 11))
    parser.add_argument("--check", action="store_true")
    asyncio.run(run(**vars(parser.parse_args())))

