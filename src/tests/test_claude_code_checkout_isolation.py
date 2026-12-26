import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, ResultMessage

from flashrsi.agents.claude_code import (
    ClaudeCode,
    _checkout_isolation_hook,
    _checkout_tool_rejection,
)


class CheckoutIsolationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "checkout"
        self.root.mkdir()
        self.hook = _checkout_isolation_hook(self.root)

    async def test_checkout_paths_pass_through(self):
        cases = [
            ("Glob", {"pattern": "*.py"}),
            ("Grep", {"pattern": "../text", "path": None, "glob": None}),
        ]
        for base in (Path("."), self.root):
            src = base / "src"
            cases.extend(
                [
                    ("Read", {"file_path": str(src / "file.py")}),
                    ("Write", {"file_path": str(base / ".mcp.json")}),
                    ("Edit", {"file_path": str(src / "file.py")}),
                    ("Glob", {"path": str(src), "pattern": "**/*.py"}),
                    ("Grep", {"path": str(src), "pattern": "x", "glob": "*.py"}),
                ]
            )
        for tool, args in cases:
            with self.subTest(tool=tool, args=args):
                self.assertIsNone(_checkout_tool_rejection(self.root, tool, args))
                event = {"tool_name": tool, "tool_input": args}
                self.assertEqual(await self.hook(event, None, {}), {})

    async def test_symlinked_checkout_root(self):
        alias = self.root.with_name("alias")
        alias.symlink_to(self.root, target_is_directory=True)
        args = {"file_path": str(self.root / "file.py")}
        self.assertIsNone(_checkout_tool_rejection(alias, "Read", args))
        hook = _checkout_isolation_hook(alias)
        event = {"tool_name": "Read", "tool_input": args}
        self.assertEqual(await hook(event, None, {}), {})

    async def assert_denied(self, tool, args):
        with self.subTest(tool=tool, args=args):
            reason = _checkout_tool_rejection(self.root, tool, args)
            self.assertTrue(reason)
            event = {"tool_name": tool, "tool_input": args}
            response = await self.hook(event, None, {})
            output = response["hookSpecificOutput"]
            self.assertEqual(output["hookEventName"], "PreToolUse")
            self.assertEqual(output["permissionDecision"], "deny")
            self.assertEqual(output["permissionDecisionReason"], reason)

    async def test_paths_outside_checkout(self):
        sibling = self.root.parent / "checkout-other"
        sibling.mkdir()
        (self.root / "escape").symlink_to(sibling, target_is_directory=True)
        paths = ("../sibling/file", str(sibling / "file"), "/etc/hosts", "escape/f")
        for path in paths:
            for tool in ("Read", "Write", "Edit"):
                await self.assert_denied(tool, {"file_path": path})
            for tool in ("Glob", "Grep"):
                await self.assert_denied(tool, {"path": path, "pattern": "x"})

    async def test_escaping_patterns(self):
        for pattern in ("../**", "/etc/*", "src/../*"):
            await self.assert_denied("Glob", {"pattern": pattern})
        for glob in ("../*.py", "/etc/*", "src/../*"):
            await self.assert_denied("Grep", {"pattern": "x", "glob": glob})

    async def test_malformed_inputs(self):
        for args in (None, [], "file", {}, {"file_path": 0}, {"file_path": ""}):
            await self.assert_denied("Read", args)
        await self.assert_denied("Write", {"file_path": "bad\0path"})
        await self.assert_denied("Edit", {"file_path": None})
        for args in ({}, {"pattern": ""}, {"pattern": 1}, {"pattern": "*", "path": 0}):
            await self.assert_denied("Glob", args)
        await self.assert_denied("Grep", {"pattern": "x", "path": []})
        await self.assert_denied("Grep", {"pattern": "x", "glob": False})

    async def test_other_tools(self):
        for tool in ("Bash", "Agent", "WebFetch", "Unknown"):
            await self.assert_denied(tool, {"file_path": "inside"})


async def _successful_response():
    yield ResultMessage(
        subtype="success",
        duration_ms=1,
        duration_api_ms=1,
        is_error=False,
        num_turns=1,
        session_id="test",
        result="done",
    )


class ClaudeCodeOptionsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.agent = ClaudeCode(
            {
                "llm": {"model_name": "test", "api_key": "test-key"},
                "allowed_tools": ["Read", "Glob", "Grep", "Write", "Edit"],
                "approve_checkout_mcp": True,
            }
        )
        self.client = self.enterContext(
            patch("claude_agent_sdk.ClaudeSDKClient", autospec=True)
        )
        self.client.return_value.receive_messages.side_effect = _successful_response
        self.client.return_value.get_mcp_status.return_value = {"mcpServers": []}

    def options(self):
        options = self.client.call_args.kwargs["options"]
        self.assertIsInstance(options, ClaudeAgentOptions)
        return options

    async def test_worker_edit_installs_checkout_hook(self):
        await self.agent.edit(self.root, "edit")
        options = self.options()
        self.assertEqual(options.permission_mode, "acceptEdits")
        self.assertIsNotNone(options.can_use_tool)
        (matcher,) = options.hooks["PreToolUse"]
        self.assertIsInstance(matcher, HookMatcher)
        self.assertIsNone(matcher.matcher)
        (hook,) = matcher.hooks
        read = {"tool_name": "Read", "tool_input": {"file_path": "../other/file"}}
        response = await hook(read, None, {})
        self.assertEqual(response["hookSpecificOutput"]["permissionDecision"], "deny")
        write = {
            "tool_name": "Write",
            "tool_input": {"file_path": str(self.root / ".mcp.json")},
        }
        self.assertEqual(await hook(write, None, {}), {})

    async def test_target_with_working_dir_is_unconfined(self):
        result = await self.agent.run("solve", working_dir=self.root)
        self.assertEqual(result.status, "finished")
        self.assertIsNone(self.options().hooks)

    async def test_worker_without_working_dir_is_unconfined(self):
        await self.agent.ask("explain")
        self.assertIsNone(self.options().hooks)

    async def test_worker_can_opt_out(self):
        self.agent.config["confine_to_working_dir"] = False
        await self.agent.edit(self.root, "edit")
        self.assertIsNone(self.options().hooks)

    async def test_target_can_opt_in(self):
        self.agent.config["confine_to_working_dir"] = True
        result = await self.agent.run("solve", working_dir=self.root)
        self.assertEqual(result.status, "finished")
        self.assertIn("PreToolUse", self.options().hooks)
