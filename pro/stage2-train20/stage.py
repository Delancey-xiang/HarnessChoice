"""Stage 2-1 only. No evaluator, rollout or Target credential."""
import argparse
import asyncio
import json
import re
import time
from functools import cache
from pathlib import Path
from types import SimpleNamespace

import yaml
from tokenizers import Tokenizer

import choice
import probe
import step2a1 as ahe
from flashrsi.agents.claude_code import ClaudeCode
from flashrsi.core import Results, Snapshot, Task, Trajectory

ROOT = Path(__file__).resolve().parent
PRO = ROOT.parent
TRAIN2 = PRO / "h0-train2-probe"
STAGE1 = PRO / "stage1-h0-train20"
BASE = "26a1fb7c061e3aec310e5fb266d9083c5b5ab8a754dec4b4ae292a1792357f3b"
MODELS = {"S": "qwen3.5-flash", "L": "qwen3.5-plus-2026-04-20"}
WORKER = "deepseek-v4.1-flash-1017"
BOUNDARY = ahe.INFRA + ahe.REUSABLE


def configuration():
    cfg = yaml.safe_load((PRO / "ahe-balanced/step2a1.yaml").read_text())
    cfg["target_models"] = MODELS
    cfg["algorithm"].update(debugger_max_tasks=20, max_evidence_chars=160000,
                            max_history_chars=20000, max_rollback_chars=80000)
    cfg["worker"].update(max_turns=30, approve_checkout_mcp=True)
    cfg["worker"]["llm"].update(model_name=WORKER, max_retries=0,
                                base_url="https://dashscope.aliyuncs.com/apps/anthropic")
    return cfg


def inputs(role, tasks):
    label = {"S": "flash", "L": "plus"}[role]
    sources = (PRO / f"h0-train2-qwen35{label}/runs", STAGE1 / f"runs/{label}/train3/r1")
    rows = []
    for n, task in enumerate(tasks):
        split, idx = divmod(n, 10)
        folder = sources[split] / f"{idx+1:02}"
        cell = json.loads((folder / "cell.json").read_text())
        run = folder / Path(cell["native_run"]).name
        data = json.loads((run / "trajectories/000002-test.json").read_text())
        raw, = data["trajectories"]
        verifier = next(m for m in raw["messages"] if m["type"] == "SWEBenchProVerifier")
        if not (cell["task"] == raw["task"]["task_id"] == task and cell["index"] == idx+1
                and cell["snapshot"] == data["snapshot_id"] == BASE
                and cell["model"] == raw["messages"][0]["config"]["llm"]["model_name"] == MODELS[role]
                and cell.get("rep", 1) == 1 and cell["official_evaluation_performed"]
                and verifier["official_evaluation_performed"]
                and cell["official_resolved"] == verifier["resolved"] == raw["metrics"]["resolved"]):
            raise ValueError(f"Unexpected r1 record or grade: {folder}")
        ending = "timeout" if "timed out" in cell["error"] else cell["end"]
        meta = {"slot": f"train{split+2}/{idx+1:02}", "termination": ending}
        if cell["status"] == "error":
            meta["infra_note"] = cell["error"].splitlines()[0] + ". Keep the official replay grade."
        raw["task"] = Task(task, raw["task"]["question"], metadata=meta)
        rows.append(Trajectory(**raw))
    return Results(rows, metric="resolved")


@cache
def tokenizer():
    path = next(PRO.glob("native-amd64-*/offline/pkg/litellm/litellm_core_utils/tokenizers/deepseek_tokenizer.json"))
    return Tokenizer.from_file(str(path))


def check_size(prompt):
    # Offline check only. Leave space for the Claude Code system prompt, tools and output.
    count = len(tokenizer().encode(prompt).ids)
    if count + 16000 + 32000 > 200000:
        raise ValueError(f"Prompt exceeds the SDK input allowance: {count} estimated tokens")
    return count


def full_count(reports, prompt):
    return sum(bool(body.strip()) and body in prompt for body in reports)


class DiagnosticWorker(ClaudeCode):
    """Replay completed debugger calls from the native worker records on resume."""

    async def ask(self, prompt):
        i = len(self.reports) + 1
        overview = i == 21
        if overview:
            self.overview_input = prompt
            if full_count(self.reports, prompt) != 20:
                raise ValueError("Per-task reports truncated before Overview")
        self.sizes.append(check_size(prompt))
        trace = self.out / f"trajectories/{i:05}-worker.json"
        if trace.exists():
            saved = json.loads(trace.read_text())
            if saved["prompt"] != prompt or saved["trajectory"]["status"] != "finished":
                raise ValueError(f"Inspect previous request before continuing: {trace}")
            answer = saved["trajectory"]["output"]
        else:
            print(self.out.name, "overview" if overview else f"diagnosis {i}/20", flush=True)
            answer = await super().ask(prompt)
        if overview:
            self.overview = answer
        else:
            self.reports.append(answer)
        return answer


class Train20(ahe.StepAHE):
    split_name = "Train 20"
    boundary = BOUNDARY
    _ranges = {**ahe.BalancedAHE._ranges, "max_history_chars": (int, 1),
               "max_rollback_chars": (int, 1)}

    def _check(self):
        if len(self.benchmark.train) != 20:
            raise ValueError("Expected 20 Train 2+3 tasks")


