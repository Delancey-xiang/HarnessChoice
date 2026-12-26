"""Evaluate loadable Step 2A-1 candidates with the native Pro runner on Train 1 only."""

import argparse
import asyncio
import json
import os
import re
import shutil
import statistics
import time
from collections import Counter
from pathlib import Path

from flashrsi.core import Snapshot
from one import UV
from smoke import config, _evaluate, _prepare_evaluation
from summarize import summarize

BASE = Path(os.environ["B"])
ROOT = Path(__file__).resolve().parent
FROZEN = ROOT.parent / "step2a1-baseline42"
H_REPAIR = ROOT / "h-only-repair"
TASKS = (BASE / "train1.txt").read_text().splitlines()
COMPONENTS = ("prompt", "skill", "hook", "tool", "agent")


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def candidate_path(check):
    role, branch = check["role"], check["branch"]
    if check.get("repair"):
        assert (role, branch) == ("S", "H-only")
        return H_REPAIR / role / branch
    return FROZEN / role / "branches" / branch


def load_checks():
    rows = [json.loads(line) for line in (ROOT / "load.jsonl").read_text().splitlines()
            if line.startswith("{")]
    assert len(rows) == 14 and len(TASKS) == len(set(TASKS)) == 10
    assert all(r["snapshot"] == Snapshot.load(candidate_path(r) / "snapshot.json").id for r in rows)
    if (H_REPAIR / "load.json").is_file():
        repaired = read(H_REPAIR / "load.json")
        assert repaired["repair"] and repaired["status"] == "passed" and repaired["loaded"]["hook"]
        assert repaired["snapshot"] == Snapshot.load(candidate_path(repaired) / "snapshot.json").id
        rows = [repaired if (r["role"], r["branch"]) == ("S", "H-only") else r for r in rows]
    if any(row["branch"] == "T-only" and row["status"] != "passed" for row in rows):
        raise RuntimeError("T-only did not pass the task-container preflight")
    return rows


def cell_config(check, index, key):
    role, branch = check["role"], check["branch"]
    name = TASKS[index - 1]
    candidate = candidate_path(check)
    out = ROOT / "runs" / role / branch / f"{index:02d}"
    old_key = os.environ.get("DASHSCOPE_API_KEY")
    os.environ["DASHSCOPE_API_KEY"] = key
    try:
        cfg = config(role, "pro")
    finally:
        if old_key is None:
            del os.environ["DASHSCOPE_API_KEY"]
        else:
            os.environ["DASHSCOPE_API_KEY"] = old_key
    for field, value in read(candidate / "target-runtime.json").items():
        if field == "llm":
            cfg.agent.llm.update(value)
        else:
            cfg.agent[field] = value
    cfg.run.snapshot = str(candidate / "snapshot.json")
    cfg.run.output_dir = str(out)
    cfg.benchmark.data_path = str(BASE / "inputs" / name)
    cfg.agent.harbor.artifacts_dir = str(ROOT / "artifacts" / role / branch / f"{index:02d}")
    cfg.agent.harbor.environment_env = UV
    assert Path(cfg.benchmark.data_path, "environment/docker-compose.yaml").is_file()
    assert (BASE / "images" / f"{index}.ok").read_text().startswith("linux/amd64 ")
    assert (cfg.agent.max_turns, cfg.agent.timeout, cfg.agent.llm.max_retries) == (80, 3000, 6)
    return cfg, out, name


