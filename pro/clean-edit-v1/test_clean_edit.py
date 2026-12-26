"""Offline tests with real snapshots and simulated Claude Code responses."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flashrsi.core import Snapshot, Trajectory

import load_check as loader
import run


class Design(unittest.TestCase):
    def test_rotations_and_shared_evidence(self):
        self.assertIn('briefly state why you chose this component', run.prompt('Choose-One-1', 'S', run.BRANCHES['Choose-One-1'], preview=True))
        self.assertNotIn('briefly state why you chose this component', run.prompt('All-1', 'S', run.BRANCHES['All-1'], preview=True))
        self.assertNotIn('briefly state why you chose this component', run.prompt('P-only', 'S', run.BRANCHES['P-only'], preview=True))
        self.assertEqual(len(set(run.JOBS)), 66)
        for branch, order in run.BRANCHES.items():
            text = run.prompt(branch, "S", order)
            rules = text.split("edit is refused:\n")[1].splitlines()[0]
            code = branch[0] if branch.endswith("-only") else ("PSHTA", "HATSP", "ATSPH")[int(branch[-1]) - 1]
            self.assertEqual("".join(k[0].upper() for k in json.loads(rules)), code)
            self.assertEqual(rules, json.dumps({k: run.RULES[k] for k in order}))
            evidence = text.split("LAYERED EVIDENCE:\n")[1].split("\n", 1)[1]
            self.assertEqual(evidence, f"\n{run.RUNTIME}\n\nTRAINING OBSERVATIONS:\n{run.facts('S')}\n")
            self.assertIn("<MANIFEST>", text)
            if branch.endswith("-only"):
                self.assertIn(f"Editable scope: Edit or create files only within the {order[0]} "
                              "component. config is read-only.\n\nRuntime environment", text)
        self.assertIn(run.facts("L"), run.prompt("T-only", "L", ("tool",)))

    def test_worker(self):
        for branch, order in run.BRANCHES.items():
            config = run.worker_config("ds", order, "dummy")
            self.assertEqual(config["timeout"], 3600)
            self.assertEqual(config["approve_checkout_mcp"], branch.startswith(("All-", "Choose-One-", "T-only")))
            self.assertEqual(config["tools"], ["Read", "Glob", "Grep", "Write", "Edit"])
            self.assertEqual(config["allowed_tools"], config["tools"])

    def test_whitelist(self):
        valid = {"CLAUDE.md": "prompt", "skills/foo/SKILL.md": "skill", "skills/foo/extra.md": "skill",
                 "hooks/hooks.json": "hook", "hooks/bin/test.py": "hook", ".mcp.json": "tool",
                 "servers/foo/main.py": "tool", "agents/demo.md": "agent"}
        for path, name in valid.items():
            self.assertEqual(run.component_for_path(path), name)
        run.validate(valid, SimpleNamespace(files=valid), "All-1", run.RULES)
        for path in ("output-styles/a.md", "commands/a.md", ".lsp.json", "settings.json",
                     ".claude-plugin/plugin.json", "agents/foo/bar.md", "skills/foo.md",
                     "hooks/../foo", "servers//foo", "CLAUDE.md/extra", "skills/foo/extra.md"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                run.validate([path], SimpleNamespace(files={path: None}), "All-1", run.RULES)

    def test_scope_and_cumulative_lock(self):
        paths = ["CLAUDE.md", "agents/demo.md"]
        with self.assertRaises(ValueError):
            run.validate(paths, None, "Choose-One-2", run.RULES)
        with self.assertRaises(ValueError):
            run.validate(paths, None, "P-only", ["prompt"])
        for switched in (paths, paths[1:]):
            with self.assertRaises(ValueError):
                run.validate(switched, None, "All-1", ["prompt"], repair=True)
        run.validate(paths, None, "All-1", ["prompt", "agent"], repair=True)


class Offline(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(patch.object(tempfile, "tempdir", directory.name))
        self.h0 = Snapshot.load(run.H0)

    def test_component_coverage(self):
        self.assertFalse(loader.complete(set(), {}))
        self.assertFalse(loader.complete({"tool"}, {}))
        self.assertFalse(loader.complete({"hook", "tool"}, {"hook": True}))
        self.assertFalse(loader.complete({"tool"}, {"tool": False}))
        self.assertTrue(loader.complete({"tool"}, {"tool": True}))

    def agent_snapshot(self, path, content):
        with self.h0.check_out() as checkout:
            (checkout / "agents").mkdir(exist_ok=True)
            (checkout / path).write_text(content)
            return self.h0.commit(checkout)

    def test_plugin_names(self):
        paths = ["skills/verify/extra.md", "agents/Explore.md"]
        snapshot = self.agent_snapshot("agents/Explore.md", "---\nname: Explore\ndescription: Explore code\n---\n")
        for prefix, passed in (("", False), ("flashrsi:", True)):
            init = dict(skills=[prefix + "verify"], agents=[prefix + "Explore"])
            trace = Trajectory(messages=[dict(type="SystemMessage", subtype="init", data=init)])
            row = loader.assess(snapshot, paths, trace, [])
            self.assertEqual(row["loaded"], dict(skill=passed, agent=passed))
            self.assertEqual(row["status"] == "passed", passed)

    def test_registered_agent_frontmatter(self):
        path = "agents/default.md"
        init = dict(agents=["flashrsi:default"])
        trace = Trajectory(messages=[dict(type="SystemMessage", subtype="init", data=init)])
        for content, valid in (("No frontmatter", False),
                               ("---\nname: default\ndescription: foo: bar\n---\n", False),
                               ("---\nname: default\ndescription: Verify code\n---\n", True)):
            with self.subTest(content=content):
                row = loader.assess(self.agent_snapshot(path, content), [path], trace, [])
                self.assertIs(row["agent_frontmatter_ok"], valid)
                self.assertIs(row["loaded"]["agent"], valid)
                self.assertEqual(row["status"], "passed" if valid else "load_failed")
                if not valid:
                    self.assertIn(path, row["agent_frontmatter_errors"][0])

    async def probe(self, path, data, messages=()):
        with self.h0.check_out() as checkout:
            (checkout / path).write_text(data)
            self.h0.commit(checkout).save(self.root / "snapshot.json")
        run.write(self.root / "target-runtime.json", run.target_config("S", self.h0))
        with patch.object(run.ClaudeCode, "run", return_value=Trajectory(messages=messages)):
            return await loader.probe(self.root, SimpleNamespace(server_port=1, requests=[]))

    async def test_bad_json(self):
        for path in ("hooks/hooks.json", ".mcp.json"):
            row = await self.probe(path, "{")
            self.assertEqual(row["status"], "load_failed")
            self.assertIn("JSONDecodeError", row["error"])
            (self.root / "snapshot.json").unlink()

    async def test_hook_timeout(self):
        hooks = {"hooks": {"Stop": [{"hooks": [{"command": "test"}]}]}}
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("test", 30)):
            row = await self.probe("hooks/hooks.json", json.dumps(hooks))
        self.assertEqual(row["status"], "load_failed")
        self.assertIn("TimeoutExpired", row["error"])

    def test_missing_hook_script(self):
        row = dict(status="passed", loaded={"hook": True},
                   hook_checks=[{"exit": 2, "stderr": "python: can't open file missing.py"}])
        loader.check_hook_paths(row)
        self.assertEqual(row["status"], "load_failed")
        self.assertFalse(row["loaded"]["hook"])

    async def test_discovery_requires_tools(self):
        server = dict(name="demo", status="connected", tools=[])
        row = await self.probe(".mcp.json", '{"mcpServers":{"demo":{}}}', [dict(type="MCPStatus", servers=[server])])
        self.assertEqual(row["status"], "load_failed")

    async def test_repair_resume_and_report(self):
        root = self.root / "runs/ds/S/All-2"
        calls = []

        async def edit(agent, prompt, working_dir):
            calls.append(prompt)
            path = working_dir / "CLAUDE.md"
            if len(calls) == 2:
                self.assertEqual(path.read_text(), "first")
                self.assertFalse((working_dir / ".mcp.json").stat().st_mode & 0o222)
                self.assertIn("exact error", prompt)
                self.assertIn('{"prompt": ["CLAUDE.md"]}', prompt)
            path.write_text("first" if len(calls) == 1 else "fixed")
            manifest = dict(failure_evidence=[], root_cause="x", targeted_fix="y", changes=[dict(path="CLAUDE.md")])
            return Trajectory(output=f"<MANIFEST>{json.dumps(manifest)}</MANIFEST>")

        def load(folders):
            folder, = folders
            status = "passed" if folder.name == "repaired" else "load_failed"
            run.write(folder / "load.json", dict(status=status, error="exact error"))

        with patch.object(run.ClaudeCode, "_run", edit), patch.object(loader, "run", side_effect=load) as probe:
            for _ in range(2):
                await run.job(root, self.h0, "ds", "S", "All-2", "offline")
            self.assertEqual(len(calls), 2)
            self.assertEqual(probe.call_count, 2)
            (root / "repaired/load.json").unlink()
            await run.job(root, self.h0, "ds", "S", "All-2", "offline")
            self.assertEqual(probe.call_count, 3)
            self.assertEqual(len(calls), 2)
        self.assertEqual(run.read(root / "first/review.json")["components"], ["prompt"])
        self.assertEqual(run.read(root / "repaired/review.json")["status"], "accepted")
        run.report(self.root)
        self.assertIn("| All | 1 | 1 | 0 | 1 |", (self.root / "REPORT.md").read_text())
        self.assertFalse(run.needs_repair({"status": "declined"}, {"status": "load_failed"}))
        self.assertFalse(run.needs_repair({"status": "accepted"}, {"status": "passed"}))
