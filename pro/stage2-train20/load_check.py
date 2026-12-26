"""Load Stage 2-1 candidates using the Train 1 container fixture."""

import asyncio
import json
import os
import re
import subprocess
import threading
from http.server import HTTPServer
from pathlib import Path

from flashrsi.agents.claude_code import ClaudeCode
from flashrsi.core import Snapshot


def extension_names(init, key):
    return [str(name) for name in init.get(key, ())]


def system_text(request):
    blocks = request.get("system", "")
    return "\n".join(block.get("text", "") for block in blocks) if isinstance(blocks, list) else blocks


def check_hooks(snapshot, cwd, session):
    definition = snapshot.files.get("hooks/hooks.json")
    if definition is None:
        return [], None
    hooks = json.loads(definition.content).get("hooks", {})
    if not hooks:
        return [], None
    if not isinstance(hooks, dict):
        return [], "hooks must map event names to matcher groups"
    reports = []
    with snapshot._export(full=True) as plugin:
        for event, groups in hooks.items():
            if not isinstance(groups, list):
                return [], f"{event} must contain a list of matcher groups"
            for group in groups:
                if "hooks" not in group:
                    return [], f"{event} group has no nested hooks list"
                for hook in group["hooks"]:
                    command = hook["command"].removesuffix(" 2>/dev/null || true")
                    tool = "Bash" if re.search(r"Bash|bash", group.get("matcher", "")) else "Edit"
                    payload = {
                        "session_id": session, "cwd": str(cwd), "hook_event_name": event,
                        "prompt": "Offline component load check.",
                        "tool_name": tool,
                        "tool_input": {"command": "git status --short"} if tool == "Bash"
                        else {"file_path": str(cwd / "README.md"), "old_string": "a", "new_string": "b"},
                        "tool_response": {"stdout": "", "stderr": "", "exit_code": 0},
                        "stop_hook_active": False,
                    }
                    run = subprocess.run(
                        ["/bin/sh", "-c", command], input=json.dumps(payload),
                        capture_output=True, text=True, cwd=cwd, timeout=30,
                        env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(plugin),
                             "CLAUDE_PROJECT_DIR": str(cwd)},
                    )
                    reports.append({"event": event, "exit": run.returncode, "stderr": run.stderr[-1000:]})
    return reports, None


async def probe(root, stub):
    snapshot = Snapshot.load(root / "snapshot.json")
    changes = json.loads((root / "review.json").read_text())["paths"]
    config = json.loads((root / "target-runtime.json").read_text())
    config.update(timeout=30, max_turns=1)
    config["llm"].update(
        api_key="offline-probe", base_url=f"http://127.0.0.1:{stub.server_port}", max_retries=0,
    )
    agent = ClaudeCode(config)
    agent.update(snapshot)
    stub.requests.clear()
    trajectory = await agent.run("Offline load check: reply OK.", working_dir=Path.cwd())
    init = next((event["data"] for event in trajectory.messages if event.get("subtype") == "init"), {})
    status = next((event for event in trajectory.messages if event["type"] == "MCPStatus"), {})
    servers = status.get("servers", init.get("mcp_servers", []))
    plugin_errors = init.get("plugin_errors", [])
    loaded = {}
    if "CLAUDE.md" in changes:
        prompt = snapshot.files["CLAUDE.md"].content.decode().strip()
        loaded["prompt"] = any(prompt in system_text(request) for request in stub.requests)
    if any(path.startswith(("skills/", "commands/")) for path in changes):
        expected = {Path(path).parent.name for path in changes if path.endswith("/SKILL.md")}
        loaded["skill"] = bool(expected) and expected <= {
            name.rsplit(":", 1)[-1] for name in extension_names(init, "skills")
        }
    if any(path.startswith("agents/") for path in changes):
        expected = {Path(path).stem for path in changes if path.startswith("agents/")}
        loaded["agent"] = expected <= {
            name.rsplit(":", 1)[-1] for name in extension_names(init, "agents")
        }
    hook_results, hook_error = check_hooks(snapshot, Path.cwd(), "step2a2-" + snapshot.id[:12])
    if any(path.startswith("hooks/") for path in changes):
        loaded["hook"] = bool(hook_results) and all(
            row["exit"] in (0, 2) and not re.search(
                r"not found|permission denied|syntaxerror|traceback|syntax error",
                row["stderr"], re.IGNORECASE,
            ) for row in hook_results
        )
    if ".mcp.json" in changes:
        required = json.loads(snapshot.files[".mcp.json"].content)["mcpServers"]
        active = {server["name"] for server in servers
                  if server["status"] == "connected" and server.get("tools")}
        loaded["tool"] = set(required) <= active
    return {
        "role": root.parts[-2], "branch": root.name, "snapshot": snapshot.id, "changes": changes,
        "status": "passed" if trajectory.status == "finished" and all(loaded.values()) else "load_failed",
        "error": trajectory.error_message or hook_error, "plugin_errors": plugin_errors, "loaded": loaded,
        "agents": extension_names(init, "agents"), "skills": extension_names(init, "skills"),
        "servers": servers, "mcp_error": status.get("error"), "hook_checks": hook_results,
        "native_hook_events": [
            {"subtype": event["subtype"], **event.get("data", {})}
            for event in trajectory.messages if str(event.get("subtype", "")).startswith("hook_")
        ],
    }


async def main():
    from test_components import Fixture

    root = Path("/probe")
    with HTTPServer(("127.0.0.1", 0), Fixture) as stub:
        stub.requests = []
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        try:
            for directory in sorted(root.glob("[SL]/*")):
                print(json.dumps(await probe(directory, stub), ensure_ascii=False), flush=True)
        finally:
            stub.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
