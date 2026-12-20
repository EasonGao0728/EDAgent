import csv
import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from macro_agent.adapters.toy import load_case
from macro_agent.algorithm_combiner import ALGORITHMS, combine
from macro_agent.common import digest, read_json
from macro_agent.dsh_host import ROOT, act, candidate_capacity, candidates, initialize
from macro_agent.evaluator import evaluate
from macro_agent.geometry import legality, metrics
from research.algorithm_combiner.verify_relay import replay

CASES = ROOT / "cases/toy"


class RelayTests(unittest.TestCase):
    def setUp(self):
        self.case = load_case(CASES / "connected_groups.json")

    def test_both_directions_replay_each_stage_on_its_actual_parent(self):
        for name, sequence, scores in [
            ("connected_groups", ALGORITHMS, [2053, 1945]),
            ("connected_groups", ALGORITHMS[::-1], [2037, 1945]),
            ("blocked_channel", ALGORITHMS, [1107, 1077]),
            ("blocked_channel", ALGORITHMS[::-1], [1108, 1058]),
        ]:
            with self.subTest(case=name, sequence=sequence):
                case = load_case(CASES / f"{name}.json")
                original = deepcopy(case)
                with patch("macro_agent.algorithm_combiner.candidates", wraps=candidates) as source:
                    best, report = combine(case, sequence, mode="relay")
                self.assertEqual(original, case)
                self.assertEqual(source.call_count, 2)
                self.assertEqual(report["accepted_path"], list(sequence))
                self.assertEqual([s["after_weighted_hpwl"] for s in report["stages"]], scores)
                targets = [m["id"] for m in case["macros"] if not m["fixed"]]
                parent = case
                for stage, call in zip(report["stages"], source.call_args_list):
                    self.assertEqual(call.args[0], parent)
                    self.assertEqual(stage["parent_state_id"], digest(parent))
                    self.assertEqual(stage["before_weighted_hpwl"], metrics(parent)["weighted_hpwl"])
                    parent, record = evaluate(parent, {"moves": stage["best_moves"]}, targets)
                    self.assertTrue(record["improved"])
                    self.assertEqual(stage["state_id"], digest(parent))
                self.assertEqual(parent, best)
                self.assertEqual(report["state_id"], digest(best))
                self.assertEqual(best["macros"][0], original["macros"][0])
                self.assertFalse(legality(best))

    def test_candidate_capacity_matches_both_generators(self):
        for n in range(7):
            case = deepcopy(self.case)
            case["macros"] = case["macros"][:n]
            for macro in case["macros"]:
                macro["fixed"] = False
            for algorithm in ALGORITHMS:
                self.assertEqual(candidate_capacity(algorithm, n), len(list(candidates(case, algorithm, 100))))

    def test_verifier_rejects_corrupted_stage_evidence(self):
        _, report = combine(self.case, mode="relay", rounds=2)
        replay(self.case, report)
        for key, value in (("parent_state_id", "stale"), ("best_moves", [{"macro_id": "unknown"}]),
                           ("remaining_budget", 40), ("round", 0), ("algorithm", ALGORITHMS[0])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                broken = deepcopy(report)
                broken["stages"][1][key] = value
                replay(self.case, broken)
        report["accepted_path"].pop()
        with self.assertRaisesRegex(ValueError, "accepted path"):
            replay(self.case, report)

    def test_rejection_never_undoes_an_earlier_gain_or_skips_the_other_tool(self):
        for names, accepted in [(ALGORITHMS, [True, False]), (ALGORITHMS[::-1], [False, True])]:
            _, report = combine(self.case, names, mode="relay", order="host", total_budget=2)
            self.assertEqual(report["after"]["weighted_hpwl"], 2080)
            self.assertEqual([s["accepted"] for s in report["stages"]], accepted)
            rejected = report["stages"][accepted.index(False)]
            self.assertEqual(rejected["parent_state_id"], rejected["state_id"])
            self.assertFalse(rejected["best_moves"])

    def test_no_repeat_of_paid_prefix_on_unchanged_parent(self):
        case = load_case(CASES / "blocked_channel.json")
        with patch("macro_agent.algorithm_combiner.evaluate", wraps=evaluate) as host:
            _, report = combine(case, mode="relay", order="host", rounds=3, total_budget=7)
        keys = [digest([c.args[0], c.args[1]]) for c in host.call_args_list]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(report["stages"][3]["skipped_prefix"], 1)
        self.assertTrue(report["stages"][3]["accepted"])
        self.assertEqual(report["stages"][4]["skipped_prefix"], 0)

    def test_budget_counts_all_calls_and_preserves_every_checkpoint(self):
        for budget in (0, 1, 3, 7, 8, 25, 40, 80, 100):
            with self.subTest(budget=budget), patch("macro_agent.algorithm_combiner.evaluate",
                                                    wraps=evaluate) as host:
                _, report = combine(self.case, mode="relay", total_budget=budget, rounds=2)
                self.assertEqual(host.call_count, report["evaluated"])
                self.assertLessEqual(host.call_count, budget)
                left, parent = budget, digest(self.case)
                for stage in report["stages"]:
                    self.assertEqual(stage["parent_state_id"], parent)
                    self.assertLessEqual(stage["after_weighted_hpwl"], stage["before_weighted_hpwl"])
                    self.assertLessEqual(stage["evaluated"], stage["allocated_budget"])
                    self.assertEqual(stage["evaluated"], stage["legal"] + sum(stage["errors"].values()))
                    left -= stage["evaluated"]
                    self.assertEqual(stage["remaining_budget"], left)
                    parent = stage["state_id"]
                self.assertEqual(parent, report["state_id"])
                self.assertEqual(left, report["unused_budget"])

    def test_early_stop_fixed_macros_empty_nets_and_zero_budget(self):
        with patch("macro_agent.algorithm_combiner.candidates") as source:
            _, empty = combine(self.case, mode="relay", total_budget=0)
            source.assert_not_called()
        self.assertEqual(empty["stop_reason"], "evaluation_budget")
        self.case["nets"] = []
        best, report = combine(self.case, mode="relay", rounds=5)
        self.assertEqual(best, self.case)
        self.assertIsNone(report["improvement_pct"])
        self.assertEqual(report["stop_reason"], "no_improvement")
        self.assertEqual(report["evaluated"], 8)
        for macro in self.case["macros"]:
            macro["fixed"] = True
        _, report = combine(self.case, mode="relay")
        self.assertEqual(report["stop_reason"], "no_candidates")
        self.assertEqual(report["stages"], [])

    def test_deterministic_multiple_rounds_and_illegal_proposals(self):
        case = load_case(CASES / "blocked_channel.json")
        def run():
            best, report = combine(case, ALGORITHMS[::-1], mode="relay", rounds=2)
            report.pop("elapsed_seconds")
            for stage in report["stages"]:
                stage.pop("elapsed_seconds")
            return best, report
        best, report = run()
        self.assertEqual((best, report), run())
        self.assertEqual([s["evaluated"] for s in report["stages"]], [6, 14, 6, 14])
        self.assertTrue(any(s["legal"] < s["evaluated"] for s in report["stages"]))
        self.assertEqual(report["after"]["weighted_hpwl"], 928)
        self.assertFalse(legality(best))

    def test_reject_invalid_mode_and_rounds_before_generating(self):
        with patch("macro_agent.algorithm_combiner.candidates") as source:
            for mode, rounds in (("dynamic", 1), ("independent", 2), ("relay", False),
                                 ("relay", 1.5), ("relay", 0), ("relay", -1)):
                with self.subTest(mode=mode, rounds=rounds), self.assertRaises(ValueError):
                    combine(self.case, mode=mode, rounds=rounds)
            source.assert_not_called()

    def test_host_clamp_single_debit_replay_and_stale_guard(self):
        (ROOT / "runs").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "runs") as tmp:
            state = initialize(Path(tmp) / "run", CASES / "connected_groups.json")
            state["counts"]["evaluations"] = 152
            action = dict(tool="run_combiner", state_id=digest(self.case), total_budget=40,
                          mode="relay", rounds=2, algorithms=list(ALGORITHMS))
            result = act(state, action, "s1")
            self.assertEqual(result["total_budget"], 8)
            self.assertEqual(result["remaining_evaluations"], 0)
            self.assertTrue(result["accepted"])
            self.assertEqual(digest(state["case"]), result["state_id"])
            self.assertEqual(state["baseline"], self.case)
            restored = json.loads(json.dumps(state))
            self.assertEqual(act(restored, action, "s1"), result)
            self.assertEqual(restored, state)
            self.assertEqual(act(state, action, "s2")["error"], "stale_state")
            stopped = act(state, dict(action, state_id=result["state_id"]), "s3")
            self.assertFalse(stopped["accepted"])
            self.assertEqual(stopped["evaluated"], 0)
            self.assertEqual(state["counts"]["evaluations"], 160)

    def test_cli_runs_matched_single_controls_and_both_orders(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "relay.json"
            subprocess.run([sys.executable, str(ROOT / "examples/run_algorithm_combiner.py"),
                            "--case", str(CASES / "blocked_channel.json"), "--compare-relay",
                            "--rounds", "2", "--output", str(output)], cwd=tmp, check=True, capture_output=True)
            reports = read_json(output)["runs"]
            self.assertEqual(len(reports), 7)
            self.assertEqual([r.get("rounds") for r in reports], [None] * 3 + [2, 2, 4, 4])
            self.assertEqual(len({r["parent_state_id"] for r in reports}), 1)
            with output.with_suffix(".csv").open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([r["state_id"] for r in rows], [r["state_id"] for r in reports])
            self.assertEqual(rows[4]["accepted_path"], "swap_v1>neighbor_v1>swap_v1>neighbor_v1")
