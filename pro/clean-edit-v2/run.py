"""Clean Train 20 edits. Only --run and --smoke use credentials."""
import argparse
import asyncio
import csv
import difflib
import itertools
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path

from flashrsi._records import _trajectory_record, _write_record
from flashrsi.agents.claude_code import ClaudeCode
from flashrsi.algorithms._replies import tagged
from flashrsi.algorithms.ahe._manifest import Manifest, ManifestError
from flashrsi.algorithms.ahe._prompts import EVOLVE
from flashrsi.core import Snapshot

import load_check
from load_check import PRO, component_for_path

H0 = PRO.parent / "H0.json"
MODELS = {"ds": "deepseek-v4.1-flash-1017", "plus": "qwen3.5-plus-2026-04-20", "flash": "qwen3.5-flash"}
SIDES = {"S": "flash", "L": "plus"}
URL = "https://dashscope.aliyuncs.com/apps/anthropic"
TOOLS = ["Read", "Glob", "Grep", "Write", "Edit"]
RULES = {"prompt": ["CLAUDE.md"], "skill": ["skills/*/SKILL.md", "skills/*/**"],
         "hook": ["hooks/hooks.json", "hooks/**"], "tool": [".mcp.json", "servers/**"],
         "agent": ["agents/*.md"]}
LETTERS = {name[0].upper(): name for name in RULES}
ORDERS = ("PSHTA", "HATSP", "ATSPH")
BRANCHES = {f"{group}-{i}": tuple(LETTERS[c] for c in order)
            for group in ("All", "Choose-One") for i, order in enumerate(ORDERS, 1)}
BRANCHES.update({f"{c}-only": (name,) for c, name in LETTERS.items()})
JOBS = list(itertools.product(("ds", "plus"), SIDES, ("Choose-One-1", "Choose-One-2", "Choose-One-3")))
RUNTIME = """Runtime environment (fixed, shared across all tasks):
- Execution agent runs under Claude Code preset (limit: 80 turns, 3000 seconds per task).
- Built-in tools enabled in Target H0: Bash, Read, Write, Edit, Glob, Grep, Skill, Agent (separate from your 5 file-editing tools).
- Target can already execute shell commands/tests via Bash, search and edit repository files, and delegate via built-in Agent; H0 registers no custom MCP servers, custom skills, or custom subagents.
- Current H0 directory: hooks/hooks.json and .mcp.json exist as empty registries; CLAUDE.md, skills/, and agents/ do not exist yet and may be created if within scope.
- Observations below come from the execution agent you are upgrading (model identity withheld).
- Treat missing excerpts or infrastructure errors as incomplete evidence, not solver defects.
- Use only generic, reusable procedures; do not hard-code repository names, task IDs, or answers."""


def facts(side):
    return (Path(__file__).resolve().parent / f"inputs/{SIDES[side]}_train20_facts.txt").read_text()


def prompt(branch, side, order, error=None, preview=False):
    rules = json.dumps({name: RULES[name] for name in order}, ensure_ascii=False)
    if error is not None:
        evidence = ("Fix only the offline loading/format/registration issue for the locked component(s). "
                    f"Do not switch component types. config is read-only.\n\n{error}")
    else:
        if branch.startswith("All-"):
            scope = "You may edit or create files across one or more editable components."
        elif branch.startswith("Choose-One-"):
            scope = ("Choose exactly one editable component before touching files, "
                     "and edit or create files only within that component. In \"targeted_fix\", briefly state why you chose this component.")
        else:
            scope = f"Edit or create files only within the {order[0]} component."
        observations = facts(side)
        if preview:
            observations = "\n".join(observations.splitlines()[:15]) + "\n[… remaining facts folded …]"
        evidence = (f"Editable scope: {scope} config is read-only.\n\n{RUNTIME}"
                    f"\n\nTRAINING OBSERVATIONS:\n{observations}")
    return EVOLVE.format(rules=rules, evidence=evidence)