def observation(messages, snapshot, check):
    changed = {component for component, loaded in check["loaded"].items() if loaded}
    init = next((m["data"] for m in messages if m.get("subtype") == "init"), {})
    prompt = next((m.get("system_prompt", {}).get("append", "") for m in messages
                   if m["type"] == "RunInput"), "")
    skills = {name for name in init.get("skills", ()) if name.startswith("flashrsi:")}
    agents = {name for name in init.get("agents", ()) if name.startswith("flashrsi:")}
    hooks = [m["data"] for m in messages if m.get("subtype") == "hook_response"]
    servers = next((m.get("servers", ()) for m in reversed(messages)
                    if m["type"] == "MCPStatus" and "servers" in m), init.get("mcp_servers", ()))
    server_names = {s["name"] for s in servers if s["status"] == "connected"}
    loaded = {
        "prompt": bool(prompt.strip()),
        "skill": bool(skills),
        "hook": any(m.get("subtype") == "hook_started" for m in messages),
        "tool": bool(server_names),
        "agent": bool(agents),
    }
    if "tool" in changed:
        declared = json.loads(snapshot.files[".mcp.json"].content)["mcpServers"]
        loaded["tool"] = set(declared) <= server_names
    success = {b.get("tool_use_id") for m in messages if m["type"] == "UserMessage"
               for b in m.get("content", ()) if isinstance(b, dict)
               and b.get("type") == "ToolResultBlock" and not b.get("is_error")}
    calls = Counter()
    for message in messages:
        if message["type"] != "AssistantMessage":
            continue
        for block in message.get("content", ()):
            if block.get("type") != "ToolUseBlock" or block.get("id") not in success:
                continue
            name, inputs = block["name"], block.get("input", {})
            if name == "Skill" and inputs.get("skill") in skills:
                calls["skill"] += 1
            if name in {"Agent", "Task"} and inputs.get("subagent_type") in agents:
                calls["agent"] += 1
            if any(name.startswith(prefix) for server in server_names for prefix in
                   (f"mcp__{server}__", f"mcp__plugin_flashrsi_{server}__")):
                calls["tool"] += 1
    calls["hook"] = len(hooks)
    return {
        "changed": sorted(changed),
        "loaded": {c: loaded[c] for c in changed},
        "calls": {c: None if c == "prompt" else calls[c] for c in changed},
        "hook_errors": sum(hook.get("outcome") == "error" for hook in hooks),
        "mcp": sorted(server_names),
    }


def result_row(directory, check, index, elapsed):
    row = summarize(directory)
    raw = read(directory / "trajectories/000002-test.json")["trajectories"][0]
    messages = raw["messages"]
    verifier = next(m for m in messages if m["type"] == "SWEBenchProVerifier")
    snapshot = Snapshot.load(candidate_path(check) / "snapshot.json")
    row.update(role=check["role"], branch=check["branch"], index=index,
               components=observation(messages, snapshot, check), seconds=elapsed)
    archive = verifier.get("regrade_artifacts", {}).get("directory")
    if archive:
        log = Path(archive) / "verifier/test-stdout.txt"
        if log.is_file():
            tests = dict(re.findall(r"^(Required tests(?: that passed)?): (\d+)",
                                    log.read_text(errors="replace"), re.MULTILINE))
            if len(tests) == 2:
                row["tests"] = {"passed": int(tests["Required tests that passed"]),
                                "total": int(tests["Required tests"])}
    error = raw["error_message"] or ""
    text = " ".join([error] + [str(m.get("error") or "") for m in messages
                                if m["type"] == "AssistantMessage"])
    row["rate_limit"] = bool(re.search(r"\b429\b|rate_limit|Throttling", text, re.I))
    row["error"] = error
    return row


async def run_cell(check, index, key):
    cfg, out, name = cell_config(check, index, key)
    marker = out / "cell.json"
    if marker.exists():
        return read(marker)
    if out.exists():
        raise RuntimeError(f"Incomplete native run at {out}; review before any paid retry")
    memory_kib = int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0])
    if memory_kib < 2 * 1024**2 or shutil.disk_usage(ROOT).free < 15 * 1024**3:
        raise RuntimeError("Insufficient available memory or disk for the next task container")
    print("start", check["role"], check["branch"], f"{index:02d}", flush=True)
    begin = time.monotonic()
    directory, _ = await _evaluate(cfg)
    elapsed = round(time.monotonic() - begin, 2)
    (directory / "elapsed.txt").write_text(str(elapsed))
    row = result_row(directory, check, index, elapsed)
    assert row["task"] == "swebench-pro/" + name
    write(marker, row)
    print("done", check["role"], check["branch"], f"{index:02d}",
          row["official_resolved"], row["end"], elapsed, flush=True)
    return row


async def evaluate_queue(pending, key):
    for check, index in pending:
        role = check["role"]
        row = await run_cell(check, index, key)
        if row["rate_limit"]:
            raise RuntimeError(f"{role} {check['branch']} {index:02d} returned 429 after SDK retries")
        if not row["official_evaluation_performed"]:
            raise RuntimeError(f"{role} {check['branch']} {index:02d} has no official verdict")
        if check["branch"] == "T-only" and not row["components"]["loaded"].get("tool"):
            if re.search(r"MCP|ModuleNotFoundError|python.*not found", row["error"], re.I):
                raise RuntimeError(f"{role} T-only {index:02d} MCP runtime failure: {row['error']}")


