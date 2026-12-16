import csv
from copy import deepcopy
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from macro_agent.adapters.toy import load_case
from macro_agent.algorithm_combiner import ALGORITHMS, combine
from macro_agent.common import digest, read_json
from macro_agent.dsh_host import candidates
from macro_agent.evaluator import evaluate
from macro_agent.geometry import legality, metrics

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "cases/toy"


class CombinerTests(unittest.TestCase):
    def setUp(self):
        self.case = load_case(CASES / "connected_groups.json")

    def test_reference_results_and_replay_each_strategy_from_parent(self):
        for name, before, winner, expected in [
            ("connected_groups", 2145, "swap_v1", [(30, 10, 2053), (10, 3, 2037)]),
            ("blocked_channel", 1157, "neighbor_v1", [(24, 9, 1107), (6, 3, 1108)]),
        ]:
            with self.subTest(case=name):
                case = load_case(CASES / f"{name}.json")
                parent = deepcopy(case)
                selected, report = combine(case)
                self.assertEqual(case, parent)
                self.assertEqual(report["parent_state_id"], digest(parent))
                self.assertEqual(report["before"]["weighted_hpwl"], before)
                self.assertEqual(report["winner"], winner)
                self.assertEqual(report["after"], metrics(selected))
                self.assertEqual(report["state_id"], digest(selected))
                self.assertFalse(legality(selected))
                self.assertEqual(selected["macros"][0], case["macros"][0])
                targets = [m["id"] for m in parent["macros"] if not m["fixed"]]
                for algorithm, (count, improving, score) in zip(ALGORITHMS, expected):
                    row = report["trials"][algorithm]
                    self.assertEqual(row["generated"], count)
                    self.assertEqual(row["evaluated"], count)
                    self.assertEqual(row["legal_rate"], 1)
                    self.assertEqual(row["improving"], improving)
                    self.assertEqual(row["after_weighted_hpwl"], score)
                    self.assertAlmostEqual(row["improvement_pct"], 100 * (before - score) / before)
                    self.assertGreaterEqual(row["elapsed_seconds"], 0)
                    replay, record = evaluate(parent, {"moves": row["best_moves"]}, targets)
                    self.assertTrue(record["improved"])
                    self.assertEqual(digest(replay), row["best_state_id"])
                    if algorithm == winner:
                        self.assertEqual(replay, selected)
                self.assertEqual(report["unused_budget"], 40 - sum(x[0] for x in expected))
                json.dumps(report, allow_nan=False)

    def test_host_evaluation_is_the_hard_budget_and_reclaims_spare_slots(self):
        for budget, expected in [(0, [0, 0]), (1, [1, 0]), (7, [4, 3]),
                                 (25, [15, 10]), (100, [30, 10])]:
            with self.subTest(budget=budget), patch("macro_agent.algorithm_combiner.evaluate",
                                                    wraps=evaluate) as host:
                _, report = combine(self.case, total_budget=budget)
                self.assertEqual([t["evaluated"] for t in report["trials"].values()], expected)
                self.assertEqual(host.call_count, sum(expected))
                self.assertEqual(report["evaluated"], host.call_count)
                self.assertLessEqual(host.call_count, budget)
                self.assertTrue(all(digest(c.args[0]) == digest(self.case) for c in host.call_args_list))

    def test_mutating_generator_cannot_change_parent_or_another_trial(self):
        original = deepcopy(self.case)

        def unclean(snapshot, algorithm, cap):
            self.assertEqual(snapshot, original)
            proposals = list(candidates(snapshot, algorithm, cap))
            snapshot["nets"].clear()
            snapshot["macros"][0]["x"] = -10
            return iter(proposals)

        with patch("macro_agent.algorithm_combiner.candidates", unclean):
            selected, report = combine(self.case)
        self.assertEqual(report["after"]["weighted_hpwl"], 2037)
        selected["nets"].clear()
        self.assertEqual(self.case, original)

    def test_guided_order_changes_shortlist_but_not_full_optimum(self):
        _, simple = combine(self.case, total_budget=8, order="host")
        _, guided = combine(self.case, total_budget=8)
        self.assertEqual(simple["after"]["weighted_hpwl"], 2080)
        self.assertEqual(guided["after"]["weighted_hpwl"], 2037)
        for group in (["neighbor_v1"], ["swap_v1"], ALGORITHMS):
            self.assertEqual(combine(self.case, group)[0], combine(self.case, group, order="host")[0])

    def test_equal_hpwl_prefers_fewer_changes_independent_of_algorithm_order(self):
        # Only a is connected. Both proposals improve equally, but one also moves b.
        self.case["nets"] = [{"id": "pull", "nodes": ["a", "hub"], "weight": 1}]
        a = {"macro_id": "a", "x": 13, "y": 15}
        b = {"macro_id": "b", "x": 75, "y": 12}

        def tied(snapshot, algorithm, cap):
            yield {"moves": [a, b] if algorithm == "neighbor_v1" else [a]}

        with patch("macro_agent.algorithm_combiner.candidates", tied):
            for names in (ALGORITHMS, ALGORITHMS[::-1]):
                _, report = combine(self.case, names)
                self.assertEqual(report["winner"], "swap_v1")

    def test_illegal_fixed_and_blocked_moves_spend_budget_without_winning(self):
        case = load_case(CASES / "blocked_channel.json")
        offers = [{"moves": [move]} for move in [
            {"macro_id": "fixed_left", "x": 22, "y": 30},
            {"macro_id": "small_1", "x": 46, "y": 3},
            {"macro_id": "large", "x": 65, "y": 50},
        ]]
        with patch("macro_agent.algorithm_combiner.candidates", return_value=iter(offers)):
            selected, report = combine(case, ["neighbor_v1"], total_budget=3)
        row = report["trials"]["neighbor_v1"]
        self.assertEqual(row["evaluated"], 3)
        self.assertAlmostEqual(row["legal_rate"], 1 / 3)
        self.assertEqual(sum(row["errors"].values()), 2)
        self.assertEqual(metrics(selected)["weighted_hpwl"], 1107)
        self.assertEqual(selected["macros"][0], case["macros"][0])

    def test_more_evaluations_never_lose_an_incumbent(self):
        for order in ("host", "guided"):
            best = metrics(self.case)["weighted_hpwl"]
            for budget in range(41):
                _, report = combine(self.case, order=order, total_budget=budget)
                self.assertLessEqual(report["after"]["weighted_hpwl"], best)
                best = report["after"]["weighted_hpwl"]

    def test_seed_is_local_repeatable_and_independent_of_strategy_order(self):
        state = random.getstate()
        first, report = combine(self.case, total_budget=8, seed=31)
        second, again = combine(self.case, total_budget=8, seed=31)
        self.assertEqual(first, second)
        for result in (report, again):
            result.pop("elapsed_seconds")
            for trial in result["trials"].values():
                trial.pop("elapsed_seconds")
        self.assertEqual(report, again)
        reverse, _ = combine(self.case, ALGORITHMS[::-1], total_budget=8, seed=31)
        self.assertEqual(first, reverse)
        self.assertEqual(state, random.getstate())

    def test_equal_priority_cutoff_uses_seed(self):
        self.case["nets"] = []
        with patch("macro_agent.algorithm_combiner.evaluate", wraps=evaluate) as host:
            for seed in range(8):
                combine(self.case, total_budget=1, seed=seed)
        self.assertGreater(len({digest(call.args[1]) for call in host.call_args_list}), 1)

    def test_no_improvement_keeps_a_detached_baseline_even_at_zero_hpwl(self):
        self.case["nets"] = []
        selected, report = combine(self.case)
        self.assertEqual(selected, self.case)
        self.assertIsNone(report["winner"])
        self.assertIsNone(report["improvement_pct"])
        self.assertEqual(report["selection_reason"], "no_strict_improvement")
        self.assertEqual(report["state_id"], report["parent_state_id"])
        selected["macros"].clear()
        self.assertTrue(self.case["macros"])

    def test_all_worse_and_illegal_candidates_retain_baseline(self):
        # The first swap worsens the proxy. A lower rank never overrides legality.
        selected, report = combine(self.case, ["swap_v1"], total_budget=1, order="host")
        self.assertEqual(selected, self.case)
        row = report["trials"]["swap_v1"]
        self.assertGreater(row["best_legal_weighted_hpwl"], row["after_weighted_hpwl"])
        self.assertEqual(row["improvement_pct"], 0)
        self.assertFalse(row["best_moves"])
        for macro in self.case["macros"]:
            macro["fixed"] = macro["id"] != "a"
        self.case["macros"][1].update(x=0, y=0)
        self.case["blockages"] = [dict(x=12, y=0, width=2, height=14),
                                   dict(x=0, y=12, width=10, height=2)]
        selected, report = combine(self.case)
        self.assertEqual(selected, self.case)
        self.assertEqual(report["selection_reason"], "no_legal_candidates")
        self.assertEqual(report["evaluated"], 6)
        self.assertEqual(sum(report["trials"]["neighbor_v1"]["errors"].values()), 6)
        self.assertEqual(report["trials"]["neighbor_v1"]["legal_rate"], 0)
        self.assertIsNone(report["trials"]["swap_v1"]["legal_rate"])

    def test_zero_budget_and_all_fixed(self):
        with patch("macro_agent.algorithm_combiner.candidates") as source:
            selected, report = combine(self.case, total_budget=0)
            source.assert_not_called()
        self.assertEqual(selected, self.case)
        self.assertEqual(report["selection_reason"], "zero_budget")
        for macro in self.case["macros"]:
            macro["fixed"] = True
        selected, report = combine(self.case)
        self.assertEqual(selected, self.case)
        self.assertEqual(report["unused_budget"], 40)
        self.assertEqual(report["selection_reason"], "no_candidates")

    def test_reject_invalid_input_before_generating(self):
        for kwargs in ({"algorithms": []}, {"algorithms": "swap_v1"}, {"algorithms": ["new"]},
                       {"algorithms": ["swap_v1"] * 2}, {"total_budget": -1},
                       {"total_budget": True}, {"total_budget": 1.5}, {"order": "dynamic"},
                       {"seed": False}, {"seed": 3.2}):
            with self.subTest(args=kwargs), self.assertRaises(ValueError):
                combine(self.case, **kwargs)
        with self.assertRaises(ValueError):
            combine({**self.case, "adapter": "native"})
        self.case["macros"][1]["x"] = -1
        with self.assertRaisesRegex(ValueError, "invalid baseline"):
            combine(self.case)

    def test_cli_writes_same_budget_comparison_outside_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "results/report.json"
            subprocess.run([sys.executable, str(ROOT / "examples/run_algorithm_combiner.py"),
                            "--case", str(CASES / "blocked_channel.json"), "--compare",
                            "--budget", "8", "40", "--output", str(output)],
                           cwd=tmp, check=True, capture_output=True)
            reports = read_json(output)["runs"]
            self.assertEqual(len(reports), 12)
            self.assertEqual({r["total_budget"] for r in reports}, {8, 40})
            self.assertEqual(len({r["parent_state_id"] for r in reports}), 1)
            with output.with_suffix(".csv").open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([r["state_id"] for r in rows], [r["state_id"] for r in reports])


if __name__ == "__main__":
    unittest.main()
