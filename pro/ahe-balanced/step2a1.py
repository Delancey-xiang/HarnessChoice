"""Produce the Train 1 AHE branches without any Target rollouts."""

import argparse
import asyncio
import copy
import difflib
import json
import random
import re
import time
from pathlib import Path
from types import SimpleNamespace

import yaml

from flashrsi.agents.claude_code import ClaudeCode
from flashrsi.algorithms import _replies
from flashrsi.algorithms.ahe import AHE
from flashrsi.algorithms.ahe import _prompts as prompts
from flashrsi.core import Results, Snapshot, Task, Trajectory

COMPONENTS = {"P": "prompt", "S": "skill", "H": "hook", "T": "tool", "A": "agent"}
BRANCHES = {"All": None, "Choose-One": None,
            **{f"{key}-only": name for key, name in COMPONENTS.items()}}
EDIT_TOOLS = ["Read", "Glob", "Grep", "Write", "Edit"]
INCIDENTS = {
    "S03": "Solver hit its 3000-second deadline. Replay passed, but no solver trace survived.",
    "S07": "Bailian returned 429. The grader scored an interrupted patch.",
    "S09": "Solver hit its 3000-second deadline. Replay passed, but no solver trace survived.",
    "L05": "The model request timed out. The grader scored an interrupted patch.",
}
INFRA = (
    "Treat transport failures and missing solver traces as infrastructure or incomplete "
    "evidence. "
)
REUSABLE = (
    "Use only generic, reusable procedures. Do not embed benchmark repository names, "
    "tasks, issue texts, identifiers, or solutions in the edited files."
)
BOUNDARY = INFRA + "Never attribute S07's 429 or L05's request timeout to harness files. " + REUSABLE


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def load_train(source, role, baseline, task_ids):
    rows = []
    for index, task_id in enumerate(task_ids, 1):
        job = f"{role}{index:02d}"
        (path,) = (source / "runs" / job).glob("*/trajectories/000002-test.json")
        record = json.loads(path.read_text())
        (raw,) = record["trajectories"]
        assert record["snapshot_id"] == baseline.id and raw["task"]["task_id"] == task_id
        verifier = next(m for m in raw["messages"] if m["type"] == "SWEBenchProVerifier")
        assert verifier["official_evaluation_performed"] and "resolved" in raw["metrics"]
        ending = next((m for m in reversed(raw["messages"])
                       if m["type"] == "ResultMessage"), {})
        raw["task"] = Task(task_id, raw["task"]["question"], metadata={
            "slot": job, "infra_note": INCIDENTS.get(job),
            "termination": ending.get("terminal_reason"),
        })
        rows.append(Trajectory(**raw))
    return Results(rows, metric="resolved")


def _sections(entries, limit):
    """Keep every heading and split the remaining characters equally, reusing slack."""
    remaining = limit - sum(len(title) + 2 for title in entries)
    bodies = {}
    for title, body in sorted(entries.items(), key=lambda pair: len(pair[1])):
        share = remaining // (len(entries) - len(bodies))
        if share < 3:
            raise ValueError("Evidence limit too small to include every section")
        if len(body) > share:
            head = share // 2
            tail = share - head - 1
            body = body[:head] + "…" + body[-tail:]
        bodies[title] = body
        remaining -= len(body)
    return "".join(f"{title}\n{bodies[title]}\n" for title in entries)


