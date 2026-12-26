import unittest
from check_trace import verification, metrics


def use(name, num):
    return dict(type="AssistantMessage", content=[dict(type="ToolUseBlock", id=num, name=name)])


def result(num, text="", error=False):
    return dict(type="UserMessage", content=[dict(type="ToolResultBlock", tool_use_id=num,
                                                 content=[dict(text=text)], is_error=error)])


class TraceTest(unittest.TestCase):
    def test_non_error_does_not_mean_checked(self):
        rows = verification([use("mcp__verify-tools__verify_changes", 1),
                             result(1, "RESULT: INCOMPLETE - nothing was compiled or tested.")])
        m = metrics(rows)
        self.assertEqual((m["verify_returns"], m["verify_incomplete"], m["verify_executed"]), (1, 1, 0))

    def test_different_tools_and_missing_reply(self):
        rows = verification([use("mcp__verify-tools__check_imports", 0), result(0),
                             use("mcp__verify-tools__verify_changes", 1), result(1, "failed", True),
                             use("mcp__verify-tools__verify_changes", 2)])
        self.assertEqual(metrics(rows)["verification_sequence"], "ERROR MISSING")
        self.assertEqual(metrics(rows)["verify_returns"], 0)

    def test_repair_and_recheck(self):
        name = "mcp__plugin_flashrsi_verify-tools__verify_changes"
        rows = verification([use("Edit", 1), result(1), use(name, 2),
                             result(2, "[FAIL] build\nRESULT: FAIL"), use("Write", 3), result(3),
                             use(name, 4), result(4, "[PASS] test\nRESULT: PASS")])
        self.assertEqual(metrics(rows)["verify_executed"], 2)
        self.assertEqual(metrics(rows)["verify_after_last"], 1)
        self.assertTrue(rows[0]["later_edit"])
        self.assertFalse(rows[1]["later_edit"])


if __name__ == "__main__":
    unittest.main()
