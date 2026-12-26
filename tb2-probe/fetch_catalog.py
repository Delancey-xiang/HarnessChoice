"""Pull pinned Terminal-Bench 2.0 via FlashRSI and dump task catalog."""

import json
import os
import tomllib
from collections import Counter
from pathlib import Path

from flashrsi.benchmarks.terminal_bench import TerminalBench

ROOT = Path(__file__).resolve().parent


def main():
    bench = TerminalBench(
        {
            "name": "terminal_bench",
            "version": "2.0",
            "split": {"train": 0, "dev": 0, "test": 1.0},
            "seed": 42,
        }
    )
    splits = bench.load()
    tasks = splits["test"]
    entries = []
    for task in tasks:
        tdir = Path(task.env)
        cfg = tomllib.loads((tdir / "task.toml").read_text(encoding="utf-8"))
        env_cfg = cfg.get("environment") or {}
        agent_cfg = cfg.get("agent") or {}
        verifier_cfg = cfg.get("verifier") or {}
        meta = cfg.get("metadata") or {}
        env_dir = tdir / "environment"
        entries.append(
            {
                "task_id": task.task_id,
                "path": str(tdir),
                "task_checksum": task.metadata["task_checksum"],
                "docker_image": env_cfg.get("docker_image"),
                "gpus": env_cfg.get("gpus") or 0,
                "memory_mb": env_cfg.get("memory_mb") or 0,
                "cpus": env_cfg.get("cpus") or 0,
                "storage_mb": env_cfg.get("storage_mb") or 0,
                "has_compose": (env_dir / "docker-compose.yaml").is_file()
                or (env_dir / "docker-compose.yml").is_file(),
                "has_dockerfile": (env_dir / "Dockerfile").is_file(),
                "agent_timeout_sec": agent_cfg.get("timeout_sec"),
                "verifier_timeout_sec": verifier_cfg.get("timeout_sec"),
                "category": meta.get("category"),
                "difficulty": meta.get("difficulty"),
            }
        )
    out = ROOT / "catalog.json"
    out.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n")

    print(f"Total TB 2.0 tasks: {len(entries)}")
    print(f"With prebuilt docker_image: {sum(bool(e['docker_image']) for e in entries)}")
    print(f"With custom docker-compose: {sum(e['has_compose'] for e in entries)}")
    print(f"With Dockerfile: {sum(e['has_dockerfile'] for e in entries)}")
    print(f"gpus > 0: {sum((e['gpus'] or 0) > 0 for e in entries)}")
    print(f"memory_mb > 12000: {sum((e['memory_mb'] or 0) > 12000 for e in entries)}")
    print("Difficulty:", dict(Counter(e["difficulty"] for e in entries)))
    print("Category:", dict(Counter(e["category"] for e in entries)))
    if entries:
        print("Sample task dir:", entries[0]["path"])


if __name__ == "__main__":
    main()
