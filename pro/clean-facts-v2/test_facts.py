"""Local, deterministic checks on synthetic data. No archived command is run."""
import unittest

import extract_facts as facts
from timeline import bash_status, check_command, ledger


def reply(value, error=False):
    return dict(content=value, is_error=error)


def pair(name, key, *, text="", error=False, command="pytest", actor=None):
    args = dict(file_path="file.py") if name in ("Edit", "Write") else dict(command=command)
    use = dict(type="ToolUseBlock", name=name, id=key, input=args)
    result = dict(type="ToolResultBlock", tool_use_id=key, **reply(text, error))
    return [dict(type="AssistantMessage", content=[use], parent_tool_use_id=actor),
            dict(type="UserMessage", content=[result])]


class EvidenceTests(unittest.TestCase):
    def test_edit_between_identical_commands(self):
        ms = (pair("Bash", "a", text="Exit code 2\n" + "x"*400, error=True)
              + pair("Edit", "e") + pair("Bash", "b", text="PASS\nok pkg 2.283s"))
        lines, audit = ledger(ms, False)
        self.assertEqual(audit["selected"], [0, 4])
        self.assertIn("pre-edit check | pytest -> exit 2", lines[-2])
        self.assertIn("post-edit check | pytest -> PASS", lines[-1])
        self.assertEqual(audit["last_edit"], [2, 3])

    def test_tail_reserved_even_after_many_errors(self):
        ms = pair("Write", "w")
        for i in range(20):
            ms += pair("Bash", str(i), text="10 failed" if i < 17 else "202 passed, 13 deselected")
        for success in (True, False):
            lines, audit = ledger(ms, success)
            self.assertIn(2, audit["selected"])
            self.assertEqual(audit["selected"][-3:], [36, 38, 40])
            self.assertEqual(len(audit["selected"]), 4 if success else 10)
            self.assertIn("202 passed, 13 deselected", lines[-1])

    def test_failed_edit_does_not_move_anchor(self):
        ms = pair("Edit", "a") + pair("Bash", "b") + pair("Edit", "c", error=True)
        _, audit = ledger(ms, False)
        self.assertEqual(audit["last_edit"], [0, 1])
        self.assertEqual(audit["bash"][0]["phase"], "after")

    def test_overlapping_check(self):
        use, result = pair("Edit", "a")
        ms = [use] + pair("Bash", "b", actor="agent") + [result]
        _, audit = ledger(ms, False)
        self.assertEqual(audit["bash"][0]["phase"], "overlap")
        self.assertEqual(audit["bash"][0]["actor"], "sub")

    def test_missing_return_and_missing_edit(self):
        lines, audit = ledger(pair("Bash", "b")[:1], True)
        self.assertEqual(audit["missing_results"], 1)
        self.assertIn("no result recorded", lines[-1])
        self.assertIsNone(audit["last_edit"])
        self.assertNotIn("post-edit", lines[-1])

    def test_notice_links(self):
        ms = pair("Bash", "a", text="Command running in the background")
        ms += pair("Agent", "b") + pair("SendMessage", "c", text='{"success": false}')
        ms += [dict(type="TaskNotificationMessage", tool_use_id="a", status="completed"),
               dict(type="TaskNotificationMessage", tool_use_id="b", status="stopped")]
        lines, audit = ledger(ms, True)
        self.assertEqual(audit["notifications"], {"Agent.stopped": 1, "Bash.completed": 1})
        self.assertEqual(audit["bash"][0]["status"], "background")
        self.assertIn("success=false", "\n".join(lines))

    def test_no_keyword_errors(self):
        for text in ("error.json", "ls /x/error.py", "TestInvalidThing PASSED [ 86%]",
                     "filename.go:32: Setting env 'X=1'", "0 failed", "timeout 50"):
            self.assertIn(bash_status(reply(text))[0], ("unknown", "partial"))

    def test_aggregate_over_individual_case(self):
        log = "test.py::TestInvalid PASSED [ 86%]\n=== 202 passed, 1 skipped, 13 deselected in 1.92s ==="
        self.assertEqual(bash_status(reply(log)), ("passed", log.splitlines()[-1].strip(" =")))
        self.assertEqual(bash_status(reply("123 passed, 1 failed"))[0], "failed")
        self.assertEqual(bash_status(reply("PASS\nFatal Python error: Aborted"))[0], "aborted")
        self.assertEqual(bash_status(reply("PASS", True))[0], "error")
        self.assertEqual(bash_status(reply("ok pkg 0.1s [no tests to run]"))[0], "partial")

    def test_check_recognition(self):
        for cmd in ("cd /app && npx tsc --noEmit | head", "go build . && go test ./...",
                    'python -m pytest test.py -k "not proxy and not pac"', "npm run check",
                    "timeout 60 xvfb-run -a python -m pytest", "GOPROXY=off go build ."):
            self.assertTrue(check_command(cmd), cmd)
        for cmd in ("cat test.txt", "find /test -name '*.py'", "echo 'pytest test_x.py'",
                    "grep 'go test' Makefile", "git diff", "ls -l error.json"):
            self.assertFalse(check_command(cmd), cmd)

    def test_adapter_terminal_state(self):
        ms = [dict(type="ResultMessage", subtype="success", num_turns=20),
              dict(type="SWEBenchProVerifier", error_message="outer timeout")]
        self.assertEqual(facts.agent_end(ms), ("end_turn", 20))
        self.assertEqual(facts.agent_end([]), ("unknown", "unknown"))

    def test_turns_sum_across_results_and_use_last_state(self):
        for first, last, subtype, state in ((39, 1, "success", "end_turn"),
                                            (2, 81, "error_max_turns", "max_turns")):
            ms = [dict(type="ResultMessage", subtype="success", num_turns=first),
                  dict(type="ResultMessage", subtype=subtype, num_turns=last)]
            self.assertEqual(facts.agent_end(ms), (state, first + last))

    def test_question_sections_and_redaction(self):
        question = ("<pr_description>\n## Title\nSample\n## Requirements\n"
                    + "- First\n" + "- Long condition\n"*100 + "- Last\n"
                    + "## New Interfaces\n- Path: file\n- Name: Lookup\n- Type: function\n"
                    "- Input: name\n- Output: int\n</pr_description>\nConstraints:\n* Stay local.")
        text = facts.task_summary(question)
        for s in ("First", "Last", "omitted", "Lookup [function] in=name out=int", "* Stay local."):
            self.assertIn(s, text)
        self.assertEqual(facts.MODEL.sub("x", "qwen3.5-plus-2026-04-20"), "x")

    def test_duplicate_tool_identity_stops_extraction(self):
        with self.assertRaises(ValueError):
            ledger(pair("Edit", "x") + pair("Bash", "x"), False)


if __name__ == "__main__":
    unittest.main()