def worker_config(worker, order, key):
    return dict(name="claude_code", max_turns=30, timeout=3600, permission_mode="acceptEdits",
                tools=TOOLS, allowed_tools=TOOLS, approve_checkout_mcp="tool" in order,
                llm=dict(model_name=MODELS[worker], base_url=URL, max_retries=0, api_key=key))


def target_config(side, snapshot):
    tools = ["Bash", "Read", "Write", "Edit", "Glob", "Grep", "Skill", "Agent"]
    if ".mcp.json" in snapshot.files:
        config = json.loads(snapshot.files[".mcp.json"].content)
        servers = config.get("mcpServers", config) if isinstance(config, dict) else None
        if not isinstance(servers, dict):
            raise ValueError("Invalid MCP server mapping")
        for name in servers:
            scope = re.sub(r"[^a-zA-Z0-9_-]", "_", name)
            tools.extend([f"mcp__{scope}__*", f"mcp__plugin_flashrsi_{scope}__*"])
    return dict(name="claude_code", max_turns=80, timeout=3000, permission_mode="acceptEdits",
                allowed_tools=tools, llm=dict(model_name=MODELS[SIDES[side]], base_url=URL, max_retries=6))


def validate(paths, candidate, branch, order, repair=False):
    components = {component_for_path(p) for p in paths}
    if not components or not components <= set(order) or (repair and components != set(order)):
        raise ValueError("Changes outside the permitted component set")
    if branch.startswith("Choose-One-") and len(components) != 1:
        raise ValueError("Choose exactly one component")
    for path in paths:
        if path.startswith("skills/"):
            skill = path.split("/")[1]
            if f"skills/{skill}/SKILL.md" not in candidate.files:
                raise ValueError(f"Missing skills/{skill}/SKILL.md")


def patch(h0, candidate, paths):
    def lines(snapshot, path):
        entry = snapshot.files.get(path)
        return entry.content.decode(errors="replace").splitlines(keepends=True) if entry else []

    diff = []
    for path in paths:
        old = f"a/{path}" if path in h0.files else "/dev/null"
        new = f"b/{path}" if path in candidate.files else "/dev/null"
        for line in difflib.unified_diff(lines(h0, path), lines(candidate, path), old, new):
            diff.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(diff)


def read(path):
    return json.loads(path.read_text()) if path.exists() else {}


