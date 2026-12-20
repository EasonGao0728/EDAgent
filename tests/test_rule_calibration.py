from copy import deepcopy
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from macro_agent.adapters.toy import validate_case
from macro_agent.common import digest, read_json, write_json
from macro_agent.evaluator import evaluate
from macro_agent.geometry import hpwl
from macro_agent.placement_rules import compile_operator, local_features, ranked, validate_rule, validate_scoring
from macro_agent.rule_agent import selected_rule
from macro_agent.rule_calibration import CAPS, INTERVAL, calibrate, gate_passes
from macro_agent.rule_evolution import trial
from macro_agent.shared_nets import shared_features, shared_rank
from research.placement_rules.experiment import replay
from research.placement_rules.layouts import local_holdout, shared_development
from research.placement_rules.local_experiment import freeze, generate, verify_development
from research.placement_rules.run_rule import FROZEN, LOCAL, SHARED, load_rule
from research.placement_rules.shared_experiment import develop, matrix, methods


def two_blocks():
    return validate_case(dict(
        case_id="joint", adapter="toy", units="abstract_units", core=dict(x=0, y=0, width=60, height=60),
        macros=[dict(id="a", x=0, y=0, width=4, height=6), dict(id="b", x=20, y=0, width=8, height=6)],
        ports=[dict(id="out", x=40, y=50)],
        nets=[dict(id="pair", nodes=["a", "b"], weight=3),
              dict(id="multi", nodes=["a", "out", "b"], weight=5)]))


def exchange(case):
    return next((row, batch) for row, batch in shared_features(case, ["a", "b"], Random(7)) if row["swap"])


class CalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program, cls.control = develop()
        cls.training, cls.validation = shared_development()
        cls.rule = load_rule(SHARED)
        cls.previous = load_rule(LOCAL)

    def test_shared_pair_counted_once_and_sites_follow_replacement_centers(self):
        case = two_blocks()
        row, batch = exchange(case)
        self.assertFalse(row["conflict"])
        self.assertEqual((row["interval"], row["two_pin"], row["multi_pin"]), (0, 12, 10))
        candidate, receipt = evaluate(case, batch, ["a", "b"])
        self.assertTrue(receipt["legal"])
        self.assertEqual(hpwl(case) - hpwl(candidate), 22)
        self.assertEqual(-shared_rank(self.rule, row)[1], 22)
        case["macros"][0]["width"] = 8
        row, _ = exchange(case)
        self.assertEqual((row["two_pin"], row["multi_pin"]), (0, 0))

    def test_approximate_shared_gain_cannot_override_host(self):
        case = two_blocks()
        case["macros"][1].update(x=0, y=20)
        case["nets"] = case["nets"][1:]
        row, batch = exchange(case)
        self.assertEqual(row["multi_pin"], 10)
        _, receipt = evaluate(case, batch, ["a", "b"])
        self.assertTrue(receipt["legal"])
        self.assertFalse(receipt["improved"])
        # A false positive as the only paid choice must retain the input.
        with patch("macro_agent.rule_evolution.ranked", return_value=([(row, batch)], 13)):
            best, report = trial(case, self.rule, 1)
        self.assertEqual(best, case)
        self.assertEqual((report["evaluated"], report["gain"]), (1, 0))

    def test_fast_peer_bounds_and_conflicts_match_previous_kernel(self):
        for case in self.training:
            targets = [m["id"] for m in case["macros"] if not m["fixed"]]
            old = local_features(case, targets, Random(7))
            new = shared_features(case, targets, Random(7))
            for (a, x), (b, y) in zip(old, new, strict=True):
                self.assertEqual(x, y)
                for key in ("tie", "conflict", "interval", "swap"):
                    self.assertEqual(a[key], b[key])

    def test_known_miss_now_first_and_replay_detects_modified_correction(self):
        case = next(c for c in local_holdout() if c["case_id"] == "rule_local_test_fan_14_2")
        self.assertEqual(trial(case, self.previous, 1)[1]["after"], 11066)
        _, report = trial(case, self.rule, 1)
        self.assertEqual(report["after"], 11061)
        self.assertEqual({m["macro_id"] for m in report["records"][0]["batch"]["moves"]}, {"m10", "m11"})
        replay(case, self.rule, 1, 7, report)
        report["records"][0]["features"]["multi_pin"] += 1
        with self.assertRaisesRegex(ValueError, "proposal order"):
            replay(case, self.rule, 1, 7, report)

    def test_frozen_rule_regenerates_both_samplers_use_distinct_probes(self):
        self.assertEqual(freeze(self.program), read_json(SHARED))
        self.assertEqual(self.program["initial"], self.previous)
        self.assertEqual(self.rule, dict(two_pin=4, multi_pin=4))
        self.assertEqual(self.control["selected"], self.rule)
        self.assertEqual(self.program["generator"], "prefix_votes")
        self.assertEqual(self.control["generator"], "random")
        for arm in (self.program, self.control):
            self.assertEqual(arm["model_calls"], 0)
            self.assertEqual(len(arm["scores"]), 25)
            self.assertEqual(arm["generation_evaluations"], 21 * 8 + 18 * 3 * 8)
            self.assertFalse(arm["cross_design_certified"])
            for report in arm["training"]:
                self.assertEqual(report["evaluated"], 8)
                self.assertEqual(len({digest(a["batch"]) for a in report["records"]}), 8)
                self.assertLessEqual(report["evaluated"], report["pool"])
        self.assertEqual(len(list(matrix())), 576)

    def test_actual_host_cost_and_reconstructed_validation_prefixes(self):
        with patch("macro_agent.rule_evolution.evaluate", wraps=evaluate) as host:
            program = calibrate(self.training[:3], self.validation[:2], self.previous)
        self.assertEqual(host.call_count, program["generation_evaluations"])
        self.assertEqual(host.call_count, 3 * 8 + 2 * 3 * 8)
        rules = (self.previous, INTERVAL, program["proposed"])
        for case, row in zip(self.validation, program["validation"]["rows"]):
            for rule, gains in zip(rules, row["gains"], strict=True):
                self.assertEqual(gains, [trial(case, rule, k)[1]["gain"] for k in CAPS])

    def test_validation_demands_improvement_without_regressing_interval_or_legality(self):
        self.assertTrue(gate_passes(0.1, 0, [2, 1, 1]))
        self.assertFalse(gate_passes(0, 0.1, [0, 0, 0]))
        self.assertFalse(gate_passes(0.1, -0.01, [0, 0, 0]))
        self.assertFalse(gate_passes(0.1, 0.1, [2, 0, 1]))
        no_signal = [dict(c, nets=[]) for c in self.training[:2]]
        program = calibrate(no_signal[:1], no_signal[1:], self.previous)
        self.assertEqual(program["proposed"], dict(two_pin=0, multi_pin=0))
        self.assertFalse(program["validation"]["accepted"])
        self.assertEqual(selected_rule(freeze(program)), self.previous)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            calibrate(no_signal, [dict(no_signal[0], case_id="renamed")], self.previous)

    def test_version_boundaries_and_integer_weights(self):
        frozen = read_json(SHARED)
        for v in (-1, 5, True, 1.25, "0", None):
            with self.assertRaises(ValueError):
                validate_scoring(dict(self.rule, two_pin=v))
        for bad in (dict(two_pin=3), dict(self.rule, source="pass")):
            with self.assertRaises(ValueError):
                validate_scoring(bad)
        with self.assertRaises(ValueError):
            validate_rule(self.rule)
        for path in (FROZEN, LOCAL):
            with self.assertRaises(ValueError):
                selected_rule(dict(read_json(path), proposed=self.rule, selected=self.rule,
                                   selected_hash=digest(self.rule)))
        for data in (dict(frozen, version="0.2"), dict(frozen, cross_design_certified=True),
                     dict(frozen, validation=dict(frozen["validation"], interval_delta=-1))):
            with self.assertRaises(ValueError):
                selected_rule(data)
        self.assertEqual(compile_operator(dict(reversed(list(self.rule.items()))))[1], frozen["source_hash"])

    def test_probes_and_validation_replay_reject_tampering(self):
        def build():
            return self.program, self.control

        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            generate(out, build, methods)
            for name, data in (("program.json", self.program), ("control.json", self.control)):
                broken = deepcopy(data)
                broken["training"][0]["records"][0]["features"]["two_pin"] += 1
                write_json(out / name, broken)
                with self.assertRaisesRegex(ValueError, "incorrect trials"):
                    verify_development(out, build, methods)
                write_json(out / name, data)

    def test_zero_budget_and_scoped_targets(self):
        case = two_blocks()
        with patch("macro_agent.rule_evolution.evaluate") as host:
            best, report = trial(case, self.rule, 0)
        host.assert_not_called()
        self.assertEqual(best, case)
        self.assertEqual(report["generated"], 0)
        rows, generated = ranked(case, ["b"], self.rule, 7, 8)
        self.assertEqual((len(rows), generated), (6, 6))
        self.assertTrue(all(not r["swap"] and b["moves"][0]["macro_id"] == "b" for r, b in rows))
        case["macros"][0]["fixed"] = True
        with self.assertRaises(ValueError):
            ranked(case, ["a"], self.rule, 7, 8)
