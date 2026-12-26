import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import extract_facts as facts


class SyntheticTests(unittest.TestCase):
    def render(self, subtype, question="Fix a bug."):
        trajectory = {
            "task": {"task_id": "example", "question": question},
            "error_message": "Claude Code timed out after 2970s",
            "messages": [
                {"type": "ResultMessage", "subtype": "success", "num_turns": 1},
                {"type": "ResultMessage", "subtype": subtype, "num_turns": 42,
                 "is_error": subtype != "success"},
            ],
        }
        verifier = {"regrade_artifacts": {"directory": "fake"}, "model_patch": ""}
        log = "Required tests: 2\nPassed tests: 5\nRequired tests that passed: 2\n"
        with patch.object(Path, "read_text", return_value=log):
            return facts.card(1, trajectory, verifier, [True, False, True])

    def test_outer_timeout_ignored(self):
        card = self.render("success")
        self.assertIn("end_turn (num_turns=42)", card)
        self.assertNotRegex(card.lower(), "timeout|timed out|2970s")
        self.assertIn("Required tests passed: 2/2", card)

    def test_task_summary_limit(self):
        card = self.render("success", "x" * 1401)
        self.assertIn("Task summary:\n" + "x" * 1400 + "\n... [truncated, total 1401 chars]", card)

    def test_max_turns(self):
        self.assertIn("Agent end state (r1): max_turns (num_turns=42)", self.render("error_max_turns"))
        self.assertEqual(facts.agent_end([])[0], "unknown")

    def test_missing_results_and_diagnostics(self):
        logs = {
            "test-stdout.txt": ("Required tests: 3\nPassed tests: 0\nRequired tests that passed: 0\n"
                                "Missing tests: ['a', 'b', 'c']\n"),
            "output.json": json.dumps({"tests": [{"name": "a", "status": "FAILED"},
                                                 {"name": "b", "status": "ERROR"}]}),
            "run-script-stderr.txt": "x" * 220 + " TLS handshake timeout\nbuild failed\n",
            "run-script-stdout.txt": "compile error",
        }
        with patch.object(Path, "read_text", autospec=True, side_effect=lambda p, **kw: logs[p.name]):
            lines = facts.outcome(Path("fake"), False)
            self.assertIn("  [FAILED] a", lines)
            self.assertIn("  [FAILED] b", lines)
            self.assertIn("  [no recorded result in output.json] c", lines)
            self.assertIn("TLS handshake timeout", lines[-2])
            self.assertLessEqual(len(lines[-2]), 180)
            self.assertIn("build failed", lines[-1])
            logs["run-script-stderr.txt"] = ""
            logs["output.json"] = '{"tests": []}'
            self.assertIn("compile error", facts.outcome(Path("fake"), False)[-1])

    def test_full_ledger(self):
        messages = [{"type": "TaskNotificationMessage"}]
        for i in range(50):
            name = "Bash" if 20 <= i < 23 else "Read"
            use = {"type": "ToolUseBlock", "id": str(i), "name": name, "input": {"command": "pytest"}}
            result = {"type": "ToolResultBlock", "tool_use_id": str(i), "is_error": i == 21,
                      "content": "\x1b[31mExit code 1\x1b[0m" if i == 21 else "ok"}
            messages.append({"type": "AssistantMessage", "parent_tool_use_id": "sub", "content": [use]})
            messages.append({"type": "UserMessage", "content": [result]})
        ledger = "\n".join(facts.ledger(messages, False))
        self.assertIn("Bash=3 (err=1), Read=47 (err=0)", ledger)
        self.assertIn("Agent=0 (err=0), TaskNotifications=1", ledger)
        messages[1]["content"][0]["name"] = "Agent"
        messages[2]["content"][0]["is_error"] = True
        self.assertIn("Agent=1 (err=1), TaskNotifications=1", facts.ledger(messages, False)[0])
        self.assertIn("pytest (x3)", ledger)
        self.assertIn("is_error: Exit code 1", ledger)
        self.assertNotIn("\x1b", ledger)

    def test_redaction(self):
        text = 'qwen3.5-plus-2026-04-20, "qwen3.5-flash" Qwen (QWEN3.8-abc)'
        self.assertEqual(facts.redact(text), '[REDACTED_MODEL], "[REDACTED_MODEL]" '
                                             '[REDACTED_MODEL] ([REDACTED_MODEL])')

    def test_patch(self):
        diff = "diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1 +1,2 @@\n-old\n+new\n+++extra\n"
        summary = "\n".join(facts.patch_summary(diff, True))
        self.assertIn("f (+2 / -1)", summary)
        self.assertNotIn("diff --git", summary)
        self.assertIn(diff.rstrip(), facts.patch_summary(diff, False))


class Train20Tests(unittest.TestCase):
    def test_all_runs(self):
        with patch.object(facts, "load_run", wraps=facts.load_run) as load:
            for model, expected in (("flash", (12, 33)), ("plus", (15, 49))):
                text, official, total, timeouts = facts.bundle(model)
                self.assertEqual((official, total), expected)
                self.assertEqual(timeouts, 0)
                self.assertNotIn("qwen", text.lower())
                ids = re.findall(r"^=== T(\d+) \|", text, re.M)
                self.assertEqual(ids, [f"{i:02}" for i in range(1, 21)])
                states = re.findall(r"^Agent end state.*", text, re.M)
                self.assertEqual(len(states), 20)
                self.assertNotRegex(" ".join(states).lower(), "timeout|2970s")
                for card in text.split("=== T")[1:]:
                    section = card.split("Key Bash commands")[1].split("\n\n")[0]
                    commands = section.splitlines()[1:]
                    self.assertLessEqual(len(commands), 4 if "r1=PASS" in card else 10)
                    self.assertTrue(all(len(line) <= 160 for line in commands))
                if model == "flash":
                    element = text.split("element-web-a692fe21", 1)[1].split("=== T11")[0]
                    calls = [s for s in element.splitlines() if s.startswith("  npx tsc --noEmit")]
                    self.assertEqual(len(calls), 3)
                    self.assertIn("error TS", calls[0])
                    self.assertIn("is_error: Exit code 2", calls[1])
                    self.assertIn("backgrounded", calls[2])
        self.assertEqual(len({call.args for call in load.call_args_list}), 120)


if __name__ == "__main__":
    unittest.main()
