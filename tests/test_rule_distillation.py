from copy import deepcopy
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from macro_agent.common import digest, read_json, write_json
from macro_agent.evaluator import evaluate
from macro_agent.placement_rules import (compile_operator, local_features, local_rank, ranked,
                                         validate_rule, validate_scoring)
from macro_agent.rule_agent import selected_rule
from macro_agent.rule_distillation import GUARDED, _errors, _pool, check_splits, distill
from macro_agent.rule_evolution import trial
from research.algorithm_combiner.def_candidate import SAMPLE, preview
from research.placement_rules.experiment import replay, run_matrix, verify_matrix
from research.placement_rules.layouts import holdout, local_development, local_holdout
from research.placement_rules.local_experiment import develop, freeze, generate, verify_development
from research.placement_rules.run_rule import FROZEN, LOCAL, load_rule


class DistillationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.training, cls.validation = local_development()
        cls.feedback, cls.control = develop()
        cls.rule = load_rule(LOCAL)
        cls.old = load_rule(FROZEN)

    def test_local_data_language_does_not_expand_model_protocol(self):
        with self.assertRaises(ValueError):
            validate_rule(self.rule)
        for bad in (dict(move=0, swap=2), dict(self.rule, source="pass"),
                    *(dict(self.rule, shared=x) for x in (-1, 5, True, 2.5, "0", None))):
            with self.subTest(rule=bad), self.assertRaises(ValueError):
                validate_scoring(bad)
        changed_order = dict(reversed(list(self.rule.items())))
        self.assertEqual(compile_operator(self.rule), compile_operator(changed_order))
        self.assertNotEqual(compile_operator(self.rule)[1], compile_operator(GUARDED)[1])

    def test_frozen_search_reproduces_and_never_uses_holdout(self):
        self.assertEqual(freeze(self.feedback), read_json(LOCAL))
        self.assertEqual(self.rule, dict(move=4, swap=4, shared=3))
        self.assertEqual(self.feedback["initial"], self.old)
        self.assertFalse(self.feedback["cross_design_certified"])
        check_splits(self.training, self.validation, holdout(), local_holdout())
        renamed = dict(self.training[0], case_id="other", description="test")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            distill(self.training, [renamed], self.old)
        train_ids = {digest(c) for c in self.training}
        for program in (self.feedback, self.control):
            self.assertEqual({r["parent"] for r in program["training"]}, train_ids)
            self.assertEqual({r["parent"] for r in program["validation"]["rows"]},
                             {digest(c) for c in self.validation})

    def test_one_class_per_round_and_equal_random_budget(self):
        steps = self.feedback["rounds"]
        self.assertEqual([r["axis"] for r in steps], ["shared", "swap", "move"])
        for step in steps:
            rules = [s["rule"] for s in step["scores"]]
            self.assertEqual({r[step["axis"]] for r in rules}, set(range(5)))
            for key in set(GUARDED) - {step["axis"]}:
                self.assertEqual(len({r[key] for r in rules}), 1)
            self.assertEqual(step["selected"], min(step["scores"], key=lambda s: s["mistakes"])["rule"])
        for arm in (self.feedback, self.control):
            self.assertEqual(arm["model_calls"], 0)
            self.assertEqual(arm["generation_evaluations"], 21 * 13 * 8 + 18 * 2 * 13)
            self.assertTrue(all(r["evaluated"] == 21 * 4 * 8 for r in arm["rounds"]))
            self.assertEqual(len({r["rule_hash"] for r in arm["training"]}), 13)
        self.assertTrue(all(s["axis"] is None for s in self.control["rounds"]))
        for bad in (-1, 4, True, 1.0):
            with self.assertRaisesRegex(ValueError, "round limit"):
                distill(self.training[:1], self.validation[:1], self.old, random_rounds=bad)

    def test_repeated_paid_actions_only_vote_once(self):
        reports = self.feedback["training"]
        pairs, count = _pool(reports)
        self.assertEqual((count, len(pairs)), (187, 742))
        self.assertEqual(len(_errors(GUARDED, pairs)), 98)
        self.assertEqual(len(_errors(self.rule, pairs)), 25)
        self.assertEqual(_pool([reports[0]] * 3), _pool([reports[0]]))
        corrupt = deepcopy(reports[0])
        corrupt["records"][0]["after"] += 1
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            _pool([reports[0], corrupt])

    def test_no_feedback_stops_and_validation_ties_keep_v01(self):
        fit, validation = [dict(c, nets=[]) for c in self.training[:2]]
        p = distill([fit], [validation], self.old)
        self.assertEqual(p["rounds"], [])
        self.assertEqual(p["generation_evaluations"], 8 + 2 * 13)
        self.assertFalse(p["validation"]["accepted"])
        self.assertEqual(selected_rule(p), self.old)
        self.assertEqual(selected_rule(freeze(p)), self.old)

    def test_recompute_preference_on_fanout(self):
        case = next(c for c in self.training if c["case_id"] == "fanout")
        _, report = trial(case, GUARDED)
        records = {tuple(m["macro_id"] for m in r["batch"]["moves"]): r for r in report["records"]}
        better = records[("a", "f")]
        worse = next(r for r in report["records"] if r.get("after") == 2788 and r["features"]["pair"] == 85)
        a, b = better["features"], worse["features"]
        self.assertEqual((report["before"], better["after"], worse["after"]), (2848, 2774, 2788))
        self.assertGreater(local_rank(GUARDED, a), local_rank(GUARDED, b))
        self.assertLess(local_rank(self.rule, a), local_rank(self.rule, b))
        replay(case, GUARDED, 8, 7, report)

    def test_conflicts_are_deferred_and_charged_not_pruned(self):
        case = deepcopy(self.training[0])
        case.update(nets=[], ports=[], blockages=[], min_spacing=1, grid=1,
                    core=dict(x=0, y=0, width=12, height=8))
        case["macros"] = [dict(id="x", x=0, y=0, width=4, height=8, fixed=False),
                          dict(id="y", x=5, y=0, width=7, height=8, fixed=False)]
        # The unequal-size swap overlaps only after the two destinations are combined.
        rows = list(local_features(case, ["x", "y"], Random(7)))
        self.assertTrue(rows[-1][0]["swap"] and rows[-1][0]["conflict"])
        with patch("macro_agent.rule_evolution.evaluate", wraps=evaluate) as host:
            best, r = trial(case, self.rule, 8)
        self.assertEqual((r["evaluated"], host.call_count, r["generated"]), (8, 8, 13))
        self.assertTrue(all(not a["legal"] for a in r["records"]))
        self.assertEqual(digest(best), r["parent"])
        self.assertTrue(all(digest(c.args[0]) == r["parent"] for c in host.call_args_list))

    def test_joint_vacated_locations_zero_budget_and_scope(self):
        case = self.training[0]
        movable = [m["id"] for m in case["macros"] if not m["fixed"]]
        rows = list(local_features(case, movable, Random(7)))
        self.assertTrue(any(row["swap"] and not row["conflict"] for row, batch in rows))
        with patch("macro_agent.rule_evolution.evaluate") as host:
            _, report = trial(case, self.rule, 0)
            host.assert_not_called()
        self.assertEqual(report["generated"], 0)
        self.assertEqual(report["state_id"], report["parent"])
        self.assertEqual(ranked(case, movable[:1], self.rule, 7, 8)[1], 6)
        for scope in (["unknown"], movable[:1] * 2):
            with self.assertRaises(ValueError):
                ranked(case, scope, self.rule, 7, 8)

    def test_reject_tampered_selection_and_gate(self):
        frozen = read_json(LOCAL)
        for fields in (dict(version="0.1"), dict(schema="placement_rule_v1"), dict(selected_hash="broken"),
                       dict(cross_design_certified=True), dict(validation=dict(frozen["validation"], delta=0)),
                       dict(validation=dict(frozen["validation"], illegal=[0, 1]))):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                selected_rule(dict(frozen, **fields))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "rule.json"
            write_json(path, dict(frozen, source_hash="broken"))
            with self.assertRaisesRegex(ValueError, "incompatible"):
                load_rule(path)

    def test_verifier_rejects_rewritten_training_or_control_cost(self):
        arms = self.feedback, self.control
        with TemporaryDirectory() as tmp, patch("research.placement_rules.local_experiment.develop",
                                                return_value=arms):
            out = Path(tmp)
            generate(out)
            for name in ("program.json", "control.json"):
                path = out / name
                original = read_json(path)
                write_json(path, dict(original, generation_evaluations=0))
                with self.assertRaisesRegex(ValueError, "development cost"):
                    verify_development(out)
                write_json(path, original)

    def test_summary_and_def_readback(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            groups = [(self.training[0], 1, 7)]
            methods = {"selected": self.rule}
            run_matrix(out, methods, groups)
            verify_matrix(out, methods, groups, self.feedback)
            result = preview(SAMPLE, out / "cli", budget=1, rule=self.rule)
            self.assertEqual(result["after_dbu"], 76000)
            self.assertTrue(result["readback"])
            self.assertFalse(result["native_execution"])
            (out / "summary.csv").write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "summary mismatch"):
                verify_matrix(out, methods, groups, self.feedback, check_summary=True)
