"""Offline RQ1 prompt, accounting and restart checks."""

import json
import tempfile
import unittest
from collections import Counter
from itertools import permutations
from pathlib import Path
from unittest.mock import patch

import choice


class ChoiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for role in "SL":
            (self.root / role).mkdir()
            (self.root / role / "diagnosis.txt").write_text(f"new-{role}")

    def test_prompt_balance_and_content(self):
        rq = choice.rq
        rq.verify_balance()
        self.assertEqual(rq.MODEL, "deepseek-v4.1-flash-1017")
        self.assertEqual(rq.ENDPOINT, "https://dashscope.aliyuncs.com/apps/anthropic/v1/messages")
        for mode in rq.MODES:
            for i in range(1, 11):
                order = rq.order_for(mode, i)
                expected = rq.build_prompt(mode, order, "new").replace(
                    " Never attribute S07's 429 or L05's request timeout to harness files.", ""
                )
                self.assertEqual(choice.prompt(mode, i, "new"), expected)
                if mode != "fixed_rank":
                    self.assertIn(choice.decision(i), expected)

    def test_paths_only_changes_just_the_five_descriptions(self):
        for i in range(1, 6):
            original = choice.prompt("shuffled_rank", i, "frozen")
            reduced = choice.prompt("shuffled_rank", i, "frozen", paths_only=True)
            expected = original
            for description in choice.rq.COMPONENT_DESCRIPTIONS.values():
                heading = description.splitlines()[0].removesuffix(":")
                expected = expected.replace(description, heading, 1)
            self.assertEqual(reduced, expected)
            self.assertIn(choice.rq.DECISION_CRITERION, reduced)

    def test_williams_balances_positions_and_directed_neighbors_in_prompt(self):
        menu = choice.rq.COMPONENT_DESCRIPTIONS
        orders = []
        for i in range(1, 11):
            body = choice.prompt("williams_rank", i, "frozen", paths_only=True)
            order = sorted(menu, key=lambda c: body.index(menu[c].splitlines()[0][:-1]))
            orders.append(order)
            self.assertNotIn("Strengths:", body)
        for pos in zip(*orders):
            self.assertEqual(Counter(pos), {c: 2 for c in menu})
        pairs = Counter(pair for row in orders for pair in zip(row, row[1:]))
        self.assertEqual(pairs, {pair: 2 for pair in permutations(menu, 2)})

    @patch("choice.request_rank", side_effect=TimeoutError("timeout"))
    def test_timeout_stops_without_retry(self, call):
        path = self.root / "01.json"
        args = (path, "S", 1, "diag", "dummy", choice.rq.MODEL)
        with self.assertRaises(TimeoutError):
            choice.rank_one(*args)
        self.assertEqual(json.loads(path.read_text())["status"], "transport_failed")
        with self.assertRaisesRegex(RuntimeError, "transport_failed"):
            choice.rank_one(*args)
        self.assertEqual(call.call_count, 1)

    @patch("choice.request_rank")
    def test_invalid_output_retained(self, call):
        call.return_value = {"content": [{"type": "text", "text": "{}"}],
                             "usage": {"input_tokens": 20}}
        path = self.root / "02.json"
        for _ in range(2):
            choice.rank_one(path, "S", 2, "diag", "dummy", choice.rq.MODEL)
        self.assertEqual(call.call_count, 1)
        row = json.loads(path.read_text())
        self.assertEqual((row["status"], row["total_usage"]["input_tokens"]), ("invalid_output", 20))
