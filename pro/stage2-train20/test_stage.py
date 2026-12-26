"""Offline regressions against the original H0 and local SDK interface."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import stage
from flashrsi.core import Results, Task, Trajectory


class StageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "S"
        self.cfg = stage.configuration()
        self.h0 = stage.Snapshot.load(stage.PRO.parent / "H0.json")
        self.train = Results([Trajectory(
            task=Task(f"task-{n:02}", "example"),
            messages=({"type": "SWEBenchProVerifier", "model_patch": ""},),
            metrics={"resolved": n % 2}) for n in range(20)], metric="resolved")

    def create(self):
        return stage.engine(self.cfg, "S", "test-credential", self.h0, self.train, self.out)

    def test_config(self):
        e = self.create()
        self.assertEqual(e.worker.snapshot.id, stage.BASE)
        self.assertEqual(e.worker.config.llm.api_key, "test-credential")
        self.assertNotIn("api_key", self.cfg["worker"]["llm"])
        self.assertTrue(e.worker.config.approve_checkout_mcp)
        self.assertEqual(e.worker.config.llm.max_retries, 0)
        for key in ("max_history_chars", "max_rollback_chars"):
            with self.subTest(key=key):
                self.cfg["algorithm"][key] = 0
                with self.assertRaisesRegex(ValueError, key):
                    self.create()
                self.cfg = stage.configuration()

    @patch.object(stage.DiagnosticWorker, "_run", new_callable=AsyncMock)
    async def test_complete_evidence_and_resume(self, run):
        run.side_effect = [Trajectory(output=f"GENERAL HARNESS FIX make change {i}") for i in range(21)]
        await stage.diagnose(self.create(), self.train)
        await stage.diagnose(self.create(), self.train)
        self.assertEqual(run.await_count, 21)
        self.assertEqual(json.loads((self.out / "coverage.json").read_text())["fix_full"], 20)

    @patch.object(stage.DiagnosticWorker, "_run", new_callable=AsyncMock)
    async def test_titles_are_not_coverage(self, run):
        run.side_effect = [Trajectory(output=f"{i} GENERAL HARNESS FIX " + "x"*7200)
                           for i in range(20)] + [Trajectory(output="o"*18000)]
        with self.assertRaisesRegex(ValueError, "coverage"):
            await stage.diagnose(self.create(), self.train)
        self.assertFalse((self.out / "diagnosis.txt").exists())

    async def test_blind_edit_no_target(self):
        e = self.create()
        e.frozen = "Frozen diagnosis"
        async def fake(directory, prompt):
            self.assertIn(stage.choice.decision(2), prompt)
            self.assertNotIn("S07", prompt)
            self.assertNotIn("L05", prompt)
            (directory / "CLAUDE.md").write_text("Review changes before finalizing.")
            return '<MANIFEST>{"failure_evidence":["case"],"root_cause":"a","targeted_fix":"b","changes":[{"path":"CLAUDE.md"}]}</MANIFEST>'
        with patch.object(e.worker, "edit", side_effect=fake) as edit:
            for _ in range(2):
                await stage.edit(e, self.cfg, "S", self.train, "Choose-One", [], 2)
            self.assertEqual(edit.await_count, 1)
        row = json.loads((self.out / "branches/Choose-One/review.json").read_text())
        self.assertEqual(row["components"], ["prompt"])
        self.assertEqual(row["parent_id"], stage.BASE)
        self.assertEqual(e.target.snapshot.id, stage.BASE)
