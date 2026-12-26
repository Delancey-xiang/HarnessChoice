"""Offline checks for the three proposers and two execution periods."""
import json
import os
import tempfile
import unittest
from pathlib import Path

import compare_paths
import report


class ReportTests(unittest.TestCase):
    def test_paths_comparison_pairs_only_valid_rankings(self):
        hook = ["hook", "prompt", "skill", "tool", "agent"]
        tool = ["tool", "hook", "skill", "prompt", "agent"]
        result = compare_paths.compare([
            dict(detailed=hook, paths=tool),
            dict(detailed=hook, paths=hook),
            dict(detailed=[], paths=hook),
            dict(detailed=hook, paths=[]),
        ])
        self.assertEqual(result["paths"]["top1"], {"hook": 2, "tool": 1})
        self.assertEqual(result["detailed"]["valid"], 3)
        self.assertEqual(result["paired"], 2)
        self.assertEqual(result["paired_paths"]["mean_rank"]["hook"], 1.5)
        self.assertEqual((result["same_top1"], result["same_ranking"]), (1, 1))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "started.txt").write_text("1000")
        (self.root / "paused_before_choices.json").touch()
        os.utime(self.root / "paused_before_choices.json", (1060,1060))
        (self.root / "rq1").mkdir()
        (self.root / "rq1/started.txt").write_text("2000")
        (self.root / "rq1/finished.txt").write_text("2020")

    def add(self, name, row, hour=10):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(row))
        ts = (hour - 8 + 24) * 3600
        os.utime(path, (ts, ts))

    def test_unsubmitted_and_fourth_excluded(self):
        self.add("S/branches/Choose-One/review.json",
                 dict(status="declined", components=["tool", "agent"], paths=["agents/a.md"]))
        self.add("S/extra/02/branches/Choose-One/review.json", dict(status="accepted", components=["skill"]))
        self.add("S/extra/04/branches/Choose-One/review.json", dict(status="accepted", components=["hook"]))
        self.add("rq1/flash/S/01/branches/Choose-One/review.json", dict(status="accepted", components=["tool"]))
        self.add("rq1/flash/S/01/branches/Choose-One/load.json", dict(status="load_failed"))
        self.add("rq1/ds/S/ranks/01.json", dict(status="pending"))
        result = report.write(self.root)
        ds = result["S"]["rq1"]["ds"]
        self.assertEqual((ds["submitted"], len(ds["edits"])), ({"skill":1}, 2))
        self.assertEqual(result["S"]["extra_blind"]["components"], ["hook"])
        flash = result["S"]["rq1"]["flash"]
        self.assertEqual((flash["accepted"], flash["loaded"]), (1,0))
        self.assertEqual(result["wall_seconds"], 80)

    def test_billing_and_rank(self):
        usage = dict(inputTokens=100000, outputTokens=200000, cacheReadInputTokens=1000000)
        self.add("L/extra/02/trajectories/00001-worker.json",
                 {"trajectory": {"usage": {"model_usage": {"ds": usage}}}}, 22)
        ranking = ["tool", "skill", "prompt", "agent", "hook"]
        for model in report.PROPOSERS:
            self.add(f"rq1/{model}/L/ranks/01.json", dict(
                status="ok", order_presented=ranking, wall_seconds=1,
                total_usage=dict(input_tokens=10000, cache_read_input_tokens=50000),
                parsed=dict(chosen_component="tool", component_ranking=ranking)))
        result = report.build(self.root)
        self.assertAlmostEqual(result["prior_cny"], (0.2+1.6+0.04)/2)
        self.assertAlmostEqual(result["option_b_cny"], 0.022 + 0.004 + 0.016)
        self.assertEqual(result["L"]["rq1"]["ds"]["mean_rank"]["tool"], 1.0)

    def test_attempts_are_not_commits(self):
        messages = [dict(type="AssistantMessage", content=[
            dict(name="Write", input=dict(file_path="/tmp/checkout-12/hooks/hooks.json")),
            dict(name="Edit", input=dict(file_path="settings.json")),
            dict(name="Read", input=dict(file_path="CLAUDE.md"))])]
        rules = dict(hook=["hooks/**"], config=["settings.json"], prompt=["CLAUDE.md"])
        labels, files = report.attempts({"messages":messages}, rules)
        self.assertEqual(labels, ["hook", "config"])
        self.assertEqual(files, ["hooks/hooks.json", "settings.json"])

    def test_edit_cache_price(self):
        usage = dict(inputTokens=10000, cacheCreationInputTokens=40000,
                     cacheReadInputTokens=500000, outputTokens=10000)
        self.add("rq1/plus/S/01/trajectories/00001-worker.json",
                 {"trajectory": {"usage": {"model_usage": {"plus": usage}}}})
        cost = report.costs(self.root / "rq1/plus/S", "plus")
        self.assertAlmostEqual(cost["estimated_cny"], 0.008 + 0.04 + 0.04 + 0.048)

    def test_review_requires_a_unique_written_leader(self):
        group = dict(top1={"hook": 5}, submitted={"prompt": 1})
        self.assertFalse(report.review_flags(group))
        group["submitted"]["hook"] = 1
        self.assertFalse(report.review_flags(group))
        group["submitted"]["prompt"] = 2
        self.assertEqual(len(report.review_flags(group)), 1)
        group["top1"] = {"hook": 2, "prompt": 2, "skill": 1}
        self.assertEqual(len(report.review_flags(group)), 2)

    def test_incomplete_explanation_costs_money_but_has_no_vote(self):
        self.add("rq1/flash/L/ranks/04.json", dict(
            status="invalid_output", order_presented=report.COMPONENTS, wall_seconds=12,
            error="Invalid why_not_others keys", total_usage={"input_tokens": 10000},
            raw_text='{"chosen_component":"hook"}'))
        data = report.build(self.root)
        group = data["L"]["rq1"]["flash"]
        self.assertEqual((group["valid"], group["top1"], group["usage"]["verbal"]), (0, {}, 1))
        self.assertAlmostEqual(data["option_b_cny"], 0.002)
        self.assertIn("Invalid why_not_others keys", report.markdown(data))
