import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from math import log1p, sqrt
from pathlib import Path
from unittest.mock import patch

from macro_agent.adapters.toy import load_case
from macro_agent.algorithm_combiner import ALGORITHMS, combine
from macro_agent.adaptive_scheduler import POLICIES, Scheduler
from macro_agent.common import digest, read_json
from macro_agent.dsh_host import ROOT, act, initialize
from macro_agent.evaluator import evaluate
from macro_agent.geometry import legality
from research.algorithm_combiner.adaptive_experiment import configurations, inputs
from research.algorithm_combiner.verify_adaptive import audit

MOVE, SWAP = ALGORITHMS
CASE = ROOT / "cases/toy/connected_groups.json"


def stable(value):
    if isinstance(value, dict):
        return {k: stable(v) for k, v in value.items() if k != "elapsed_seconds"}
    if isinstance(value, list):
        return [stable(v) for v in value]
    return value


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.case = load_case(CASE)

    def run_adaptive(self, **kwargs):
        return combine(self.case, mode="adaptive", **kwargs)

    def test_discounted_cost_and_gain_use_only_prior_feedback(self):
        scheduler = Scheduler(ALGORITHMS, "adaptive", 7)
        free = {MOVE: 20, SWAP: 10}
        self.assertEqual(scheduler.choose(free, 40)["algorithm"], MOVE)
        scheduler.observe(MOVE, 4, .08, True)
        self.assertEqual(scheduler.choose(free, 36)["algorithm"], SWAP)
        scheduler.observe(SWAP, 4, .04, True)
        decision = scheduler.choose(free, 32)
        self.assertEqual(decision["algorithm"], MOVE)
        self.assertEqual(decision["allocated_budget"], 2)
        self.assertAlmostEqual(decision["scores"][MOVE]["mean"], .02)
        self.assertAlmostEqual(decision["scores"][MOVE]["bonus"], .01 * sqrt(log1p(7) / 3))
        scheduler.observe(MOVE, 2, 0, False)
        self.assertAlmostEqual(scheduler.choose(free, 30)["scores"][MOVE]["mean"], .045 / 4.25)
        self.assertEqual(scheduler.width[MOVE], 4)

    def test_exploration_revisits_a_previously_unproductive_strategy(self):
        scheduler = Scheduler(ALGORITHMS, "adaptive", 7)
        scheduler.observe(SWAP, 4, 0, False)
        scheduler.observe(MOVE, 4, .04, True)
        for _ in range(20):
            if scheduler.choose({MOVE: 30, SWAP: 10}, 40)["algorithm"] == SWAP:
                break
            scheduler.observe(MOVE, 2, .02, True)
        else:
            self.fail("never revisited swap")

    def test_each_evaluation_is_charged_once_and_no_paid_prefix_is_repeated(self):
        for budget in (0, 1, 2, 3, 5, 8, 39, 40, 80, 151):
            with self.subTest(budget=budget), patch("macro_agent.algorithm_combiner.evaluate",
                                                    wraps=evaluate) as host:
                _, report = self.run_adaptive(total_budget=budget)
                keys = [digest([c.args[0], c.args[1]]) for c in host.call_args_list]
                self.assertEqual(len(keys), len(set(keys)))
                self.assertEqual(len(keys), report["evaluated"])
                self.assertEqual(sum(report["evaluations_by_algorithm"].values()), len(keys))
                self.assertEqual(budget - len(keys), report["unused_budget"])
                self.assertGreaterEqual(report["unused_budget"], 0)
                if budget >= 2:
                    self.assertEqual([s["algorithm"] for s in report["stages"][:2]], report["probe_order"])
                    self.assertCountEqual(report["probe_order"], ALGORITHMS)

    def test_illegal_proposals_cost_budget_and_never_change_state(self):
        self.case = load_case(CASE.with_name("blocked_channel.json"))
        best, report = self.run_adaptive()
        self.assertEqual(report["after"]["weighted_hpwl"], 779)
        self.assertEqual(digest(best), report["state_id"])
        self.assertFalse(legality(best))
        self.assertTrue(any(s["legal"] < s["evaluated"] for s in report["stages"]))
        parent = self.case
        targets = [m["id"] for m in parent["macros"] if not m["fixed"]]
        for stage in report["stages"]:
            self.assertEqual(stage["parent_state_id"], digest(parent))
            self.assertEqual(stage["evaluated"], stage["legal"] + sum(stage["errors"].values()))
            if stage["accepted"]:
                parent, receipt = evaluate(parent, {"moves": stage["best_moves"]}, targets)
                self.assertTrue(receipt["improved"])
            else:
                self.assertEqual(stage["reward_per_evaluation"], 0)
            self.assertEqual(stage["state_id"], digest(parent))
        self.assertEqual(best, parent)

    def test_plateau_reuses_ranked_pools_and_terminates(self):
        self.case["nets"] = []
        from macro_agent.algorithm_combiner import _proposals
        with patch("macro_agent.algorithm_combiner._proposals", wraps=_proposals) as source:
            best, report = self.run_adaptive(total_budget=80)
        self.assertEqual(source.call_count, 2)
        self.assertEqual(report["stop_reason"], "no_improvement")
        self.assertEqual(report["evaluations_by_algorithm"], {MOVE: 12, SWAP: 10})
        self.assertEqual([s["skipped_prefix"] for s in report["stages"]], [0, 0, 4, 4])
        self.assertIsNone(report["improvement_pct"])
        self.assertEqual(best, self.case)

    def test_zero_budget_fixed_and_single_movable_macro(self):
        self.assertEqual(self.run_adaptive(total_budget=0)[1]["stop_reason"], "evaluation_budget")
        for m in self.case["macros"]:
            m["fixed"] = True
        _, report = self.run_adaptive()
        self.assertEqual((report["stop_reason"], report["evaluated"]), ("no_candidates", 0))
        self.case["macros"][-1]["fixed"] = False
        _, report = self.run_adaptive(algorithms=ALGORITHMS[::-1])
        self.assertTrue(report["evaluated"])
        self.assertEqual(report["evaluations_by_algorithm"][SWAP], 0)

    def test_determinism_isolation_and_controls(self):
        original = deepcopy(self.case)
        for policy in POLICIES:
            with self.subTest(policy=policy):
                _, first = self.run_adaptive(policy=policy)
                _, second = self.run_adaptive(policy=policy)
                self.assertEqual(stable(first), stable(second))
                self.assertEqual(self.case, original)
                if policy == "fixed_batch":
                    self.assertTrue(all(s["target_batch"] == 4 for s in first["stages"]))
                if policy == "greedy":
                    self.assertTrue(all(score["bonus"] == 0 for s in first["stages"]
                                        for score in s["scores"].values()))

    def test_invalid_controls_and_rounds_rejected_before_spending(self):
        with patch("macro_agent.algorithm_combiner.evaluate") as host:
            for options in (dict(policy="random"), dict(mode="relay", policy="greedy"),
                            dict(mode="adaptive", rounds=2), dict(mode="adaptive", policy="unknown")):
                with self.assertRaises(ValueError):
                    combine(self.case, **options)
            host.assert_not_called()

    def test_host_caps_retries_and_stale_requests(self):
        (ROOT / "runs").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "runs") as tmp:
            state = initialize(Path(tmp) / "run", CASE)
            state["counts"]["evaluations"] = 151
            request = dict(tool="run_combiner", state_id=digest(self.case), mode="adaptive", total_budget=100)
            result = act(state, request, "a")
            self.assertEqual(result["total_budget"], 9)
            self.assertEqual(result["remaining_evaluations"], 0)
            self.assertEqual(act(state, request, "a"), result)
            self.assertEqual(act(state, request, "b")["error"], "stale_state")
            self.assertEqual(state["counts"]["evaluations"], 160)
            self.assertEqual(digest(state["case"]), result["state_id"])

    def test_cases_and_experiment_design(self):
        cases = list(inputs())
        self.assertEqual(len({c["case_id"] for c in cases}), 15)
        self.assertEqual(len(dict(configurations(40))), 15)
        self.assertEqual(len(list(inputs(pilot=True))), 9)
        self.assertEqual(len(dict(configurations(40, pilot=True))), 14)
        for case in cases:
            best, report = combine(case, mode="adaptive", total_budget=20, seed=19)
            self.assertFalse(legality(best))
            self.assertLessEqual(report["after"]["weighted_hpwl"], report["before"]["weighted_hpwl"])
            audit(case, report)

    def test_probe_is_invariant_to_input_order_and_responds_to_geometry(self):
        starts = set()
        for case in inputs():
            best, report = combine(case, mode="adaptive")
            reverse, other = combine(case, ALGORITHMS[::-1], mode="adaptive")
            self.assertEqual(report["probe_order"], other["probe_order"])
            self.assertEqual(best, reverse)
            starts.add(report["probe_order"][0])
        self.assertEqual(starts, set(ALGORITHMS))

    def test_audit_detects_corrupted_choices_costs_and_rewards(self):
        _, report = self.run_adaptive()
        audit(self.case, report)
        for key, value in (("reward_per_evaluation", 1), ("skipped_prefix", 2),
                           ("remaining_budget", 0), ("reason", "random"), ("parent_state_id", "bad")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                broken = deepcopy(report)
                broken["stages"][2][key] = value
                audit(self.case, broken)
        broken = deepcopy(report)
        broken["stages"][2]["scores"][MOVE]["bonus"] += 1
        with self.assertRaisesRegex(ValueError, "decision score"):
            audit(self.case, broken)
        report["preview_estimates"][SWAP] += 1
        with self.assertRaisesRegex(ValueError, "preview"):
            audit(self.case, report)

    def test_cli_accepts_custom_order_and_does_not_overwrite_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "adaptive.json"
            cmd = [sys.executable, str(ROOT / "examples/run_algorithm_combiner.py"), "--adaptive",
                   "--case", str(CASE), "--algorithms", SWAP, MOVE, "--output", str(output)]
            subprocess.run(cmd, cwd=tmp, capture_output=True, check=True)
            report = read_json(output)["runs"][0]
            self.assertEqual(report["stages"][0]["algorithm"], SWAP)
            self.assertEqual(report["version"], "0.3")
            self.assertNotEqual(subprocess.run([*cmd, "--relay"], cwd=tmp, capture_output=True).returncode, 0)
            self.assertNotEqual(subprocess.run([*cmd, "--case", str(output)], cwd=tmp,
                                               capture_output=True).returncode, 0)
            self.assertEqual(read_json(output)["runs"][0], report)