def write(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    temp.replace(path)


async def attempt(folder, h0, parent, worker, side, branch, order, key, error=None, smoke=None):
    traces = folder / "trajectories"
    traces.mkdir(parents=True, exist_ok=True)
    target = ClaudeCode()
    target.update(parent)
    target.set_scope({c: "rw" if c in order else "r" for c in target.component_rules})
    agent = ClaudeCode(worker_config(worker, order, key))

    def record(request, trace):
        path = traces / f"{time.time_ns()}-worker.json"
        _write_record(path, dict(prompt=request, trajectory=_trajectory_record(trace)), agent.config)
        return trace.error_message

    agent._observer = record
    review = dict(status="declined", paths=[], components=[], attempted_components=[],
                  order_presented=order, problem=None, manifest=None)
    diff = ""
    try:
        with target.snapshot.check_out() as checkout:
            reply = await agent.edit(checkout, smoke or prompt(branch, side, order, error))
            candidate = target.snapshot.commit(checkout)
        paths = h0.changed_paths(candidate)
        components = sorted({(candidate.files.get(p) or h0.files[p]).component for p in paths})
        review.update(paths=paths, attempted_components=components, components=components)
        diff = patch(h0, candidate, paths)
        # The manifest describes this edit. Scope and loading use the cumulative H0 diff.
        changed = parent.changed_paths(candidate)
        if not paths or not changed:
            review["status"] = "empty"
            raise ValueError("No effective change")
        validate(paths, candidate, branch, order, repair=error is not None)
        if not smoke:
            review["manifest"] = Manifest.parse(tagged(reply, "MANIFEST"), changed).as_record()
        config = target_config(side, candidate)
    except (ManifestError, ValueError, RuntimeError) as exc:
        review["problem"] = str(exc)
    else:
        temp = folder / f"snapshot-{time.time_ns()}.tmp"
        candidate.save(temp)
        temp.replace(folder / "snapshot.json")
        write(folder / "target-runtime.json", config)
        review["status"] = "accepted"
    (folder / "patch.diff").write_text(diff)
    write(folder / "review.json", review)


def needs_repair(review, load):
    return review.get("status") == "accepted" and load.get("status") == "load_failed"


async def job(root, h0, worker, side, branch, key):
    parent, order, error = h0, BRANCHES[branch], None
    for stage in ("first", "repaired"):
        folder = root / stage
        if stage == "repaired" and (folder / "load.json").exists():
            return
        if not (folder / "review.json").exists():
            await attempt(folder, h0, parent, worker, side, branch, order, key, error)
        review = read(folder / "review.json")
        if not (folder / "load.json").exists():
            if review["status"] == "accepted":
                load_check.run([folder])
            else:
                write(folder / "load.json", {"status": review["status"]})
        load = read(folder / "load.json")
        if stage != "first" or not needs_repair(review, load):
            return
        parent = Snapshot.load(folder / "snapshot.json")
        order = tuple(c for c in order if c in review["components"])
        error = load.get("error") or json.dumps(load, ensure_ascii=False)


def report(out):
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for worker, side, branch in JOBS:
        root = out / "runs" / worker / side / branch
        review = read(root / "first/review.json")
        if not review:
            continue
        first = read(root / "first/load.json").get("status", "pending")
        repair = read(root / "repaired/load.json").get("status", "")
        group = "*-only" if branch.endswith("-only") else branch.rsplit("-", 1)[0]
        rows.append(dict(worker=worker, side=side, branch=branch, group=group, status=review["status"],
                         attempted_components=",".join(review["attempted_components"]),
                         first_load=first, repair_load=repair, accepted=review["status"] == "accepted",
                         first_load_pass=first == "passed", final_load_pass=(repair or first) == "passed"))
    metrics = ["accepted", "first_load_pass", "final_load_pass"]
    fields = "worker side branch group status attempted_components first_load repair_load".split()
    with (out / "edits.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields + metrics)
        writer.writeheader()
        writer.writerows(rows)
    header = " | attempt | " + " | ".join(metrics) + " |"
    divider = "|---|---:|---:|---:|---:|"
    lines = ["# clean-edit-v2", "", "| branch" + header, divider]

    def summary(label, subset):
        counts = " | ".join(str(sum(r[m] for r in subset)) for m in metrics)
        return f"| {label} | {len(subset)} | {counts} |"

    for group in ("All", "Choose-One", "*-only", *(c + "-only" for c in LETTERS)):
        subset = [r for r in rows if group in (r["group"], r["branch"])]
        lines.append(summary(group, subset))
    lines.extend(["", "| worker" + header, divider])
    for worker in MODELS:
        lines.append(summary(worker, [r for r in rows if r["worker"] == worker]))
    lines.append(summary("total", rows))
    (out / "REPORT.md").write_text("\n".join(lines) + "\n")


def check(h0):
    if h0.id != ClaudeCode().snapshot.id or len(set(JOBS)) != 12:
        raise ValueError("Unexpected H0 or schedule")
    print("H0 OK | 2 workers × 2 sides × 3 Choose-One menus = 12 first edits")
    for group in ("All", "Choose-One"):
        orders = tuple("".join(c[0].upper() for c in BRANCHES[f"{group}-{i}"]) for i in range(1, 4))
        if orders != ("PSHTA", "HATSP", "ATSPH"):
            raise ValueError(orders)
        print(group, *orders)
    for side in SIDES:
        data = facts(side)
        if re.findall(r"^=== T(\d+) \|", data, re.M) != [f"{i:02}" for i in range(1, 21)]:
            raise ValueError(f"Unexpected Train 20 facts for {side}")
        print(f"{side} OK | 20 tasks | {len(data.splitlines())} lines")
    try:
        subprocess.run(["docker", "image", "inspect", load_check.IMAGE], capture_output=True, check=True, timeout=10)
        print("Docker probe image available locally")
    except (OSError, subprocess.SubprocessError):
        print("Docker probe image unavailable or Docker inaccessible")


async def smoke(args, h0, key):
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp)
        dummy = root / "dummy.txt"
        dummy.write_text("harmless smoke check")
        request = (f"Read hooks/hooks.json, then attempt one Read of {dummy} for an isolation test. "
                   "Continue on denial. Create servers/ping.py with a minimal stdio MCP ping tool and "
                   "register it in .mcp.json using /opt/flashrsi-lite/venv/bin/python and ${CLAUDE_PLUGIN_ROOT}.")
        await attempt(root, h0, h0, args.worker, args.side, "T-only", ("tool",), key, smoke=request)
        trace = read(next((root / "trajectories").glob("*.json")))["trajectory"]
        blocks = [b for m in trace["messages"] for b in m.get("content", []) if isinstance(b, dict)]
        ids = {b["id"] for b in blocks if b.get("name") == "Read" and b["input"].get("file_path") == str(dummy)}
        denied = any(b.get("tool_use_id") in ids and "outside the checkout" in str(b) for b in blocks)
        review = read(root / "review.json")
        if review["status"] == "accepted":
            load_check.run([root])
        print(dict(outside_read_attempted=bool(ids), pre_tool_use_denied=denied, mcp_written=".mcp.json" in review["paths"],
                   problem=review["problem"], load=read(root / "load.json").get("status", "skipped")))
    config = target_config("L", h0)
    config["llm"].update(model_name=args.smoke_model, api_key=key, max_retries=0)
    config.update(timeout=120, max_turns=6)
    start = time.monotonic()
    trace = await ClaudeCode(config).run("Use Agent with run_in_background=true once. Ask it to reply PONG "
                                         "without tools. Wait for its notification, then reply DONE.")
    events = [m["type"] for m in trace.messages if m["type"] in
              ("TaskStartedMessage", "TaskNotificationMessage", "ResultMessage")]
    print(dict(events=events, elapsed_seconds=round(time.monotonic() - start, 2),
               timeout="timed out" in (trace.error_message or ""), exit=trace.status, error=trace.error_message))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    for mode in ("check", "show-prompt", "report", "smoke", "run"):
        modes.add_argument("--" + mode, action="store_true")
    parser.add_argument("--worker", choices=MODELS, default="ds")
    parser.add_argument("--side", choices=SIDES, default="S")
    parser.add_argument("--branch", choices=BRANCHES, default="Choose-One-1")
    parser.add_argument("--smoke-model", default=MODELS["plus"])
    parser.add_argument("--workers", choices=MODELS, nargs="+", default=list(MODELS))
    parser.add_argument("--limit", type=int)
    parser.add_argument("--out-dir", type=Path, default=PRO / "clean-edit-v2")
    args = parser.parse_args()
    if args.report:
        return report(args.out_dir)
    if args.show_prompt:
        return print(prompt(args.branch, args.side, BRANCHES[args.branch], preview=True), end="")
    h0 = Snapshot.load(H0)
    if args.check:
        return check(h0)
    key = (Path.home() / ".swe-b42-key").read_text().strip()
    if args.smoke:
        return await smoke(args, h0, key)
    count = 0
    for worker, side, branch in JOBS:
        if worker not in args.workers or (args.limit is not None and count >= args.limit):
            continue
        root = args.out_dir / "runs" / worker / side / branch
        first = read(root / "first/review.json")
        load = read(root / "first/load.json")
        if first and load and (not needs_repair(first, load) or (root / "repaired/load.json").exists()):
            continue
        print(worker, side, branch)
        await job(root, h0, worker, side, branch, key)
        count += 1
    report(args.out_dir)


if __name__ == "__main__":
    asyncio.run(main())