class BalancedAHE(AHE):
    """Keep the native evolution loop and balance evidence at both aggregation stages."""

    _defaults = {
        **AHE._defaults,
        "debugger_max_tasks": 10,
        "max_evidence_chars": 80000,
        "max_history_chars": 20000,
        "max_rollback_chars": 80000,
    }

    def _sources(self, parent, manifest):
        """Keep whole prior files. Apply the rollback budget once, after serialization."""
        sources = {}
        for change in manifest.changes:
            entry = parent.files.get(change.path)
            content = None
            if entry is not None:
                try:
                    content = entry.content.decode("utf-8")
                except UnicodeDecodeError:
                    pass  # Match AHE's representation of non-text files.
            sources[change.path] = {"existed": entry is not None, "content": content}
        return sources

    def _history_evidence(self):
        history = {}
        rollback = ""
        for field, value in self._previous.items():
            title = f"previous_change_evaluation.{field}"
            body = json.dumps(value, ensure_ascii=False)
            if field == "rollback_sources":
                rollback = f"{title}\n{body}\n"
            else:
                history[title] = body
        if len(rollback) > self.config.max_rollback_chars:
            raise ValueError(f"Full rollback requires max_rollback_chars >= {len(rollback)}")
        if self._declined:
            history["declined_edits"] = json.dumps(self._declined, ensure_ascii=False)
        return _sections(history, self.config.max_history_chars) + rollback

    def _trajectory_evidence(self, trajectory):
        messages = trajectory.messages
        verifier = next(m for m in messages if m["type"] == "SWEBenchProVerifier")
        events = [m for m in messages if m["type"] in {
            "AssistantMessage", "UserMessage", "TaskNotificationMessage", "ResultMessage",
        }]
        keep = events if len(events) <= 28 else events[:8] + events[-20:]
        return {
            "attribution": {"official_score": trajectory.metrics["resolved"],
                            **dict(trajectory.task.metadata)},
            "case": trajectory.task.question[:5200],
            "events": [json.dumps(dict(m), ensure_ascii=False)[:780] for m in keep],
            "patch_excerpt": (verifier.get("model_patch") or "")[:2200],
            "task_id": trajectory.task.task_id,
        }

    async def _diagnose(self, results):
        limit = self.config.max_evidence_chars
        history = self._history_evidence()
        scores = results.per_task
        rows = {t.task.task_id: self._trajectory_evidence(t) for t in results}
        cap = self.config.debugger_max_tasks if self.config.use_debugger else 0
        entries = {}
        for index, key in enumerate(sorted(rows, key=lambda k: (scores[k] > 0, k))):
            row = rows[key]
            title = f"{key} resolved={scores[key]:g}"
            note = row["attribution"].get("infra_note")
            if note:
                title += f" ({note})"
            if index < cap:
                entries[title] = await self.worker.ask(prompts.DEBUGGER_TASK.format(
                    task_id=key, evidence=self._evidence([row])
                ))
            else:
                # A missing debugger report must not remove the task from either prompt.
                ending = "\n".join(row["events"][-2:])
                entries[title + " (trace only)"] = (
                    f'{row["case"]}\n{row["patch_excerpt"]}\n{ending}'
                )

        context = {}
        if cap:
            context["agent_debugger_overview"] = await self.worker.ask(
                prompts.DEBUGGER_OVERVIEW.format(reports=_sections(entries, limit))
            )
        overview = _sections(context, limit // 2)
        return overview + _sections(entries, limit - len(overview)) + history


class StepAHE(BalancedAHE):
    """Use a frozen training split with no evaluator."""

    split_name = "Train 1"
    boundary = BOUNDARY

    def _check(self):
        assert len(self.benchmark.train) == 10

    async def _diagnose(self, results):
        if self.frozen is None:
            return await super()._diagnose(results)
        return self.frozen + "\n\n" + self.directive

    def _commit(self, baseline, directory):
        self.attempt = super()._commit(baseline, directory)
        return self.attempt


def make_engine(config, role, key, h0, train, out):
    target_config = next_target(config, role, h0)
    target = ClaudeCode(target_config)
    target.update(h0)
    worker_config = copy.deepcopy(config["worker"])
    worker_config["llm"]["api_key"] = key
    worker = ClaudeCode(worker_config)
    tasks = tuple(t.task for t in train)
    data = SimpleNamespace(train=tasks, load=lambda: {"train": tasks}, primary_metric="resolved")
    engine = StepAHE(config["algorithm"], target=target, worker=worker, benchmark=data)
    engine._run_dir = out
    engine.frozen = None
    engine._previous, engine._declined = {}, []
    for folder in ("trajectories", "snapshots", "working"):
        (out / folder).mkdir(parents=True, exist_ok=True)
    engine._sequence = max((int(p.name.split("-")[0])
                           for p in (out / "trajectories").glob("*.json")), default=0)
    return engine


def next_target(config, role, snapshot):
    cfg = copy.deepcopy(config["target"])
    cfg["llm"]["model_name"] = config["target_models"][role]
    if ".mcp.json" in snapshot.files:
        definition = json.loads(snapshot.files[".mcp.json"].content)
        servers = definition.get("mcpServers", definition)
        for name in sorted(servers):
            scope = re.sub(r"[^a-zA-Z0-9_-]", "_", name)
            cfg["allowed_tools"].extend(
                (f"mcp__{scope}__*", f"mcp__plugin_flashrsi_{scope}__*")
            )
    return cfg


def set_tools(engine, editing):
    tools = EDIT_TOOLS if editing else []
    engine.worker.config.tools = list(tools)
    engine.worker.config.allowed_tools = list(tools)


async def freeze(engine, train):
    dest = engine._run_dir / "diagnosis.txt"
    if dest.exists():
        engine.frozen = dest.read_text()
        return
    set_tools(engine, editing=False)
    engine.frozen = await engine._diagnose(train)
    dest.write_text(engine.frozen)


def audit(parent, candidate, changed, repo_terms):
    diff = []
    hits = []
    for path in changed:
        old, new = parent.files.get(path), candidate.files.get(path)
        a = old.content.decode(errors="replace") if old else ""
        b = new.content.decode(errors="replace") if new else ""
        lines = list(difflib.unified_diff(
            a.splitlines(keepends=True), b.splitlines(keepends=True),
            f"a/{path}" if old else "/dev/null", f"b/{path}" if new else "/dev/null",
        ))
        diff.extend(line if line.endswith("\n") else line + "\n" for line in lines)
        added = "".join(line[1:] for line in lines if line.startswith("+")
                        and not line.startswith("+++ "))
        for term in repo_terms:
            if re.search(r"(?<![\w-])" + re.escape(term) + r"(?![\w-])", path + "\n" + added, re.I):
                hits.append({"path": path, "term": term})
    return "".join(diff), hits


async def branch(engine, config, role, train, name, component, terms):
    directory = engine._run_dir / "branches" / name
    directory.mkdir(parents=True, exist_ok=True)
    if (directory / "review.json").exists():
        return
    allowed = {component} if component else set(COMPONENTS.values())
    engine.target.set_scope({k: "rw" if k in allowed else "r"
                             for k in engine.target.component_rules})
    parent = engine.target.snapshot
    constraint = ("Choose exactly one editable component before touching files."
                  if name == "Choose-One" else
                  f"Editable components for this branch: {', '.join(sorted(allowed))}.")
    if component == "tool" and engine.worker.config.get("approve_checkout_mcp"):
        constraint += (
            " You may edit the checkout's .mcp.json. Register any new MCP server there "
            "and use ${CLAUDE_PLUGIN_ROOT} for paths to its files in the plugin."
        )
    engine.directive = f"{constraint} config is read-only. {engine.boundary}"
    engine.attempt = None
    engine._declined = []
    set_tools(engine, editing=True)
    try:
        candidate, manifest = await engine._edit(parent, train, 0)
    except RuntimeError as exc:
        if not str(exc).startswith("claude_code failed: Reached maximum number of turns"):
            raise
        (directory / "patch.diff").write_text("")
        write(directory / "review.json", {
            "name": name, "status": "declined", "paths": [], "components": [],
            "problem": str(exc).splitlines()[0], "manifest": None,
            "parent_id": parent.id, "repo_or_task_mentions": [],
            "worker_trace": f"{engine._sequence:05d}-worker.json",
        })
        return
    actual = engine.attempt or candidate
    changed = parent.changed_paths(actual)
    labels = sorted({(actual.files.get(p) or parent.files[p]).component for p in changed})
    diff, hits = audit(parent, actual, changed, terms)
    (directory / "patch.diff").write_text(diff)
    problem = engine._declined[-1]["problem"] if engine._declined else None
    status = "accepted"
    if not set(labels) <= allowed or (name == "Choose-One" and len(labels) > 1):
        status, problem = "declined", "changes exceed branch scope"
    elif problem == "the harness was left unchanged":
        status = "empty"
    elif manifest is None:
        status = "declined"
    record = {
        "name": name, "status": status, "paths": changed, "components": labels,
        "repo_or_task_mentions": hits, "problem": problem,
        "manifest": manifest.as_record() if manifest else None,
        "parent_id": parent.id, "attempted_snapshot_id": actual.id,
    }
    if status == "accepted":
        try:
            cfg = next_target(config, role, candidate)
        except (ValueError, TypeError) as exc:
            record.update(status="declined", problem=f"invalid MCP declaration: {exc}")
        else:
            write(directory / "target-runtime.json", cfg)
            candidate.save(directory / "snapshot.json")
    write(directory / "review.json", record)


async def choose(engine, reference=None):
    root = engine._run_dir
    dest = root / "selection.json"
    if dest.exists():
        return
    names = [f"{key}-only" for key in COMPONENTS]
    random.Random(42).shuffle(names)
    mapping = dict(zip("ABCDE", names, strict=True))
    options = {}
    for label, name in mapping.items():
        source = reference if reference is not None and name != "T-only" else root
        directory = source / "branches" / name
        review = json.loads((directory / "review.json").read_text())
        options[label] = {"status": review["status"],
                          "diff": (directory / "patch.diff").read_text()}
    set_tools(engine, editing=False)
    reply = await engine.worker.ask(
        f"Select one of five independent patches using the frozen {engine.split_name} diagnosis. "
        "Judge generalization, evidence and risk. No new scores exist. An empty patch "
        "keeps H0. H0 does not register any MCP servers; check whether a proposed MCP "
        "server is wired by its diff. Do not pick a declined entry. If all are declined, choose null. "
        "Return only <CHOICE>{\"label\":\"A\",\"reason\":\"...\"}</CHOICE>.\n"
        f"{engine.boundary}\n{engine.frozen}\n{json.dumps(options, ensure_ascii=False)}"
    )
    selection = json.loads(_replies.tagged(reply, "CHOICE"))
    label = selection["label"]
    valid = {k for k, row in options.items() if row["status"] != "declined"}
    if (valid and label not in valid) or (not valid and label is not None):
        raise ValueError(f"selection {label!r} is not an eligible candidate")
    write(dest, {**selection, "frozen_order": mapping, "picked_branch": mapping.get(label)})


async def both(calls):
    results = await asyncio.gather(*calls, return_exceptions=True)
    for value in results:
        if isinstance(value, BaseException):
            raise value


async def retry_t_only(config, key, h0, train, source, terms):
    """Reuse the frozen diagnoses and four unchanged options on each side."""
    destination = source / "t-only-repair"
    engines = {}
    for role, results in train.items():
        engine = make_engine(config, role, key, h0, results, destination / role)
        engine.frozen = (source / role / "diagnosis.txt").read_text()
        engine.worker.config.approve_checkout_mcp = True
        engines[role] = engine
    started = time.monotonic()
    print("Editing T-only on S and L with checkout-only MCP approval", flush=True)
    await both(branch(engine, config, role, train[role], "T-only", "tool", terms)
               for role, engine in engines.items())
    for role, engine in engines.items():
        directory = engine._run_dir / "branches" / "T-only"
        review = json.loads((directory / "review.json").read_text())
        if review["status"] != "accepted" or ".mcp.json" not in review["paths"]:
            raise ValueError(f"{role} T-only did not submit a registered MCP candidate")
        target = json.loads((directory / "target-runtime.json").read_text())
        if not any(name.startswith("mcp__") for name in target["allowed_tools"]):
            raise ValueError(f"{role} T-only has no registered MCP server")
        if review["repo_or_task_mentions"]:
            raise ValueError(f"{role} T-only mentions a Train 1 repository or task")
    print("Blind selection with the repaired candidates", flush=True)
    await both(choose(engine, reference=source / role) for role, engine in engines.items())
    write(destination / "finished.json", {"wall_seconds": round(time.monotonic() - started, 2)})
    print("T-only repair and both blind selections complete", flush=True)


def audit_terms(task_ids):
    return sorted(set(task_ids + [task.split("/", 1)[1] for task in task_ids] + [
        re.split(r"-[0-9a-f]{40}(?:-|$)", task.removeprefix("swebench-pro/instance_"))[0]
        .split("__")[-1] for task in task_ids
    ]))


async def run_branches(engines, config, train, terms, output, *, approve_tool=False):
    started = time.monotonic()
    print("Worker diagnoses", flush=True)
    await both(freeze(engines[r], train[r]) for r in train)
    print("Frozen diagnoses saved", flush=True)
    for name, component in BRANCHES.items():
        if approve_tool:
            for engine in engines.values():
                engine.worker.config.approve_checkout_mcp = component == "tool"
        print(f"Editing {name} on S and L", flush=True)
        await both(branch(engines[r], config, r, train[r], name, component, terms) for r in train)
        print(f"Audited {name} on S and L", flush=True)
    print("Blind selection", flush=True)
    await both(choose(engine) for engine in engines.values())
    write(output / "finished.json", {"wall_seconds": round(time.monotonic() - started, 2)})
    print("Step 2A-1 complete", flush=True)


async def run(args):
    config = yaml.safe_load(args.config.read_text())
    task_ids = ["swebench-pro/" + x for x in (args.source / "train1.txt").read_text().splitlines()]
    assert len(task_ids) == len(set(task_ids)) == 10
    h0 = Snapshot.load(args.h0)
    train = {r: load_train(args.source, r, h0, task_ids) for r in ("S", "L")}
    terms = audit_terms(task_ids)
    key = "offline" if args.check else args.key_file.read_text().strip()
    if args.retry_t_only:
        await retry_t_only(config, key, h0, train, args.output, terms)
        return
    engines = {r: make_engine(config, r, key, h0, train[r], args.output / r) for r in train}
    for r in train:
        write(args.output / r / "target-h0.json", next_target(config, r, h0))
    if args.check:
        print(f"20 frozen Train 1 rollouts · H0 {h0.id} · 7 branches per side", flush=True)
        return
    await run_branches(engines, config, train, terms, args.output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("config", "source", "h0", "key-file", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--retry-t-only", action="store_true")
    asyncio.run(run(parser.parse_args()))
