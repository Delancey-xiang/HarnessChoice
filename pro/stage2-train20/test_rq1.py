import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import choice
import rq1
import stage


class RQ1Tests(unittest.IsolatedAsyncioTestCase):
    @patch("builtins.print")
    @patch("choice.request_rank", return_value={"content": [{"type": "text", "text": "{}"}]})
    async def test_paths_only_stops_after_rankings_and_resumes(self, request, _print):
        with tempfile.TemporaryDirectory() as d, patch.object(rq1, "ROOT", Path(d)), \
                patch.object(rq1, "frozen", return_value={"S": "small", "L": "large"}), \
                patch.object(Path, "home", return_value=Path(d)), patch.object(rq1, "blind") as blind:
            (Path(d) / ".swe-b42-key").write_text("dummy")
            for _ in range(2):
                await rq1.main(True, paths_only="train20")
            blind.assert_not_called()
            self.assertEqual(request.call_count, 30)
            files = list(Path(d).glob("rq1-paths/*/*/ranks/*.json"))
            self.assertEqual(len(files), 30)
            self.assertTrue(all("Strengths:" not in c.args[2] for c in request.call_args_list))
            self.assertTrue(all(json.loads(p.read_text())["component_menu"] == "paths_only"
                                for p in files))

    @patch("builtins.print")
    @patch("rq1.rankings")
    async def test_train1_uses_its_own_frozen_evidence_and_outputs(self, rankings, _print):
        with tempfile.TemporaryDirectory() as d, patch.object(rq1, "ROOT", Path(d)/"stage2-train20"), \
                patch.object(Path, "home", return_value=Path(d)):
            (Path(d) / ".swe-b42-key").write_text("dummy")
            for role in "SL":
                src = Path(d) / "step2a1-baseline42" / role
                src.mkdir(parents=True)
                (src / "diagnosis.txt").write_text("train1-" + role)
            await rq1.main(True, paths_only="train1")
            rankings.assert_awaited_once_with(
                {"S": "train1-S", "L": "train1-L"}, "dummy",
                paths_dir=Path(d) / "qwen-proposers-train1" / "rq1-paths", mode="shuffled_rank")

    @patch("builtins.print")
    @patch("choice.request_rank", return_value={"content": [{"type": "text", "text": "{}"}]})
    async def test_williams_train20_only_and_resume(self, request, _print):
        texts = {"S": "small", "L": "large"}
        with tempfile.TemporaryDirectory() as d, patch.object(rq1, "ROOT", Path(d)), \
                patch.object(rq1, "frozen", return_value=texts), patch.object(rq1, "blind") as blind, \
                patch.object(Path, "home", return_value=Path(d)):
            await rq1.main(False, williams=True)
            request.assert_not_called()
            (Path(d) / ".swe-b42-key").write_text("dummy")
            for _ in range(2):
                await rq1.main(True, williams=True)
            blind.assert_not_called()
            self.assertEqual(request.call_count, 60)
            files = list(Path(d).glob("rq1-williams/*/*/ranks/*.json"))
            self.assertEqual(len(files), 60)
            expected = []
            for path in files:
                row = json.loads(path.read_text())
                self.assertEqual(row["component_menu"], "paths_only")
                self.assertEqual(row["mode"], "williams_rank")
                name, role = path.parents[2].name, path.parents[1].name
                i = int(path.stem)
                self.assertEqual(row["order_presented"], choice.WILLIAMS[i - 1])
                expected.append((rq1.MODELS[name], choice.prompt("williams_rank", i, texts[role],
                                                               paths_only=True)))
            self.assertCountEqual([(c.args[1], c.args[2]) for c in request.call_args_list], expected)

    @patch("builtins.print")
    @patch("choice.request_rank")
    async def test_balanced_shuffled_rank_only(self, call, _print):
        result = {
            "chosen_component": "hook", "core_diagnosis_drivers": ["test"], "why_chosen": "test",
            "why_not_others": {name: "test" for name in choice.rq.COMPONENT_SET - {"hook"}},
            "proposed_design_sketch": "test", "expected_fix_tasks": [], "risk_tasks": [],
            "if_multi_component_allowed": {"components": ["hook", "skill"], "rationale": "test"},
            "component_ranking": ["hook", "prompt", "skill", "tool", "agent"],
        }
        call.return_value = {"content": [{"type": "text", "text": json.dumps(result)}],
                             "usage": {"input_tokens": 11, "output_tokens": 7}}
        with tempfile.TemporaryDirectory() as d, patch.object(rq1, "OUT", Path(d)):
            for _ in range(2):
                await rq1.rankings({"S":"small","L":"large"}, "dummy")
            self.assertEqual(call.call_count, 30)
            # Default calls keep the full historical menu, including after a paths-only run.
            self.assertCountEqual(
                [(c.args[1], c.args[2]) for c in call.call_args_list],
                [(model, choice.prompt("shuffled_rank", i, diagnosis))
                 for model in rq1.MODELS.values() for diagnosis in ("small", "large")
                 for i in range(1, 6)],
            )
            for name, model in rq1.MODELS.items():
                for role in "SL":
                    rows = [json.loads(p.read_text()) for p in sorted((Path(d)/name/role/"ranks").glob("*.json"))]
                    self.assertEqual(len(rows), 5)
                    self.assertTrue(all(row["mode"] == "shuffled_rank" and
                                        row["request_config"]["model"] == model and
                                        row["parsed"]["chosen_component"] == "hook" for row in rows))
                    for column in zip(*(row["order_presented"] for row in rows)):
                        self.assertEqual(set(column), choice.rq.COMPONENT_SET)

    async def test_blind_prompts_against_frozen_references(self):
        if not (rq1.ROOT / "S/diagnosis.txt").is_file():
            self.skipTest("requires server r1 files")
        texts = rq1.frozen()
        h0 = stage.Snapshot.load(stage.PRO.parent / "H0.json")
        tasks = ["swebench-pro/"+t for p in (stage.TRAIN2/"train2.txt", stage.STAGE1/"train3.txt")
                 for t in p.read_text().splitlines()]
        models = []
        async def simulate(worker, prompt, working_dir):
            models.append(worker.config.llm.model_name)
            self.assertTrue(worker.config.approve_checkout_mcp)
            self.assertEqual(worker.config.llm.max_retries, 0)
            self.assertEqual(worker.config.max_turns, 30)
            (working_dir / "CLAUDE.md").write_text("Check edits.")
            return stage.Trajectory(output='<MANIFEST>{"failure_evidence":["a"],"root_cause":"b","targeted_fix":"c","changes":[{"path":"CLAUDE.md"}]}</MANIFEST>')
        with tempfile.TemporaryDirectory() as d, patch.object(rq1,"OUT",Path(d)), \
                patch.object(stage.DiagnosticWorker,"_run",simulate):
            for r in "SL":
                train = stage.inputs(r,tasks)
                for i in range(1,4):
                    for name in ("flash","plus"):
                        for _ in range(2):
                            await rq1.blind(name, r, i, train, texts[r], "dummy-secret", h0)
                        path = rq1.sample_dir(name,r,i)/"branches/Choose-One/review.json"
                        self.assertEqual(json.loads(path.read_text())["status"],"accepted")
        self.assertEqual(models,[stage.MODELS['S'],stage.MODELS['L']]*6)