def engine(cfg, role, key, h0, train, out):
    target = ClaudeCode(ahe.next_target(cfg, role, h0))
    target.update(h0)
    worker = DiagnosticWorker({**cfg["worker"], "source_dir": str(PRO.parent / "src/flashrsi/agents/claude_code")})
    worker.config.llm.api_key = key
    worker.out, worker.reports, worker.sizes = out, [], []
    tasks = tuple(row.task for row in train)
    bench = SimpleNamespace(train=tasks, load=lambda: {"train": tasks}, primary_metric="resolved")
    e = Train20(cfg["algorithm"], target=target, worker=worker, benchmark=bench)
    e._previous, e._declined, e.frozen = {}, [], None
    e._run_dir = out
    for folder in ("trajectories", "snapshots"):
        (out / folder).mkdir(parents=True, exist_ok=True)
    e._sequence = max((int(p.name.split("-")[0]) for p in (out / "trajectories").glob("*.json")), default=0)
    return e


async def diagnose(e, train):
    out, worker = e._run_dir, e.worker
    ahe.set_tools(e, editing=False)
    e.frozen = await e._diagnose(train)
    reports = worker.reports
    complete = full_count(reports, e.frozen)
    fixes = sum(bool(re.search(r"GENERAL[\s_*]+HARNESS[\s_*]+FIX", t, re.I)) and t in e.frozen
                for t in reports)
    rules = e._evidence([dict(e.target.snapshot.component_rules)])
    edit = ahe.prompts.EVOLVE.format(rules=rules, evidence=e.frozen + choice.decision(1) + BOUNDARY)
    sizes = worker.sizes + [check_size(edit), check_size(choice.prompt("shuffled_rank", 1, e.frozen))]
    coverage = dict(reports=len(reports), report_chars=sum(map(len, reports)),
                    overview_full=full_count(reports, worker.overview_input),
                    overview_chars=len(worker.overview_input), summary_chars=len(worker.overview),
                    evolve_full=complete, evolve_chars=len(e.frozen), fix_full=fixes,
                    peak_estimated_tokens=max(sizes), sdk_context=200000)
    ahe.write(out / "coverage.json", coverage)
    print(out.name, coverage, flush=True)
    if complete != 20 or fixes != 20 or worker.overview not in e.frozen:
        raise ValueError(f"Check {out.name} coverage before editing")
    (out / "diagnosis.txt").write_text(e.frozen)


async def edit(e, cfg, role, train, name, terms, index=1):
    e.boundary = BOUNDARY
    if name == "Choose-One":
        e.boundary += "\n" + choice.decision(index)
    await ahe.branch(e, cfg, role, train, name, ahe.BRANCHES[name], terms)
    review = json.loads((e._run_dir / "branches" / name / "review.json").read_text())
    print(role, name, index, review["status"], review["paths"], flush=True)


async def main(action):
    cfg = configuration()
    h0 = Snapshot.load(PRO.parent / "H0.json")
    tasks = ["swebench-pro/" + task for file in (TRAIN2/"train2.txt", STAGE1/"train3.txt")
             for task in file.read_text().splitlines()]
    if h0.id != BASE or len(tasks) != len(set(tasks)) or "NodeBB-3c85b944" not in tasks[-1]:
        raise ValueError("Check H0 and the frozen Train 20 list")
    trains = {r: inputs(r, tasks) for r in MODELS}
    key = (Path.home() / ".swe-b42-key").read_text().strip() if action == "run" else "offline"
    engines = {r: engine(cfg, r, key, h0, trains[r], ROOT / r) for r in MODELS}
    for r, train in trains.items():
        print(r, MODELS[r], len(train.per_task), "official grades", sum(train.per_task.values()), "resolved")
    if action == "check":
        choice.rq.verify_balance()
        print("Offline tokenizer", check_size("Train 20"), "tokens. No paid requests.")
        return
    started = ROOT / "started.txt"
    if not started.exists():
        started.write_text(str(time.time()))
    ahe.write(ROOT / "config.json", cfg)
    terms = ahe.audit_terms(tasks)
    await asyncio.gather(*(diagnose(engines[r], trains[r]) for r in MODELS))
    for name in ahe.BRANCHES:
        await asyncio.gather(*(edit(engines[r], cfg, r, trains[r], name, terms) for r in MODELS))

    task = tasks[3].split("/", 1)[1]
    probe.run(ROOT, task, TRAIN2 / "inputs" / task / "environment/docker-compose.yaml")
    for i in range(2, 4):
        calls = []
        for r in MODELS:
            out = ROOT / r / "extra" / f"{i:02}"
            e = engine(cfg, r, key, h0, trains[r], out)
            e.frozen = engines[r].frozen
            calls.append(edit(e, cfg, r, trains[r], "Choose-One", terms, i))
        await asyncio.gather(*calls)
    print("DeepSeek preparation complete. Use rq1.py for the three-proposer comparison.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("check", "run"), default="check", nargs="?")
    asyncio.run(main(parser.parse_args().action))
