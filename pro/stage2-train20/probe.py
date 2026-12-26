"""Load the frozen branches with the existing loopback fixture in a cached task image."""

import json
import subprocess
from pathlib import Path

import yaml


BRANCHES = ("All", "Choose-One", "P-only", "S-only", "H-only", "T-only", "A-only")
SCRIPT = """set -eu
uv=/opt/flashrsi-lite/bin/uv
venv=/opt/flashrsi-lite/venv
"$uv" venv --python 3.12 --managed-python "$venv"
"$uv" pip install --python "$venv/bin/python" PyYAML==6.0.3 claude-agent-sdk==0.2.153
if [ -d /app/.git ]; then cd /app; else cd /testbed; fi
exec "$venv/bin/python" -B /probe/step2a2_load.py
"""


def check_hook_paths(row):
    # Exit 2 can mean an intentional Stop block or Python failing to open the script.
    for check in row.get("hook_checks", []):
        if check["exit"] == 2 and "can't open file" in check["stderr"]:
            row["loaded"]["hook"] = False
            row["status"] = "load_failed"
            row["error"] = check["stderr"].strip()


def run(root: Path, task: str, compose: Path, folders=None):
    pro = root.resolve().parent
    fixtures = pro / "step2a2-train42/load-input"
    pending = {}
    if folders is None:
        folders = {(r, n): root / r / "branches" / n for r in "SL" for n in BRANCHES}
    for (role, name), folder in folders.items():
        result = folder / "load.json"
        if result.exists():
            continue
        status = json.loads((folder / "review.json").read_text())["status"]
        if status == "accepted":
            pending[role, name] = folder
        else:
            result.write_text(json.dumps({"role": role, "branch": name, "status": status}) + "\n")
    if not pending:
        return

    image = "ghcr.io/scaleapi/swe-bench_pro-v2:" + task.removeprefix("swebench-pro/")
    command = ["docker", "run", "--rm", "--pull=never", "--network=none", "--entrypoint", "sh"]
    command += ["-v", f"{pro.parent}/src:/source:ro"]
    command += ["-v", f"{Path(__file__).with_name('load_check.py')}:/probe/step2a2_load.py:ro"]
    command += ["-v", f"{fixtures}/test_components.py:/probe/test_components.py:ro"]
    for volume in yaml.safe_load(compose.read_text())["services"]["main"]["volumes"]:
        command += ["-v", volume]
    for (role, name), folder in pending.items():
        command += ["-v", f"{folder.resolve()}:/probe/{role}/{name}:ro"]
    for setting in (
        "UV_PYTHON_INSTALL_DIR=/opt/managed", "UV_PYTHON_DOWNLOADS=never",
        "UV_OFFLINE=1", "UV_NO_INDEX=1", "UV_FIND_LINKS=/opt/wheels", "UV_LINK_MODE=copy",
        "PYTHONPATH=/source:/probe", "DISABLE_TELEMETRY=1", "DISABLE_NONESSENTIAL_TRAFFIC=1",
    ):
        command += ["-e", setting]
    process = subprocess.run(command + [image, "-ec", SCRIPT], stdout=subprocess.PIPE,
                             text=True, check=True, timeout=1200)
    for line in process.stdout.splitlines():
        if not line.startswith("{"):
            continue
        row = json.loads(line)
        folder = pending.pop((row["role"], row["branch"]))
        check_hook_paths(row)
        # A server file alone cannot register a tool. Require actual tool discovery.
        tool = any(p == ".mcp.json" or p.startswith("servers/") for p in row["changes"])
        if tool:
            row["loaded"]["tool"] = row["loaded"].get("tool", False) and any(
                s["status"] == "connected" and s.get("tools") for s in row["servers"]
            )
        if row["plugin_errors"] or not all(row["loaded"].values()):
            row["status"] = "load_failed"
        row["image"] = image
        (folder / "load.json").write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
    if pending:
        raise RuntimeError(f"Missing offline probe results for {list(pending)}")
