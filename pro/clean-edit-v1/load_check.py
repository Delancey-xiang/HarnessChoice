"""Offline Claude Code probe. Pass candidate directories as arguments or a JSON array."""
import json
import os
import re
import subprocess
import sys
import threading
from http.server import HTTPServer
from pathlib import Path

import yaml
from flashrsi.agents.claude_code import ClaudeCode
from flashrsi.core import Snapshot

PRO = Path("/home/vipuser/swe-step0/pro")
TRAIN = PRO / "h0-train2-probe"
TASK = (TRAIN / "train2.txt").read_text().splitlines()[3] if TRAIN.exists() else ""
IMAGE = "ghcr.io/scaleapi/swe-bench_pro-v2:" + TASK
SCRIPT = """export UV_PYTHON_INSTALL_DIR=/opt/managed UV_PYTHON_DOWNLOADS=never UV_OFFLINE=1
export UV_NO_INDEX=1 UV_FIND_LINKS=/opt/wheels UV_LINK_MODE=copy
export PYTHONPATH=/source:/probe DISABLE_TELEMETRY=1 DISABLE_NONESSENTIAL_TRAFFIC=1
uv=/opt/flashrsi-lite/bin/uv
venv=/opt/flashrsi-lite/venv
"$uv" venv --python 3.12 --managed-python "$venv"
"$uv" pip install --python "$venv/bin/python" PyYAML==6.0.3 claude-agent-sdk==0.2.153
if [ -d /app/.git ]; then cd /app; else cd /testbed; fi
exec "$venv/bin/python" -BP -c 'import asyncio, load_check; asyncio.run(load_check.batch())' "$@"
"""


def component_for_path(path):
    if any(part in ("", ".", "..") for part in path.split("/")) or "\\" in path:
        return None
    for pattern, name in ((r"CLAUDE\.md", "prompt"), (r"skills/[^/]+/.+", "skill"),
                          (r"hooks/.+", "hook"), (r"\.mcp\.json|servers/.+", "tool"),
                          (r"agents/[^/]+\.md", "agent")):
        if re.fullmatch(pattern, path):
            return name


def check_agent_frontmatter(snapshot, paths):
    errors = []
    for path in paths:
        if component_for_path(path) != "agent":
            continue
        try:
            lines = snapshot.files[path].content.decode("utf-8", errors="replace").splitlines()
            if not lines or lines[0].strip() != "---":
                errors.append(f"{path}: missing YAML frontmatter")
                continue
            end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
            if end is None:
                errors.append(f"{path}: missing closing ---")
                continue
            data = yaml.safe_load("\n".join(lines[1:end]))
        except (yaml.YAMLError, UnicodeDecodeError, KeyError) as exc:
            errors.append(f"{path}: {type(exc).__name__}: {str(exc).splitlines()[0]}")
            continue
        if not isinstance(data, dict):
            errors.append(f"{path}: frontmatter must be a mapping")
            continue
        for key in ("name", "description"):
            if not isinstance(data.get(key), str) or not data[key].strip():
                errors.append(f"{path}: {key} must be a non-empty string")
    return not errors, errors


def check_hooks(snapshot):
    hooks = json.loads(snapshot.files["hooks/hooks.json"].content)["hooks"]
    if not isinstance(hooks, dict) or not all(isinstance(v, list) for v in hooks.values()):
        raise ValueError("hooks must map events to matcher groups")
    checks, cwd = [], Path.cwd()
    with snapshot._export(full=True) as plugin:
        env = dict(os.environ, CLAUDE_PLUGIN_ROOT=str(plugin), CLAUDE_PROJECT_DIR=str(cwd))
        for event, groups in hooks.items():
            for group in groups:
                bash = "bash" in group.get("matcher", "").lower()
                payload = dict(session_id="probe-" + snapshot.id[:12], cwd=str(cwd),
                               hook_event_name=event, prompt="Offline component load check.",
                               tool_name="Bash" if bash else "Edit", stop_hook_active=False,
                               tool_input={"command": "git status --short"} if bash else
                               dict(file_path=str(cwd / "README.md"), old_string="a", new_string="b"),
                               tool_response=dict(stdout="", stderr="", exit_code=0))
                for hook in group["hooks"]:
                    command = hook["command"].removesuffix(" 2>/dev/null || true")
                    proc = subprocess.run(["/bin/sh", "-c", command], input=json.dumps(payload),
                                          capture_output=True, text=True, env=env, timeout=30)
                    checks.append(dict(event=event, exit=proc.returncode, stderr=proc.stderr[-1000:]))
    return checks


def check_hook_paths(row):
    errors = r"can't open file|not found|permission denied|syntaxerror|traceback|syntax error"
    for check in row.get("hook_checks", []):
        if check["exit"] not in (0, 2) or re.search(errors, check["stderr"], re.I):
            row["loaded"]["hook"] = False
            row.update(status="load_failed", error=check["stderr"].strip() or str(check))


