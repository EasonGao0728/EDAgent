import json
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from macro_agent.adapters.toy import load_case
from macro_agent.adaptive_scheduler import Scheduler
from macro_agent.algorithm_combiner import ALGORITHMS, combine
from macro_agent.common import digest, read_json
from macro_agent.dsh_host import ROOT, act, initialize
from macro_agent.evaluator import evaluate
from research.algorithm_combiner.scheduler_experiment import fresh_cases
from research.algorithm_combiner.verify_adaptive import audit

MOVE, SWAP = ALGORITHMS
CASE = ROOT / "cases/toy/connected_groups.json"
FREE = {MOVE: 30, SWAP: 10}


def run_budget(case, **kwargs):
    return combine(case, mode="adaptive", policy="budget_aware", **kwargs)


def without_time(report):
    result = deepcopy(report)
    result.pop("elapsed_seconds")
    for stage in result["stages"]:
        stage.pop("elapsed_seconds")
    return result


class BudgetSchedulerTests(unittest.TestCase):
    def test_miss_preserves_evidence_but_updates_rate(self):
        policy = Scheduler(ALGORITHMS, "budget_aware", 7)
        policy.observe(MOVE, 4, .08, True)
        policy.observe(SWAP, 4, 0, False)
        first = policy.choose(FREE, 40)["scores"]
        self.assertEqual(first[MOVE]["evidence"], 4)
        self.assertEqual(first[SWAP]["evidence"], 4)
        self.assertEqual(first[SWAP]["bonus_factor"], .25)
        policy.observe(MOVE, 2, 0, False)
        second = policy.choose(FREE, 40)["scores"]
        self.assertAlmostEqual(second[MOVE]["mean"], .045 / 4.25)
        self.assertEqual(second[SWAP]["evidence"], 4)
        self.assertEqual(second[MOVE]["evidence"], 6)
        policy.observe(MOVE, 4, .01, True)
        self.assertEqual(policy.choose(FREE, 40)["scores"][SWAP]["evidence"], 3)

    def test_last_slots_reduce_exploration_and_bonus_cannot_override_budget(self):
        policy = Scheduler(ALGORITHMS, "budget_aware", 7)
        policy.observe(MOVE, 4, .08, True)
        policy.observe(SWAP, 4, 0, False)
        early = policy.choose(FREE, 24)
        late = policy.choose(FREE, 1)
        for a in FREE:
            self.assertEqual(early["scores"][a]["bonus"], late["scores"][a]["bonus"] * 8)
        self.assertEqual(late["allocated_budget"], 1)

    def test_only_bonus_driven_batches_are_capped(self):
        policy = Scheduler(ALGORITHMS, "budget_aware", 7)
        policy.observe(SWAP, 4, 0, False)
        policy.observe(MOVE, 4, .01, True)
        for _ in range(40):
            decision = policy.choose(FREE, 40)
            if decision["reason"] == "budget_probe":
                break
            policy.observe(MOVE, 2, .01, True)
        self.assertEqual(decision["reason"], "budget_probe")
        self.assertEqual(decision["algorithm"], SWAP)
        self.assertEqual((decision["target_batch"], decision["allocated_budget"]), (8, 2))
        only_swap = policy.choose({MOVE: 0, SWAP: 10}, 40)
        self.assertEqual(only_swap["reason"], "budget_score")
        self.assertEqual(only_swap["allocated_budget"], 8)

    def test_exhaustion_and_stagnation_preserve_the_incumbent(self):
        case = load_case(CASE)
        case["nets"] = []
        best, report = run_budget(case, total_budget=80)
        self.assertEqual(best, case)
        self.assertEqual(report["stop_reason"], "no_improvement")
        audit(case, report)
        for m in case["macros"]:
            m["fixed"] = True
        best, report = run_budget(case)
        self.assertEqual(report["stop_reason"], "no_candidates")
        self.assertEqual(report["evaluated"], 0)
        audit(case, report)

    def test_new_data_are_distinct_and_legal(self):
        cases = [*fresh_cases(), *fresh_cases(confirm=True)]
        self.assertEqual(len({c["case_id"] for c in cases}), 30)
        self.assertEqual(len({digest(c["macros"]) for c in cases}), 30)
        for c in cases:
            _, report = run_budget(c, total_budget=21)
            audit(c, report)

    def test_guided_order_charges_once_and_handles_tiny_or_odd_caps(self):
        case = load_case(CASE)
        original = deepcopy(case)
        for budget in (0, 1, 2, 3, 7, 9, 39, 40, 79, 80):
            with self.subTest(budget=budget), patch("macro_agent.algorithm_combiner.evaluate",
                                                    wraps=evaluate) as host:
                best, report = run_budget(case, total_budget=budget)
                keys = [digest([c.args[0], c.args[1]]) for c in host.call_args_list]
                self.assertEqual(len(keys), len(set(keys)))
                self.assertEqual(report["evaluated"], len(keys))
                self.assertLessEqual(report["evaluated"], budget)
                self.assertEqual(digest(best), report["state_id"])
                self.assertEqual(report["effective_policy"], "budget_aware")
                self.assertEqual(case, original)
                audit(case, report)

    def test_unranked_order_reproduces_original_decisions(self):
        for case in (load_case(CASE), next(c for c in fresh_cases() if c["case_id"] == "tree_9")):
            old, original = combine(case, mode="adaptive", total_budget=80, order="host")
            new, report = run_budget(case, total_budget=80, order="host")
            self.assertEqual(old, new)
            self.assertEqual(report["effective_policy"], "adaptive")
            self.assertEqual(without_time(original)["stages"], without_time(report)["stages"])
            audit(case, report)

    def test_host_clamps_retries_and_rejects_research_controls(self):
        (ROOT / "runs").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "runs") as tmp:
            state = initialize(Path(tmp) / "run", CASE)
            state["counts"]["evaluations"] = 149
            action = dict(tool="run_combiner", mode="adaptive", policy="budget_aware",
                          state_id=digest(state["case"]), total_budget=40)
            with self.assertRaises(ValueError):
                act(state, dict(action, policy="full_probe"), "research")
            with self.assertRaises(ValueError):
                act(state, dict(action, mode="independent"), "bad")
            self.assertEqual(state["counts"]["evaluations"], 149)
            report = act(state, action, "x")
            self.assertEqual(report["version"], "0.3.1")
            self.assertEqual(report["total_budget"], 11)
            self.assertEqual(report["remaining_evaluations"], 0)
            self.assertEqual(act(json.loads(json.dumps(state)), action, "x"), report)
            self.assertEqual(act(state, action, "y")["error"], "stale_state")
            self.assertEqual(state["counts"]["evaluations"], 160)

    def test_reproducible_and_rejects_tampered_evidence(self):
        case = load_case(CASE)
        _, report = run_budget(case, total_budget=80)
        self.assertEqual(without_time(report), without_time(run_budget(case, total_budget=80)[1]))
        for key in ("evidence", "bonus_factor", "bonus", "score"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                broken = deepcopy(report)
                broken["stages"][2]["scores"][MOVE][key] += .1
                audit(case, broken)
        probe = next(s for s in report["stages"] if s["reason"] == "budget_probe")
        probe["allocated_budget"] += 1
        with self.assertRaisesRegex(ValueError, "budget"):
            audit(case, report)

    def test_cli_and_restricted_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            cmd = [sys.executable, str(ROOT / "examples/run_algorithm_combiner.py"),
                   "--case", str(CASE), "--output", str(path), "--policy", "budget_aware"]
            self.assertNotEqual(subprocess.run(cmd, cwd=tmp, capture_output=True).returncode, 0)
            self.assertFalse(path.exists())
            subprocess.run([*cmd, "--adaptive"], cwd=tmp, check=True, capture_output=True)
            report = read_json(path)["runs"][0]
            self.assertEqual(report["version"], "0.3.1")
            self.assertEqual(report["after"]["weighted_hpwl"], 950)
            audit(load_case(CASE), report)
