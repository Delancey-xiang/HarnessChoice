"""One native FlashRSI H0 evaluation per invocation. Run from the Step 0 directory."""

import argparse
import asyncio
import json
import os
import time
from pathlib import Path

from flashrsi.agents.claude_code import ClaudeCode
from flashrsi.config import load_config
from flashrsi.runner import _evaluate, _prepare_evaluation


def config(role, task):
    pro = task == "pro"
    if role == "S" and not pro:
        model, endpoint, key = "qwen3.5-9b", "http://172.17.0.1:19536", "local-vllm-key"
    else:
        model = "qwen3.5-35b-a3b" if role == "S" else "qwen3.8-flash"
        endpoint = "https://dashscope.aliyuncs.com/apps/anthropic"
        key = (
            os.getenv("DASHSCOPE_API_KEY")
            or json.loads(Path("../.secrets/aliyun-glm5-api.json").read_text())["aliyun_api_key"]
        )
    out = f"pro/runs/{role}-pro" if pro else f"runs/{role}-{task}"
    return load_config(
        None if pro else Path(__file__).with_name("max_tokens.yaml"),
        overrides={
            "run": {"mode": "evaluate", "snapshot": "H0.json", "output_dir": out},
            # Give the evaluator only the single smoke task.
            "benchmark": {
                "name": "swe_bench_pro" if pro else "swe_bench",
                "seed": 42,
                "data_path": "pro/inputs" if pro else f"inputs/{task}.json",
                "split": {"train": 0, "dev": 0, "test": 1},
            },
            "agent": {
                "name": "claude_code",
                "max_turns": 80,
                "timeout": 3000 if pro else 7200,
                **({"harbor": {"artifacts_dir": f"pro/artifacts/{role}"}} if pro else {}),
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
                "llm": {
                    "model_name": model,
                    "base_url": endpoint,
                    "api_key": key,
                    "max_retries": 0,
                },
            },
        },
    )


async def main(role, task, check_only):
    cfg = config(role, task)
    if check_only:
        agent, benchmark = await _prepare_evaluation(cfg)
        assert agent.snapshot.id == ClaudeCode().snapshot.id
        if task == "pro":
            (source,) = Path("pro/inputs").glob("instance_ansible__ansible-d62496fe*")
            expected = "swebench-pro/" + source.name
        else:
            expected = f"sympy__sympy-{task}"
        assert [t.task_id for t in benchmark.test] == [expected]
        print(role, benchmark.test[0].task_id, benchmark.test[0].env, agent.snapshot.id)
        return
    output = Path(cfg.run.output_dir)
    if any(output.glob("*/elapsed.txt")):
        print(f"Already finished, skipping {output}")
        return
    if output.exists():
        raise SystemExit(f"Run in progress or interrupted. Inspect {output} before starting again.")
    start = time.monotonic()
    run, result = await _evaluate(cfg)
    seconds = round(time.monotonic() - start, 2)
    (run / "elapsed.txt").write_text(f"{seconds}\n")
    print(run, result["test_score"], seconds, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["S", "L"])
    parser.add_argument("task", choices=["22714", "20590", "pro"])
    parser.add_argument("--check-only", action="store_true")
    asyncio.run(main(**vars(parser.parse_args())))
