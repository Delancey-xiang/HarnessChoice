"""Tests for SWE-bench Pro base-commit patch capture."""

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from flashrsi.integrations.swe_bench_pro import _CaptureAgent, _capture_command


class CaptureCommandTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.repo = root / "repo"
        self.repo.mkdir()
        self.logs = root / "logs"

        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")

        (self.repo / "a.txt").write_text("base\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD").decode().strip()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo)

    def capture(self):
        subprocess.run(
            ["sh", "-c", _capture_command(self.base, str(self.logs))],
            cwd=self.repo,
            check=True,
        )
        return (self.logs / "model.patch").read_bytes()

    def test_uncommitted_matches_original(self):
        (self.repo / "a.txt").write_text("changed\n")
        (self.repo / "new.txt").write_text("new\n")

        self.git("add", "-A")
        expected = self.git("diff", "--cached")
        self.git("reset", "-q")

        self.assertTrue(expected)
        self.assertEqual(self.capture(), expected)

    def test_committed_patch_is_preserved(self):
        self.git("checkout", "-qb", "feature")
        (self.repo / "a.txt").write_text("changed\n")
        self.git("commit", "-qam", "first")

        (self.repo / "new.txt").write_text("new\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "second")

        expected = self.git("diff", self.base, "HEAD")
        self.assertTrue(expected)
        self.assertEqual(self.git("diff", "--cached"), b"")
        self.assertEqual(self.capture(), expected)

        (self.repo / "extra.txt").write_text("extra\n")
        patch_bytes = self.capture()
        self.assertIn(b"+changed", patch_bytes)
        self.assertIn(b"+new", patch_bytes)
        self.assertIn(b"+extra", patch_bytes)

    def test_no_changes_produces_empty_patch(self):
        self.assertEqual(self.capture(), b"")
        (self.repo / "a.txt").write_text("temp\n")
        (self.repo / "a.txt").write_text("base\n")
        self.assertEqual(self.capture(), b"")


class CaptureAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_capture_agent_records_base_commit_before_run(self):
        calls = []

        async def fake_exec(command, **kwargs):
            calls.append((command, kwargs))
            if "rev-parse --show-toplevel" in command:
                return SimpleNamespace(return_code=0, stdout="/app\n")
            if "rev-parse --verify HEAD" in command:
                return SimpleNamespace(return_code=0, stdout="deadbeef1234\n")
            return SimpleNamespace(return_code=0, stdout="")

        env = SimpleNamespace(
            exec=fake_exec,
            download_file=AsyncMock(),
            scoped_exec_env=lambda _values: _NoopContext(),
        )
        agent = object.__new__(_CaptureAgent)
        agent.logs_dir = Path("/tmp/fake-logs")

        with patch("flashrsi.integrations.swe_bench_pro._SnapshotAgent.setup", AsyncMock()):
            await _CaptureAgent.setup(agent, env)

        self.assertEqual(agent.working_dir, "/app")
        self.assertEqual(agent.base_commit, "deadbeef1234")

        with patch("flashrsi.integrations.swe_bench_pro._SnapshotAgent.run", AsyncMock()):
            await _CaptureAgent.run(agent, "solve", env, None)

        capture_cmd, capture_kwargs = calls[-1]
        self.assertEqual(capture_cmd, _capture_command("deadbeef1234"))
        self.assertEqual(capture_kwargs.get("cwd"), "/app")
        env.download_file.assert_awaited_once_with(
            "/logs/agent/model.patch", Path("/tmp/fake-logs/model.patch")
        )


class _NoopContext:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
