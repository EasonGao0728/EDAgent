from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from macro_agent.adapters.toy import load_case, validate_case
from macro_agent.common import digest, read_json
from macro_agent.evaluator import evaluate
from macro_agent.geometry import legality
from macro_agent.placement_rules import ranked
from macro_agent.rule_evolution import trial
from macro_agent.rule_refinement import refine
from research.algorithm_combiner import def_candidate as adapter
from research.placement_rules.iterative_experiment import (ROOT, generate, manifest, methods,
                                                           verify_examples, verify_matrix)
from research.placement_rules.layouts import iterative_holdout
from research.placement_rules.run_rule import SHARED, load_rule
from research.placement_rules.verify_refinement import replay_path


class RefinementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rule = load_rule(SHARED)
        cls.cases = iterative_holdout()

    def setUp(self):
        self.case = load_case(ROOT / "cases/toy/blocked_channel.json")

    def test_single_budget_and_immutable_parents(self):
        original = deepcopy(self.case)
        with patch("macro_agent.rule_refinement.evaluate", wraps=evaluate) as host:
            best, r = refine(self.case, self.rule, 8)
        self.assertEqual(self.case, original)
        self.assertEqual((host.call_count, r["evaluated"], r["accepted"], r["unused"]), (8, 8, 8, 0))
        self.assertEqual((r["before"], r["after"]), (1157, 852))
        for i, (stage, call) in enumerate(zip(r["stages"], host.call_args_list, strict=True)):
            self.assertEqual(stage["parent"], digest(call.args[0]))
            self.assertEqual(stage["remaining"], 7 - i)
            self.assertLess(stage["after"], stage["before"])
        self.assertEqual(replay_path(self.case, self.rule, 8, 7, 1, r), best)
        self.assertFalse(legality(best))

    def test_frozen_equivalence_and_partial_last_batch(self):
        for budget in (1, 3, 8):
            frozen, _ = trial(self.case, self.rule, budget)
            actual, r = refine(self.case, self.rule, budget, width=8)
            self.assertEqual(actual, frozen)
            self.assertEqual(len(r["stages"]), 1)
        _, r = refine(self.case, self.rule, 5, width=2)
        self.assertEqual([len(s["records"]) for s in r["stages"]], [2, 2, 1])
        replay_path(self.case, self.rule, 5, 7, 2, r)

    def test_miss_continues_from_next_action_without_reranking(self):
        case = next(c for c in self.cases if c["case_id"] == "rule_iterative_test_fan_20_2")
        with patch("macro_agent.rule_refinement.ranked", wraps=ranked) as ranker:
            _, r = refine(case, self.rule)
        self.assertEqual((ranker.call_count, r["evaluated"], r["accepted"]), (7, 8, 7))
        last = r["stages"][-1]
        self.assertEqual(last["winner"], 1)
        self.assertGreaterEqual(last["records"][0]["after"], last["before"])
        self.assertLess(last["records"][1]["after"], last["before"])
        replay_path(case, self.rule, 8, 7, 1, r)

    def test_illegal_moves_charged_once_and_exhaustion_keeps_parent(self):
        case = validate_case(dict(case_id="boxed", adapter="toy", units="abstract_units",
                                  core=dict(x=0, y=0, width=8, height=8), nets=[],
                                  macros=[dict(id="a", x=0, y=0, width=8, height=8)]))
        best, r = refine(case, self.rule)
        records = r["stages"][0]["records"]
        self.assertEqual((r["evaluated"], r["unused"], r["accepted"]), (6, 2, 0))
        self.assertEqual(len({digest(a["batch"]) for a in records}), 6)
        self.assertTrue(all(not a["legal"] for a in records))
        self.assertEqual(best, case)
        replay_path(case, self.rule, 8, 7, 1, r)

    def test_zero_budget_scope_and_malformed_limits(self):
        for cap, ids in ((0, None), (8, [])):
            with patch("macro_agent.rule_refinement.evaluate") as host:
                best, r = refine(self.case, self.rule, cap, targets=ids)
            host.assert_not_called()
            self.assertEqual(best, self.case)
            self.assertEqual(r["unused"], cap)
            self.assertEqual(r["stages"], [])
            replay_path(self.case, self.rule, cap, 7, 1, r, targets=ids)
        for bad in (True, -1, 9, 1.2):
            with self.assertRaises(ValueError):
                refine(self.case, self.rule, bad)
            with self.assertRaises(ValueError):
                refine(self.case, self.rule, width=bad)
        for bad in (["fixed_left"], ["large", "large"]):
            with self.assertRaises(ValueError):
                refine(self.case, self.rule, 0, targets=bad)

    def test_restricted_scope_stays_fixed_across_parents(self):
        best, r = refine(self.case, self.rule, targets=["large"])
        self.assertGreater(r["accepted"], 1)
        for before, after in zip(self.case["macros"], best["macros"], strict=True):
            if before["id"] != "large":
                self.assertEqual(before, after)
        replay_path(self.case, self.rule, 8, 7, 1, r, targets=["large"])

    def test_replay_detects_missing_or_replaced_evidence(self):
        _, r = refine(self.case, self.rule)
        for field in ("parent", "winner", "remaining", "state_id", "generated", "features", "after", "batch"):
            broken = deepcopy(r)
            stage = broken["stages"][1]
            holder = stage if field in stage else stage["records"][0]
            holder[field] = None
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay_path(self.case, self.rule, 8, 7, 1, broken)
        r["stages"].pop()
        with self.assertRaisesRegex(ValueError, "unspent"):
            replay_path(self.case, self.rule, 8, 7, 1, r)

    def test_def_pin_improvement_even_with_zero_center_gain(self):
        source = (adapter.SAMPLE / "baseline.def").read_bytes()
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            r = adapter.preview(adapter.SAMPLE, out / "path", 8, rule=self.rule, iterative=True)
            self.assertEqual((r["before_dbu"], r["after_dbu"], r["evaluated"]), (204000, 70000, 8))
            self.assertTrue(r["readback"])
            self.assertFalse(r["native_execution"])
            stages = r["trace"]["stages"]
            self.assertEqual([s["winner"] for s in stages], [0, 1, None])
            self.assertEqual(stages[1]["records"][1]["features"]["interval"], 0)
            self.assertEqual(stages[1]["before"] - stages[1]["after"], 6000)
            saved = adapter.read_def(out / "path/candidate.def")
            self.assertEqual(digest(saved), r["trace"]["state_id"])
            self.assertEqual((adapter.SAMPLE / "baseline.def").read_bytes(), source)
            for cap, expected in ((0, 204000), (1, 76000), (2, 76000), (3, 70000)):
                folder = out / str(cap)
                result = adapter.preview(adapter.SAMPLE, folder, cap, rule=self.rule, iterative=True)
                self.assertEqual(result["after_dbu"], expected)
                self.assertEqual((folder / "candidate.def").exists(), cap != 0)

    def test_def_rejects_corrupt_final_readback_or_unscored_mode(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "bad"
            with self.assertRaises(ValueError):
                adapter.preview(adapter.SAMPLE, out, 8, iterative=True)
            render = adapter.render
            with patch.object(adapter, "render", side_effect=lambda *a: render(*a).replace("west A", "east A")):
                with self.assertRaisesRegex(ValueError, "semantic mismatch"):
                    adapter.preview(adapter.SAMPLE, out, 8, rule=self.rule, iterative=True)
            self.assertFalse((out / "candidate.def").exists())

    def test_manifest_and_summary_replay_and_sandbox_failure(self):
        strategies = methods()
        saved = Path(__file__).resolve().parents[1] / "research/placement_rules/manifest-v0.4.json"
        self.assertEqual(manifest(self.cases, strategies), read_json(saved))
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            small = {label: strategies[label] for label in ("frozen", "selected")}
            generate(out, self.cases[:1], small)
            verify_matrix(out, self.cases[:1], small, check_summary=False)
            (out / "summary.csv").write_text("modified", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "summary mismatch"):
                verify_matrix(out, self.cases[:1], small, check_summary=True)
            worker = Mock()
            worker.run.return_value = dict(ok=False, error="timeout")
            with self.assertRaisesRegex(ValueError, "timeout"):
                verify_examples(out, self.rule, worker)
            self.assertFalse((out / "sandbox.json").exists())
