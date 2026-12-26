import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import probe


class ProbeTest(unittest.TestCase):
    def test_three_observed_bad_hook_shapes(self):
        from load_check import check_hooks

        for hooks in ({"Stop": {"command": ["/bin/sh", "-c"]}},
                      {"Stop": [{"command": "bash hooks/stop.sh"}]},
                      [{"hook": "Stop", "command": "bash hooks/stop.sh"}]):
            with self.subTest(hooks=hooks):
                file = SimpleNamespace(content=json.dumps({"hooks": hooks}))
                snapshot = SimpleNamespace(files={"hooks/hooks.json": file},
                                           _export=lambda full: nullcontext("/tmp/plugin"))
                checks, error = check_hooks(snapshot, Path.cwd(), "offline")
                self.assertFalse(checks)
                self.assertTrue(error)

    def test_missing_hook_script_is_not_a_block_decision(self):
        row = {"status": "passed", "loaded": {"hook": True}, "hook_checks": [
            {"exit": 2, "stderr": "python3: can't open file '/app/hooks/verify_before_stop.py': [Errno 2] No such file or directory"}
        ]}
        probe.check_hook_paths(row)
        self.assertEqual(row["status"], "load_failed")
        self.assertFalse(row["loaded"]["hook"])
        normal = {"status": "passed", "loaded": {"hook": True}, "hook_checks": [
            {"exit": 2, "stderr": "Run verification before finishing."}
        ]}
        probe.check_hook_paths(normal)
        self.assertEqual(normal["status"], "passed")

    @patch("probe.subprocess.run")
    def test_offline_only_and_resume(self, docker):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            compose = root / "compose.yaml"
            compose.write_text("services: {main: {volumes: ['/cache:/opt/wheels:ro']}}")
            for role in "SL":
                for name in probe.BRANCHES:
                    branch = root / role / "branches" / name
                    branch.mkdir(parents=True)
                    status = "accepted" if name == "T-only" else "empty"
                    (branch / "review.json").write_text(json.dumps({"status": status}))
            docker.return_value.stdout = "\n".join(json.dumps({
                "role": role, "branch": "T-only", "status": "passed",
                "changes": ["servers/tool.py"], "plugin_errors": [],
                "loaded": {"tool": True} if role == "S" else {},
                "servers": [{"status": "connected", "tools": ["ping"]}] if role == "S" else [],
            }) for role in "SL")
            probe.run(root, "swebench-pro/sample", compose)
            probe.run(root, "swebench-pro/sample", compose)
            docker.assert_called_once()
            command = docker.call_args.args[0]
            for arg in ("--network=none", "--pull=never", "ghcr.io/scaleapi/swe-bench_pro-v2:sample"):
                self.assertIn(arg, command)
            self.assertFalse(any("/probe/S/All" in arg for arg in command))
            for role, expected in [("S", "passed"), ("L", "load_failed")]:
                branches = root / role / "branches"
                self.assertEqual(json.loads((branches / "T-only/load.json").read_text())["status"], expected)
                self.assertEqual(json.loads((branches / "All/load.json").read_text())["status"], "empty")


if __name__ == "__main__":
    unittest.main()