def complete(actual, loaded):
    return actual == set(loaded) and bool(loaded) and all(loaded.values())


def assess(snapshot, paths, trace, requests):
    actual = {component_for_path(p) for p in paths}
    init = next((m["data"] for m in trace.messages if m.get("subtype") == "init"), {})
    mcp = next((m for m in trace.messages if m["type"] == "MCPStatus"), {})
    loaded = {}
    row = dict(status="load_failed", loaded=loaded, error=trace.error_message,
               plugin_errors=init.get("plugin_errors", []), servers=mcp.get("servers", []))
    if "prompt" in actual:
        prompt = snapshot.files["CLAUDE.md"].content.decode().strip()
        def system(blocks):
            return blocks if isinstance(blocks, str) else "\n".join(b.get("text", "") for b in blocks)
        loaded["prompt"] = bool(prompt) and any(prompt in system(r.get("system", "")) for r in requests)
    if "skill" in actual:
        expected = {p.split("/")[1] for p in paths if component_for_path(p) == "skill"}
        row["skills"] = init.get("skills", [])
        loaded["skill"] = all("flashrsi:" + n in row["skills"] for n in expected)
    if "agent" in actual:
        expected = {Path(p).stem for p in paths if component_for_path(p) == "agent"}
        row["agents"] = init.get("agents", [])
        registered = all("flashrsi:" + n in row["agents"] for n in expected)
        fm_ok, fm_errors = check_agent_frontmatter(snapshot, paths)
        row["agent_frontmatter_ok"] = fm_ok
        if fm_errors:
            row["agent_frontmatter_errors"] = fm_errors
        loaded["agent"] = registered and fm_ok
    if "hook" in actual:
        row["hook_checks"] = check_hooks(snapshot)
        loaded["hook"] = bool(row["hook_checks"])
        check_hook_paths(row)
    if "tool" in actual:
        config = json.loads(snapshot.files[".mcp.json"].content)
        required = config.get("mcpServers", config)
        active = {s["name"] for s in row["servers"] if s["status"] == "connected" and s.get("tools")}
        loaded["tool"] = isinstance(required, dict) and bool(required) and required.keys() <= active
        row["mcp_error"] = mcp.get("error")
    if trace.status == "finished" and not row["plugin_errors"] and complete(actual, loaded):
        row["status"] = "passed"
    elif not row["error"]:
        row["error"] = json.dumps({k: v for k, v in row.items() if v}, ensure_ascii=False)
    return row


async def probe(root, stub):
    try:
        snapshot = Snapshot.load(root / "snapshot.json")
        config = json.loads((root / "target-runtime.json").read_text())
        config.update(timeout=30, max_turns=1)
        config["llm"].update(api_key="offline-probe", base_url=f"http://127.0.0.1:{stub.server_port}", max_retries=0)
        agent = ClaudeCode(config)
        paths = agent.snapshot.changed_paths(snapshot)
        agent.update(snapshot)
        stub.requests.clear()
        trace = await agent.run("Offline load check: reply OK.", working_dir=Path.cwd())
        return assess(snapshot, paths, trace, stub.requests)
    except (subprocess.TimeoutExpired, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return dict(status="load_failed", loaded={}, error=f"{type(exc).__name__}: {exc}")


async def batch():
    from test_components import Fixture

    with HTTPServer(("127.0.0.1", 0), Fixture) as stub:
        stub.requests = []
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        try:
            for folder in sys.argv[1:]:
                print(json.dumps(await probe(Path(folder), stub)), flush=True)
        finally:
            stub.shutdown()


def run(folders):
    compose = TRAIN / "inputs" / TASK / "environment/docker-compose.yaml"
    volumes = yaml.safe_load(compose.read_text())["services"]["main"]["volumes"]
    volumes.extend([f"{PRO.parent}/src:/source:ro", f"{Path(__file__).resolve()}:/probe/load_check.py:ro",
                    f"{PRO}/step2a2-train42/load-input/test_components.py:/probe/test_components.py:ro"])
    mounts = [f"/probe/{i}" for i in range(len(folders))]
    volumes.extend(f"{Path(p).resolve()}:{m}:ro" for p, m in zip(folders, mounts))
    cmd = ["docker", "run", "--rm", "--pull=never", "--network=none", "--entrypoint", "sh"]
    for volume in volumes:
        cmd.extend(["-v", volume])
    output = subprocess.check_output(cmd + [IMAGE, "-ec", SCRIPT, "probe", *mounts], text=True, timeout=1200)
    rows = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
    for folder, row in zip(folders, rows, strict=True):
        temp = Path(folder) / "load.tmp"
        temp.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
        temp.replace(Path(folder) / "load.json")


if __name__ == "__main__" and len(sys.argv) > 1:
    args = sys.argv[1:]
    run(json.loads(args[0]) if len(args) == 1 and args[0].startswith("[") else args)
