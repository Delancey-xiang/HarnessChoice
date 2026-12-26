"""Offline Train 2 entry tests. All cells, checkouts and outputs are temporary."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

import train2
from step2a1 import BRANCHES, ClaudeCode, Snapshot, write


class Train2Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.pro = root / "pro"
        self.source = self.pro / "h0-train2-probe"
        self.source.mkdir(parents=True)
        self.output = self.pro / "step2a1-train2"
        self.h0 = ClaudeCode().snapshot
        self.h0.save(root / "H0.json")
        self.key = root / "dummy"
        self.key.write_text("stub-key")
        self.tasks = [f"project-{i}" for i in range(10)]
        (self.source / "train2.txt").write_text("\n".join(self.tasks))
        self.config = yaml.safe_load((train2.HERE / "step2a1.yaml").read_text())

    def cell(self, role, i):
        task = "swebench-pro/" + self.tasks[i - 1]
        folder = self.source / "runs" / role / f"{i:02}"
        traces = folder / "example/trajectories"
        traces.mkdir(parents=True)
        verifier = {"type": "SWEBenchProVerifier", "official_evaluation_performed": True,
                    "resolved": False}
        raw = {"task": {"task_id": task, "question": "example"}, "messages": [verifier],
               "metrics": {"resolved": 0.0}}
        write(traces / "000002-test.json", {"snapshot_id": self.h0.id, "trajectories": [raw]})
        write(folder / "cell.json", {
            "role": role, "index": i, "model": self.config["target_models"][role],
            "task": task, "snapshot": self.h0.id, "native_run": "path/example",
            "official_resolved": False, "official_evaluation_performed": True,
            "rate_limit": False, "end": "max_turns",
        })

    async def test_incomplete_probe_has_no_side_effects(self):
        self.cell("S", 7)
        (self.source / "runs/L/07").mkdir(parents=True)
        await train2.main(self.pro)
        with self.assertRaisesRegex(SystemExit, "20 completed"):
            await train2.main(self.pro, self.pro / "absent-key")
        self.assertFalse(self.output.exists())

    async def test_train2_prompts_and_branches_with_stub_worker(self):
        for role in "SL":
            for index in range(1, 11):
                self.cell(role, index)
        await train2.main(self.pro)
        self.assertFalse(self.output.exists())
        prompts = []

        async def ask(agent, prompt):
            prompts.append(prompt)
            if "Select one of five" in prompt:
                self.assertIn("Train 2", prompt)
                return '<CHOICE>{"label":"A","reason":"test"}</CHOICE>'
            return "recorded diagnosis"

        async def edit(agent, directory, prompt):
            prompts.append(prompt)
            self.assertEqual(prompt.count("resolved=0"), 10)
            paths = {"skill": "skills/x/SKILL.md", "tool": ".mcp.json",
                     "agent": "agents/x.md", "hook": "hooks/x.sh"}
            path = next((p for c, p in paths.items() if f"this branch: {c}." in prompt),
                        "CLAUDE.md")
            self.assertEqual(agent.config.approve_checkout_mcp, path == ".mcp.json")
            dest = directory / path
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_text('{"mcpServers":{"example":{}}}' if path == ".mcp.json" else "test")
            return ('<MANIFEST>{"failure_evidence":["test"],"root_cause":"test",'
                    '"targeted_fix":"test"}</MANIFEST>')

        with patch.object(ClaudeCode, "ask", ask), patch.object(ClaudeCode, "edit", edit):
            await train2.main(self.pro, self.key)
        self.assertEqual(len(prompts), 38)
        self.assertFalse(any("429" in p or "Train 1" in p or "L05's" in p for p in prompts))
        for role in "SL":
            self.assertTrue((self.output / role / "selection.json").is_file())
            for name in BRANCHES:
                path = self.output / role / "branches" / name / "snapshot.json"
                self.assertEqual(Snapshot.load(path).parent_id, self.h0.id)
