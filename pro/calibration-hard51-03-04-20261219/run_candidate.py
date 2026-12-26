import argparse
import asyncio
import importlib.util
import os
from pathlib import Path

root = Path(__file__).resolve().parent
base = root.parent / 'baseline42'

def build():
    spec = importlib.util.spec_from_file_location('original_one', base / 'one.py')
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    original.BASE = root
    for label, task in (line.split() for line in (root / 'candidates.txt').read_text().splitlines()):
        original.TASKS[int(label) - 1] = task
    return original

async def check(original, role, index):
    task_name = original.TASKS[index - 1]
    os.environ['DASHSCOPE_API_KEY'] = 'offline-placeholder'
    try:
        cfg = original.config(role, 'pro')
    finally:
        del os.environ['DASHSCOPE_API_KEY']
    cfg.run.snapshot = str(root.parents[1] / 'H0.json')
    cfg.run.output_dir = str(root / 'runs' / f'{role}{index:02}')
    cfg.benchmark.data_path = str(original.prepare(task_name))
    cfg.agent.harbor.artifacts_dir = str(root / 'artifacts' / f'{role}{index:02}')
    cfg.agent.harbor.environment_env = original.UV
    agent, benchmark = await original._prepare_evaluation(cfg)
    assert agent.snapshot.id == original.ClaudeCode().snapshot.id
    assert [t.task_id for t in benchmark.test] == ['swebench-pro/' + task_name]
    assert (cfg.agent.max_turns, cfg.agent.timeout, cfg.agent.llm.max_retries) == (80, 3000, 0)
    print(role, index, cfg.agent.llm.model_name, agent.snapshot.id)

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('role', choices=['L','S'])
    p.add_argument('index', type=int, choices=[3,4])
    p.add_argument('--check', action='store_true')
    args = p.parse_args()
    original = build()
    if args.check:
        asyncio.run(check(original, args.role, args.index))
    else:
        asyncio.run(original.run(args.role, args.index, False))
