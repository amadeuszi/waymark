"""Cost: dated prices, tool fees after the free queries, and the --max-usd refusal."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from evals.harness import paths
from evals.harness.cost import Budget, BudgetExceeded, PriceError, Prices

TABLE = {"models": {"acme/small": {"input_per_million": 1.0, "cached_input_per_million": 0.25,
                                   "output_per_million": 4.0, "reasoning_per_million": 8.0,
                                   "source": "https://example.com/prices", "checked": "2026-11-30"}},
         "tools": {"acme/search": {"per_1000": 10.0, "free_per_month": 100,
                                   "source": "https://example.com/prices", "checked": "2026-11-30"}}}


class PriceFile(unittest.TestCase):
    def test_every_entry_is_dated_with_a_source(self):
        prices = Prices.load()
        self.assertRegex(prices.sha256, r"^[0-9a-f]{64}$")
        for kind in ("models", "tools"):
            for name, entry in prices.data[kind].items():
                with self.subTest(name=name):
                    self.assertTrue(entry["source"].startswith("https://"))
                    self.assertRegex(entry["checked"], r"^\d{4}-\d{2}-\d{2}$")

    def test_gate1_prices(self):
        """Gate 1's maps call on q01: 829 in, 17,226 out of which 16,169 thinking, at $3 and $15."""
        cost = Prices.load().call_cost("google", "gemini-4-neon", 829, 17226 - 16169, 16169)
        self.assertAlmostEqual(cost, (829 * 3 + 17226 * 15) / 1e6, places=6)


class Costs(unittest.TestCase):
    def setUp(self):
        self.prices = Prices(TABLE)

    def test_call_cost_by_kind_of_token(self):
        # 1,000 input of which 400 cached, 500 output, 200 reasoning
        expected = (600 * 1.0 + 400 * 0.25 + 500 * 4.0 + 200 * 8.0) / 1e6
        self.assertAlmostEqual(self.prices.call_cost("acme", "small", 1000, 500, 200, 400), expected)

    def test_tool_fees_start_after_the_free_queries(self):
        self.assertEqual(self.prices.tool_cost("acme", "search", 50, used_this_month=0), 0)
        self.assertAlmostEqual(self.prices.tool_cost("acme", "search", 50, used_this_month=80), 0.3)
        self.assertAlmostEqual(self.prices.tool_cost("acme", "search", 50, used_this_month=500), 0.5)

    def test_unknown_model_is_refused(self):
        with self.assertRaisesRegex(PriceError, "no price for acme/big"):
            self.prices.call_cost("acme", "big", 1, 1)

    def test_max_call_cost_counts_every_allowed_token_at_the_dearer_price(self):
        most = self.prices.max_call_cost("acme", "small", "x" * 1000, max_output_tokens=10_000)
        self.assertAlmostEqual(most, (501 * 1.0 + 10_000 * 8.0) / 1e6)


class Guard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Path(self.tmp.name) / "ledger.jsonl"
        self.prices = Prices(TABLE)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_call_that_could_pass_the_cap_is_refused_before_it_is_made(self):
        budget = Budget(max_usd=0.05, ledger_path=self.ledger)
        made = []

        def call():
            made.append(1)
            return 0.01

        budget.check(0.04)  # could reach 0.04 of 0.05: allowed
        budget.record(call(), model="acme/small")
        most = self.prices.max_call_cost("acme", "small", "a prompt", max_output_tokens=5_000)
        self.assertAlmostEqual(most, 0.040005)  # $0.01 spent + this could pass $0.05
        with self.assertRaisesRegex(BudgetExceeded, "No call started"):
            budget.check(most)
            budget.record(call())  # never reached
        self.assertEqual(len(made), 1)

    def test_the_cap_holds_across_calls(self):
        budget = Budget(max_usd=0.10, ledger_path=self.ledger)
        for _ in range(3):
            budget.check(0.03)
            budget.record(0.03)
        self.assertAlmostEqual(budget.spent, 0.09)
        with self.assertRaises(BudgetExceeded):
            budget.check(0.03)

    def test_the_ledger_is_gate1s_jsonl(self):
        budget = Budget(max_usd=1.0, ledger_path=self.ledger)
        budget.record(0.0123, model="acme/small", item_id="d01")
        row = json.loads(self.ledger.read_text(encoding="utf-8"))
        self.assertEqual((row["cost_usd"], row["item_id"]), (0.0123, "d01"))
        self.assertAlmostEqual(Budget(max_usd=1.0, ledger_path=self.ledger).spent, 0.0123)  # read back

    def test_zero_budget_refuses_everything(self):
        with self.assertRaises(BudgetExceeded):
            Budget(max_usd=0, ledger_path=self.ledger).check(0.000001)


if __name__ == "__main__":
    unittest.main()
