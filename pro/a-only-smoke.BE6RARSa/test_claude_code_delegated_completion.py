"""Replay Claude Code's parent and background task events without API calls."""

import asyncio
import unittest

from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    SystemMessage,
    TaskNotificationMessage,
    TaskStartedMessage,
    TextBlock,
)

from flashrsi.agents.claude_code import _messages


def _init():
    return SystemMessage("init", {})


def _start(task_id):
    return TaskStartedMessage(
        "task_started", {"is_backgrounded": True}, task_id, task_id,
        task_id, "session", task_type="local_agent",
    )


def _done(task_id):
    return TaskNotificationMessage(
        "task_notification", {}, task_id, "completed", "", task_id,
        task_id, "session",
    )


def _parent(text, message_id=None):
    return AssistantMessage([TextBlock(text)], "fixture", message_id=message_id)


def _result():
    return ResultMessage("success", 2, 1, False, 1, "session")


class _Client:
    def __init__(self, events):
        self.events = events

    async def receive_messages(self):
        for event in self.events:
            if event is None:
                # The next continuation arrives after the current quiet interval.
                await asyncio.sleep(0)
            else:
                yield event
        await asyncio.Event().wait()


async def _collect(events):
    async with asyncio.timeout(1):
        return [
            event
            async for event in _messages(_Client(events), completion_grace=0)
        ]


class DelegatedCompletionTests(unittest.IsolatedAsyncioTestCase):
    async def test_notification_after_init_belongs_to_first_parent_reply(self):
        parent_reply = _parent("handled alpha")
        events = [
            _init(), _start("alpha"), _parent("dispatched"), _result(),
            _init(), _done("alpha"), parent_reply, _result(),
        ]
        self.assertEqual(await _collect(events), events)

    async def test_notification_between_parent_messages_waits_for_its_turn(self):
        events = [
            _init(), _start("alpha"), _start("beta"), _parent("dispatched"),
            _result(),
            _done("alpha"), _init(), _parent("handling alpha", "alpha-reply"),
            _done("beta"), _parent("handled alpha", "alpha-reply"), _result(),
            None,
            _init(), _parent("handled beta"), _result(),
        ]
        self.assertEqual(
            await _collect(events), [event for event in events if event is not None]
        )


if __name__ == "__main__":
    unittest.main()
