"""Run on the experiment server. No model calls, no scoring."""
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import run_stage1 as base
from flashrsi.core import Snapshot

import experiment as exp
from observe import observe, issue
from run22 import pending


class PlanTests(unittest.TestCase):
    def test_plan(self):
        plan = list(exp.jobs())
        self.assertEqual(len(plan), 456)
        self.assertEqual(len(plan), len(set(plan)))
        self.assertEqual(Counter((j.model, j.branch) for j in plan),
                         Counter({(m, b): len(exp.TASKS) for m in exp.ROLES for b in exp.BRANCHES}))
        self.assertNotIn(("train2", 10), exp.TASKS)
        first = list(exp.smoke())
        self.assertEqual({(j.model, j.branch) for j in first},
                         {(m, b) for m in exp.ROLES for b in ("T-S", "T-L")})
        self.assertTrue(set(first) <= set(plan))
        self.assertEqual(sum(j.branch in exp.TOOLS for j in plan), 10 * len(exp.TASKS))

    def test_plain_and_routed(self):
        h0 = Snapshot.load(base.H0_PATH)
        for model in exp.ROLES:
            for b, routed in (("H0", "H0+R"), ("T-S", "T-S+R"), ("T-L", "T-L+R"),
                              ("A-only", "A+R"), ("S-only", "S+R")):
                plain = h0 if b == "H0" else exp.candidate(model, b)[0]
                with_r = exp.candidate(model, routed)[0]
                self.assertEqual(plain.changed_paths(with_r), ("CLAUDE.md",))
                self.assertEqual(with_r.files["CLAUDE.md"].content.decode(), exp.ROUTE)

    def test_crossed_tool_permissions(self):
        for model, label in exp.ROLES.items():
            for source, server in (("S", "harness"), ("L", "verify-tools")):
                snap, runtime = exp.candidate(model, "T-" + source)
                self.assertEqual(runtime["llm"]["model_name"], base.MODELS[model]["model_name"])
                self.assertEqual(runtime["llm"]["max_retries"], 6)
                self.assertIn(f"mcp__{server}__*", runtime["allowed_tools"])
                self.assertEqual(snap.id, exp.candidate(model, "T-" + source + "+R")[0].parent_id)
                self.assertNotIn("api_key", runtime["llm"])


    def test_resume(self):
        job = next(exp.smoke())
        with TemporaryDirectory() as tmp, patch.object(exp, "ROOT", Path(tmp)):
            self.assertEqual(list(pending([job])), [job])
            job.out.mkdir(parents=True)
            with self.assertRaises(RuntimeError):
                list(pending([job]))
            base.write(job.out / "cell.json", {"issue": None})
            self.assertEqual(list(pending([job])), [])
            base.write(job.out / "cell.json", {"issue": "rate limit"})
            with self.assertRaises(RuntimeError):
                list(pending([job]))


class Observations(unittest.TestCase):
    def test_extension_attribution(self):
        init = {"agents": ["Explore", "flashrsi:worker"], "skills": ["flashrsi:check"]}
        check = dict(init, loaded=dict(agent=True, skill=True, prompt=True, hook=True), changes=[])
        messages = [
            {"type": "RunInput", "system_prompt": {"append": exp.ROUTE}},
            {"type": "SystemMessage", "subtype": "init", "data": init},
            {"type": "SystemMessage", "subtype": "hook_started"},
            {"type": "SystemMessage", "subtype": "hook_response",
             "data": {"hook_event": "Stop", "exit_code": 2}},
        ]
        for i, (tool, inputs) in enumerate([
            ("Agent", {"subagent_type": "Explore"}), ("Agent", {"subagent_type": "flashrsi:worker"}),
            ("Skill", {"skill": "flashrsi:check"}),
        ]):
            messages += [{"type": "AssistantMessage", "content": [
                {"type": "ToolUseBlock", "id": i, "name": tool, "input": inputs}]},
                {"type": "UserMessage", "content": [{"type": "ToolResultBlock", "tool_use_id": i}]}]
        obs = observe(messages, check, exp.ROUTE)
        self.assertEqual(obs["loaded"], check["loaded"])
        self.assertEqual(obs["success"], {"flashrsi:worker": 1, "flashrsi:check": 1})
        self.assertEqual(obs["hook_exits"], {"2": 1})

    def test_named_tool_results(self):
        server = {"name": "harness", "status": "connected", "tools": ["verify"]}
        messages = [{"type": "MCPStatus", "servers": [server]}]
        for i, name in enumerate(["mcp__harness__verify", "mcp__plugin_flashrsi_harness__verify",
                                  "mcp__else__verify", "Bash"]):
            messages += [{"type": "AssistantMessage", "parent_tool_use_id": "agent",
                          "content": [{"type": "ToolUseBlock", "id": str(i), "name": name}]},
                         {"type": "UserMessage", "content": [{"type": "ToolResultBlock",
                          "tool_use_id": str(i), "is_error": i == 0}]}]
        check = dict(loaded={"tool": True}, changes=[".mcp.json"], servers=[server])
        c = observe(messages, check, "")
        self.assertTrue(c["loaded"]["tool"])
        self.assertEqual(c["attempts"], {"verify": 2})
        self.assertEqual(c["success"], {"verify": 1})
        self.assertEqual(c["counts"], {"error": 1, "subagent": 1})
        self.assertFalse(observe([], check, "")["observed"])

    def test_timeout_and_gate(self):
        row = dict(status="error", timeout=True, end="completed", rate_limit=False,
                   permission_denials=[], official_evaluation_performed=True,
                   official_resolved=False, components=dict(loaded={"tool": True}, observed=True))
        self.assertIsNone(issue(row))
        for change in [dict(rate_limit=True), dict(official_resolved=None),
                       dict(timeout=False), dict(permission_denials=["mcp__harness__verify"])]:
            self.assertIsNotNone(issue({**row, **change}))


if __name__ == "__main__":
    unittest.main()