async def evaluate_role(role, checks, key):
    own = [row for row in checks if row["role"] == role and row["status"] == "passed"]
    pending = [(row, index) for index in range(1, 11) for row in own]
    first = next(item for item in pending if item[0]["branch"] == "T-only" and item[1] == 2)
    pending.remove(first)
    await evaluate_queue([first, *pending], key)


async def track_role(role, checks, key):
    try:
        await evaluate_role(role, checks, key)
    except Exception as error:
        state = {"status": "stopped", "error": str(error)}
    else:
        state = {"status": "finished"}
    write(ROOT / f"{role}-exit.json", state)
    print(role, state["status"], state.get("error", ""), flush=True)
    return state


def mean(values):
    values = [x for x in values if x is not None]
    return round(statistics.mean(values), 3) if values else None


def summarize_stage(checks):
    rows = [read(path) for path in sorted(ROOT.glob("runs/*/*/*/cell.json"))]
    baseline = {}
    for role in "SL":
        for index in range(1, 11):
            native = next((BASE / "runs" / f"{role}{index:02d}").glob("*/elapsed.txt")).parent
            baseline[role, index] = summarize(native)
    variants = []
    for check in checks:
        role, branch = check["role"], check["branch"]
        matched = [r for r in rows if r["role"] == role and r["branch"] == branch]
        deltas = [r["turns"] - baseline[role, r["index"]]["turns"] for r in matched
                  if r["turns"] is not None and baseline[role, r["index"]]["turns"] is not None]
        variants.append({
            "role": role, "branch": branch, "load_status": check["status"],
            "completed": len(matched),
            "score": mean(r["final_score"] for r in matched),
            "resolved": sum(r["official_resolved"] is True for r in matched),
            "turns": mean(r["turns"] for r in matched), "paired_delta_turns": mean(deltas),
            "paired_turn_count": len(deltas),
            "changed_paths": check["changes"], "offline_loaded": check["loaded"],
            "loaded_runs": {c: sum(r["components"]["loaded"].get(c, False) for r in matched)
                            for c in check["loaded"]},
            "calls": {c: sum(r["components"]["calls"].get(c, 0) or 0 for r in matched)
                      if c != "prompt" else None for c in check["loaded"]},
            "terminations": dict(Counter(r["end"] for r in matched)),
            "hook_errors": sum(r["components"]["hook_errors"] for r in matched),
            "tool_error_results": sum(r["tool_error_results"] for r in matched),
            "known_fee_cny": round(sum(r["estimated_api_cny"] or 0 for r in matched), 4),
            "fee_missing_runs": sum(r["estimated_api_cny"] is None for r in matched),
        })
    return {"planned": 10 * sum(c["status"] == "passed" for c in checks), "rows": rows,
            "variants": variants, "known_fee_cny": round(sum(r["estimated_api_cny"] or 0 for r in rows), 4),
            "fee_missing_runs": sum(r["estimated_api_cny"] is None for r in rows)}


async def run(mode):
    checks = load_checks()
    if mode == "check":
        for check in checks:
            if check["status"] != "passed":
                continue
            cfg, _, name = cell_config(check, 2, "offline")
            target, benchmark = await _prepare_evaluation(cfg)
            assert target.snapshot.id == check["snapshot"]
            assert [t.task_id for t in benchmark.test] == ["swebench-pro/" + name]
        print("Prepared all passing variants through the native Train 1 evaluator.", flush=True)
        return
    if mode == "run":
        key = (Path.home() / ".swe-b42-key").read_text().strip()
        states = await asyncio.gather(*(track_role(role, checks, key) for role in "SL"))
        write(ROOT / "exit.json", dict(zip("SL", states, strict=True)))
    if mode == "repair-h":
        (check,) = [row for row in checks if row.get("repair")]
        key = (Path.home() / ".swe-b42-key").read_text().strip()
        started = time.monotonic()
        try:
            await evaluate_queue(((check, index) for index in range(1, 11)), key)
        except Exception as error:
            state = {"status": "stopped", "error": str(error)}
        else:
            state = {"status": "finished"}
        state["wall_seconds"] = round(time.monotonic() - started, 2)
        write(H_REPAIR / "exit.json", state)
        print("35B H-only", state["status"], state.get("error", ""), flush=True)
    result = summarize_stage(checks)
    write(ROOT / "summary.json", result)
    print(f"Scored {len(result['rows'])}/{result['planned']} planned cells.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "run", "repair-h", "report"))
    asyncio.run(run(parser.parse_args().mode))
