"""Offline coverage tests for the two AHE evidence prompts."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from flashrsi.algorithms.ahe._manifest import Change, Manifest
from flashrsi.core import Results, Task, Trajectory
from step2a1 import BalancedAHE, StepAHE, _sections


def train(count):
    return Results((
        Trajectory(
            task=Task(f"task-{i:02}", f"case-{i:02}"),
            metrics={"resolved": float(i % 3 == 0)},
            messages=({"type": "SWEBenchProVerifier", "model_patch": "diff"},),
        ) for i in reversed(range(count))
    ), metric="resolved")


class EvidenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = object.__new__(StepAHE)
        self.engine.config = SimpleNamespace(**BalancedAHE._defaults)
        self.engine.frozen = None
        self.engine._previous, self.engine._declined = {}, []
        self.engine.worker = SimpleNamespace(ask=AsyncMock(return_value="长" * 50000))

    async def prompts(self, results):
        edit = await self.engine._diagnose(results)
        calls = self.engine.worker.ask.await_args_list
        self.assertEqual(len(calls), 11)
        overview = calls[-1].args[0].split("PER-TASK REPORTS:\n")[1].rstrip()
        self.assertLessEqual(len(overview), self.engine.config.max_evidence_chars)
        for text in (overview, edit):
            for task_id, score in results.per_task.items():
                self.assertIn(f"{task_id} resolved={score:g}", text)
        return overview, edit

    async def test_long_reports_do_not_crowd_out_last_failure(self):
        overview, edit = await self.prompts(train(10))
        self.assertEqual(self.engine.config.max_evidence_chars, 80000)
        self.assertLessEqual(len(edit), 80000)
        for prompt in (overview, edit):
            lines = prompt.splitlines()
            lengths = [len(lines[i + 1]) for i, line in enumerate(lines)
                       if line.startswith("task-")]
            self.assertGreater(min(lengths), 1000)
            self.assertLessEqual(max(lengths) - min(lengths), 1)

    def test_short_reports_return_unused_space(self):
        text = _sections({"a": "ok", "b": "0123456789"}, 15)
        self.assertEqual(text, "a\nok\nb\n012…789\n")

    async def test_more_failures_than_debugger_calls(self):
        self.engine._previous = {"changes": [{"verdict": "MIXED"}]}
        self.engine._declined = [{"step": 1, "problem": "empty edit"}]
        overview, edit = await self.prompts(train(30))
        for text in (overview, edit):
            self.assertIn("case-29", text)
        self.assertIn("MIXED", edit)
        self.assertIn("empty edit", edit)
        for call in self.engine.worker.ask.await_args_list[:10]:
            self.assertIn('"official_score": 0.0', call.args[0])

    async def test_history_and_complete_sources_do_not_displace_reports(self):
        results = train(10)
        _, first = await self.prompts(results)
        self.engine.worker.ask.reset_mock()
        code = "a" * 45000 + " middle " + "b" * 12000
        parent = SimpleNamespace(files={"hook": SimpleNamespace(content=code.encode())})
        manifest = Manifest((), "", "", (Change("hook"), Change("new")))
        sources = self.engine._sources(parent, manifest)
        self.assertEqual(sources["hook"]["content"], code)
        self.assertEqual(sources["new"], {"existed": False, "content": None})
        self.engine._previous = {"changes": [{"verdict": "MIXED"}],
                                 "manifest": "x" * 30000, "rollback_sources": sources}
        _, second = await self.prompts(results)
        self.assertTrue(second.startswith(first))
        history, rollback = second[len(first):].split(
            "previous_change_evaluation.rollback_sources\n"
        )
        self.assertLessEqual(len(history), self.engine.config.max_history_chars)
        self.assertIn("MIXED", history)
        self.assertIn(code, rollback)

    async def test_rollback_over_budget_stops_before_diagnosis(self):
        self.engine._previous = {"rollback_sources": {"hook": {"content": "x" * 81000}}}
        with self.assertRaisesRegex(ValueError, "max_rollback_chars"):
            await self.engine._diagnose(train(10))
        self.engine.worker.ask.assert_not_awaited()

    async def test_frozen_diagnosis_is_reused(self):
        self.engine.frozen, self.engine.directive = "existing", "P-only"
        self.assertEqual(await self.engine._diagnose(train(10)), "existing\n\nP-only")
        self.engine.worker.ask.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
