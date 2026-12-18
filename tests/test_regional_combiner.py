from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from macro_agent.adapters.toy import load_case
from macro_agent.algorithm_combiner import ALGORITHMS, combine
from macro_agent.common import digest, read_json
from macro_agent.dsh_host import ROOT, act, initialize
from macro_agent.evaluator import evaluate
from macro_agent.geometry import legality, metrics
from macro_agent.regional import partition
from research.algorithm_combiner.verify_regional import audit_regions

CASE = ROOT / "cases/toy/coupled_rows.json"


def regional(case, **kwargs):
    return combine(case, mode="regional", **kwargs)


class RegionalTests(unittest.TestCase):
    def setUp(self):
        self.case = load_case(CASE)

    def test_groups_and_cut_edges_follow_weights_not_input_order(self):
        groups, links = partition(self.case, 2)
        self.assertEqual(groups, {"R1": ["a", "b"], "R2": ["c", "d"]})
        self.assertEqual(links, [dict(regions=["R1", "R2"], endpoints=[["a", "c"]], strength=10)])
        self.case["macros"].reverse()
        self.case["nets"].reverse()
        self.assertEqual(partition(self.case, 2), (groups, links))
        next(n for n in self.case["nets"] if n["id"] == "bridge")["weight"] = 20
        self.assertIn(["a", "c"], partition(self.case, 2)[0].values())

    def test_joint_translation_escapes_local_plateau(self):
        original = deepcopy(self.case)
        local, baseline = regional(self.case, coordinate=False)
        best, report = regional(self.case)
        self.assertEqual(local, self.case)
        self.assertEqual(baseline["joint_accepted"], 0)
        self.assertEqual(report["joint_accepted"], 7)
        self.assertEqual(report["after"]["weighted_hpwl"], 3036)
        self.assertEqual(self.case, original)
        self.assertFalse(legality(best))
        self.assertEqual(metrics(best), report["after"])
        audit_regions(self.case, report)
        audit_regions(self.case, baseline)

    def test_local_improvement_cannot_override_global_regression(self):
        _, report = regional(self.case)
        rejected = [(s, t) for s in report["stages"] for t in s["attempts"] if t.get("local_only")]
        self.assertEqual(len(rejected), report["local_only_rejected"])
        self.assertTrue(rejected)
        stage, trial = rejected[0]
        self.assertEqual(stage["internal_before"] - trial["internal_hpwl"], 30)
        self.assertEqual(trial["weighted_hpwl"] - stage["before_weighted_hpwl"], 20)
        self.assertEqual(stage["state_id"], stage["parent_state_id"])
        self.assertIsNone(stage["winner"])

    def test_each_scope_compares_on_one_parent_and_pays_once_per_candidate(self):
        for budget in (0, 1, 2, 3, 8, 19, 41, 80):
            with self.subTest(budget=budget), patch("macro_agent.regional.evaluate", wraps=evaluate) as host:
                _, report = regional(self.case, total_budget=budget)
                self.assertEqual(host.call_count, report["evaluated"])
                self.assertLessEqual(report["global_used"], budget // 3)
                self.assertLessEqual(report["global_used"], 2)
                self.assertLessEqual(host.call_count, budget)
                actions = iter(host.call_args_list)
                for stage in report["stages"]:
                    for trial in stage["attempts"]:
                        parent, batch, allowed = next(actions).args
                        self.assertEqual(digest(parent), stage["parent_state_id"])
                        self.assertEqual(batch["moves"], trial["moves"])
                        self.assertTrue(all(m["macro_id"] in allowed for m in batch["moves"]))
                audit_regions(self.case, report)

    def test_no_edges_no_invented_neighbors_and_fixed_untouched(self):
        case = load_case(CASE.with_name("connected_groups.json"))
        best, report = regional(case)
        self.assertEqual(best["macros"][0], case["macros"][0])
        self.assertEqual(report["couplings"], [])
        self.assertNotIn("hub", sum(report["regions"].values(), []))
        self.assertFalse(any(s["phase"] == "joint" for s in report["stages"]))
        audit_regions(case, report)

    def test_empty_nets_all_fixed_and_single_region(self):
        _, report = regional(self.case, region_size=4)
        self.assertEqual(len(report["regions"]), 1)
        self.assertEqual(report["global_used"], 0)
        audit_regions(self.case, report)
        self.case["nets"].clear()
        unchanged, report = regional(self.case, total_budget=80)
        self.assertEqual(unchanged, self.case)
        self.assertEqual(report["stop_reason"], "no_improvement")
        self.assertIsNone(report["improvement_pct"])
        audit_regions(self.case, report)
        for m in self.case["macros"]:
            m["fixed"] = True
        _, report = regional(self.case)
        self.assertEqual(report["regions"], {})
        self.assertEqual(report["stop_reason"], "no_candidates")
        self.assertEqual(report["evaluated"], 0)
        audit_regions(self.case, report)

    def test_single_strategy_and_prototype_controls_replay(self):
        for order in ("guided", "host"):
            for names in (ALGORITHMS[:1], ALGORITHMS[1:], ALGORITHMS[::-1]):
                _, report = regional(self.case, algorithms=names, order=order, seed=19, global_swaps=False)
                self.assertEqual(report["global_used"], 0)
                self.assertTrue(set(report["accepted_path"]) <= set(names))
                audit_regions(self.case, report)

    def test_illegal_proposals_are_charged_and_results_repeat(self):
        best, report = regional(self.case)
        self.assertTrue(any(not t["legal"] for s in report["stages"] for t in s["attempts"]))
        second, repeated = regional(self.case)
        for r in (report, repeated):
            r.pop("elapsed_seconds")
        self.assertEqual(report, repeated)
        self.assertEqual(second, best)

    def test_audit_rejects_tampered_boundaries_moves_and_decisions(self):
        _, report = regional(self.case)
        for key in ("region", "edge", "move", "score", "winner", "budget"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                broken = deepcopy(report)
                joint = next(s for s in broken["stages"] if s["phase"] == "joint")
                if key == "region":
                    broken["regions"]["R2"].append("a")
                elif key == "edge":
                    broken["couplings"][0]["endpoints"] = [["b", "c"]]
                elif key == "move":
                    joint["attempts"][0]["moves"][0]["x"] += 1
                elif key == "score":
                    joint["attempts"][0]["weighted_hpwl"] -= 1
                elif key == "winner":
                    joint["winner"] = None
                else:
                    joint["remaining_budget"] += 1
                audit_regions(self.case, broken)

    def test_bad_configuration_cannot_spend_budget(self):
        with patch("macro_agent.regional.evaluate") as host:
            for size in (True, -1, 0, 1.5, 101):
                with self.assertRaises(ValueError):
                    regional(self.case, region_size=size)
            for options in (dict(rounds=2), dict(policy="budget_aware"), dict(coordinate=1), dict(global_swaps=1)):
                with self.assertRaises(ValueError):
                    regional(self.case, **options)
            with self.assertRaises(ValueError):
                combine(self.case, region_size=2)
            host.assert_not_called()

    def test_workbench_clamp_idempotence_and_stale_guard(self):
        (ROOT / "runs").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "runs") as tmp:
            state = initialize(Path(tmp) / "run", CASE)
            state["counts"]["evaluations"] = 147
            action = dict(tool="run_combiner", state_id=digest(self.case), mode="regional",
                          total_budget=40, region_size=2)
            result = act(state, action, "first")
            self.assertEqual(result["total_budget"], 13)
            self.assertEqual(result["remaining_evaluations"], 0)
            self.assertTrue(result["accepted"])
            self.assertEqual(result["state_id"], digest(state["case"]))
            self.assertEqual(act(state, action, "first"), result)
            self.assertEqual(act(state, action, "other")["error"], "stale_state")
            self.assertEqual(state["counts"]["evaluations"], 160)
            audit_regions(self.case, result)

    def test_cli_report_from_another_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "region.json"
            cmd = [sys.executable, str(ROOT / "examples/run_algorithm_combiner.py"), "--case", str(CASE),
                   "--region-size", "2", "--output", str(path)]
            self.assertNotEqual(subprocess.run(cmd, cwd=tmp, capture_output=True).returncode, 0)
            subprocess.run([*cmd, "--regional"], cwd=tmp, check=True, capture_output=True)
            audit_regions(self.case, read_json(path)["runs"][0])
