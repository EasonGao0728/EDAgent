from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from macro_agent.adapters.toy import load_case, validate_case
from macro_agent.algorithm_combiner import ALGORITHMS, combine
from macro_agent.common import digest, read_json
from macro_agent.dsh_host import ROOT, act, initialize
from macro_agent.evaluator import evaluate
from macro_agent.geometry import legality
from macro_agent.regional_gain import GainQueue, Projection, _neighbors
from research.algorithm_combiner.verify_regional import audit_regions, projected_gain

CASE = ROOT / "cases/toy/coupled_rows.json"


def ranked(case, **options):
    return combine(case, mode="regional", region_policy="gain", **options)


class GainTests(unittest.TestCase):
    def setUp(self):
        self.case = load_case(CASE)

    def test_common_edge_cancels_for_translation_and_corrects_unequal_swaps(self):
        case = self.case
        case["macros"][2]["width"] = 10
        case["nets"].append(dict(id="many", nodes=["a", "b", "d", "east_c"], weight=5))
        estimate = Projection(case, _neighbors(case))
        for pair in ((("a", 25, 20), ("c", 25, 68)), (("a", 20, 68), ("c", 20, 20))):
            moves = [dict(macro_id=k, x=x, y=y) for k, x, y in pair]
            self.assertAlmostEqual(estimate.gain(pair), projected_gain(case, moves))
            self.assertAlmostEqual(estimate.gain(pair[::-1]), estimate.gain(pair))
        self.assertEqual(len(estimate.cache), 4)

    def test_projected_gain_cannot_override_full_hpwl(self):
        # The interior macro gets closer to three peers but cannot change the outer span.
        case = validate_case(dict(case_id="flat", adapter="toy", units="grid",
            core=dict(x=0, y=0, width=120, height=30),
            macros=[dict(id=str(i), x=x, y=10, width=4, height=4, fixed=i != 1)
                    for i, x in enumerate((0, 10, 90, 100))],
            nets=[dict(id="bus", nodes=["0", "1", "2", "3"])]))
        best, r = ranked(case)
        self.assertEqual(case, best)
        self.assertGreater(r["stages"][0]["projected_gain"], 0)
        self.assertFalse(r["accepted_path"])
        self.assertEqual(r["stop_reason"], "no_projected_gain")
        audit_regions(case, r)

    def test_local_first_preserves_the_disabled_joint_prefix(self):
        for name in ("coupled_rows", "blocked_channel", "connected_groups"):
            case = load_case(CASE.with_name(name + ".json"))
            _, local = ranked(case, coordinate=False)
            selected, r = ranked(case)
            self.assertEqual(r["joint_rule"], "local_first")
            self.assertEqual(r["stages"][:len(local["stages"])], local["stages"])
            self.assertLessEqual(r["after"]["weighted_hpwl"], local["after"]["weighted_hpwl"])
            self.assertFalse(legality(selected))
            audit_regions(case, r)
            audit_regions(case, local)

    def test_budget_boundary_uses_actual_remaining_and_latches_rule(self):
        for cap, rule in ((4, "compete"), (5, "local_first")):
            _, r = ranked(self.case, total_budget=cap)
            self.assertEqual(r["global_used"], 0)
            self.assertEqual(r["joint_rule"], rule)
            if rule == "compete":
                self.assertTrue(any(s["best_joint_gain"] and s["best_local_gain"] for s in r["stages"]))
            else:
                self.assertFalse(any(s["best_joint_gain"] and s["best_local_gain"] for s in r["stages"]))
            audit_regions(self.case, r)

    def test_illegal_destination_released_only_when_blocker_moves(self):
        queue = GainQueue(self.case, 7)
        move = dict(moves=[dict(macro_id="a", x=20, y=25)])
        queue.rejected_geometry(self.case, move)
        self.assertEqual(list(queue.blocked.values()), [{"b"}])
        queue.accepted(dict(moves=[dict(macro_id="d", x=25, y=78)]))
        self.assertTrue(queue.blocked)
        queue.accepted(dict(moves=[dict(macro_id="b", x=25, y=30)]))
        self.assertFalse(queue.blocked)

    def test_swap_has_one_charge_across_phases_even_in_reverse_order(self):
        case = self.case
        case["ports"] = [dict(id="north", x=24, y=90), dict(id="south", x=24, y=0)]
        case["nets"] = [dict(id="x", nodes=["a", "north"], weight=1),
                        dict(id="y", nodes=["c", "south"], weight=1)]
        queue = GainQueue(case, 7)
        moves = [dict(macro_id="a", x=20, y=68), dict(macro_id="c", x=20, y=20)]

        def streams(phase):
            if phase != 1:
                yield (() if not phase else ("R1", "R2")), "swap_v1", [dict(moves=moves if not phase else moves[::-1])]

        self.assertIsNotNone(queue.choose(case, True, streams, False))
        self.assertIsNone(queue.choose(case, False, streams, False))
        self.assertEqual(queue.generated, 2)

    def test_budget_count_immutability_and_determinism(self):
        original = deepcopy(self.case)
        for cap in (0, 1, 8, 40, 80):
            for algorithms in (ALGORITHMS, ALGORITHMS[:1], ALGORITHMS[1:], ALGORITHMS[::-1]):
                with patch("macro_agent.regional.evaluate", wraps=evaluate) as host:
                    _, r = ranked(self.case, total_budget=cap, algorithms=algorithms)
                self.assertEqual(host.call_count, r["evaluated"])
                self.assertLessEqual(host.call_count, cap)
                audit_regions(self.case, r)
        self.assertEqual(original, self.case)
        _, other = ranked(self.case, total_budget=80, algorithms=ALGORITHMS[::-1])
        for report in (r, other):
            report.pop("elapsed_seconds")
        self.assertEqual(r, other)

    def test_empty_graph_and_all_fixed_spend_nothing(self):
        self.case["nets"] = []
        for fixed in (False, True):
            for m in self.case["macros"]:
                m["fixed"] = fixed
            _, r = ranked(self.case)
            self.assertEqual(r["evaluated"], 0)
            self.assertEqual(r["stop_reason"], "no_projected_gain")
            self.assertIsNone(r["improvement_pct"])
            audit_regions(self.case, r)

    def test_bad_policy_mode_and_order_never_reach_host(self):
        with patch("macro_agent.regional.evaluate") as host:
            for opts in (dict(mode="adaptive", region_policy="gain"), dict(mode="regional", region_policy=True),
                         dict(mode="regional", order="host", region_policy="gain")):
                with self.assertRaises(ValueError):
                    combine(self.case, **opts)
            host.assert_not_called()

    def test_audit_rejects_fabricated_projection_count_rule_or_winner(self):
        _, r = ranked(self.case, total_budget=4)
        for key in ("projected_gain", "best_joint_gain", "joint_rule", "joint_evaluated", "generated"):
            broken = deepcopy(r)
            if key in broken:
                broken[key] = "local_first" if key == "joint_rule" else broken[key] + 1
            else:
                broken["stages"][0][key] += 10
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit_regions(self.case, broken)

    def test_host_refunds_unspent_budget_and_rejects_offline_controls(self):
        (ROOT / "runs").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "runs") as tmp:
            state = initialize(Path(tmp) / "run", CASE.with_name("blocked_channel.json"))
            action = dict(tool="run_combiner", state_id=digest(state["case"]), mode="regional",
                          total_budget=100, region_policy="gain")
            with self.assertRaises(ValueError):
                act(state, dict(action, region_policy="eager_gain"), "offline")
            state["counts"]["evaluations"] = 120
            result = act(state, action, "request")
            self.assertEqual(result["total_budget"], 40)
            self.assertEqual(result["unused_budget"], 8)
            self.assertEqual(result["remaining_evaluations"], 8)
            self.assertEqual(act(state, action, "request"), result)
            self.assertEqual(state["counts"]["evaluations"], 152)

    def test_cli_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "g.json"
            cmd = [sys.executable, str(ROOT / "examples/run_algorithm_combiner.py"), "--case", str(CASE),
                   "--region-policy", "gain", "--output", str(output)]
            self.assertNotEqual(subprocess.run(cmd, cwd=tmp, capture_output=True).returncode, 0)
            subprocess.run([*cmd, "--regional"], cwd=tmp, capture_output=True, check=True)
            report = read_json(output)["runs"][0]
            self.assertEqual(report["version"], "0.4.1")
            self.assertEqual(report["joint_accepted"], 7)
            self.assertEqual(report["after"]["weighted_hpwl"], 2316)
            audit_regions(self.case, report)
