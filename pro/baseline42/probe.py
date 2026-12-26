from one import MOUNTS, UV, TASKS
import subprocess, sys
from flashrsi.integrations._container_payload import _setup_script
cmd = ["docker", "run", "--rm", "--pull=never", "--network", "none", "--entrypoint", "sh"]
for mount in MOUNTS:
    cmd.extend(["-v", mount])
for key, value in UV.items():
    cmd.extend(["-e", f"{key}={value}"])
script = """cd /opt/flashrsi-lite
printf 'PyYAML==6.0.3\\nclaude-agent-sdk==0.2.153\\n' >requirements.txt
""" + _setup_script() + """
venv/bin/python -c 'import claude_agent_sdk, yaml'
venv/lib/python3.12/site-packages/claude_agent_sdk/_bundled/claude --version
"""
subprocess.run(cmd + [sys.argv[1], "-ec", script], check=True)

