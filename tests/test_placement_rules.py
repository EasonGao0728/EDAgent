from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from macro_agent import algorithm_agent as agent
from macro_agent.adapters.toy import load_case
from macro_agent.common import digest, read_json, write_json
from macro_agent.dsh_host import initialize
from macro_agent.evaluator import evaluate
from macro_agent.placement_rules import compile_operator, constant, ranked, validate_rule
from macro_agent.rule_agent import ModelProposer, stage_rule
from macro_agent.rule_evolution import compare_on_validation, evolve, synthesize, trial
from research.algorithm_combiner.def_candidate import SAMPLE, preview
from research.placement_rules.experiment import replay
from research.placement_rules.layouts import development, holdout
from research.placement_rules.run_rule import FROZEN, load_rule

CASE = agent.ROOT / "cases/toy/blocked_channel.json"


class RuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fit, cls.validation = development()
        cls.program = evolve(cls.fit, cls.validation)

    def setUp(self):
        self.case = load_case(CASE)
        self.rule = self.program["selected"]

    def test_data_only_language(self):
        invalid = (None, [], {"source": "print(1)"}, {**self.rule, "unknown": "pair"},
                   dict(when="always", use="mean", otherwise="pair"),
                   dict(when="swap", use="defer", otherwise="defer"),
                   dict(when="tight", use="pair", otherwise="pair"), {**self.rule, "use": "exec()"})
        for obj in invalid:
            with self.assertRaises(ValueError):
                validate_rule(obj)
        self.assertEqual(compile_operator(self.rule), compile_operator(dict(reversed(list(self.rule.items())))))

    def test_frozen_operator_reproduces_rule_and_rejects_changed_source(self):
        self.assertEqual(load_rule(FROZEN), self.rule)
        self.assertEqual(read_json(FROZEN)["search"], self.program["search"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tampered.json"
            write_json(path, dict(read_json(FROZEN), source_hash="changed"))
            with self.assertRaisesRegex(ValueError, "incompatible"):
                load_rule(path)

    def test_synthesis_ignores_holdout_and_reports_counterexample(self):
        r = self.program
        self.assertEqual(r["search"]["searched"], 175)
        self.assertEqual(r["search"]["remaining"], 46)
        self.assertEqual(r["search"]["feedback"]["inversions"], 166)
        train = {report["parent"] for report in r["training"] + r["controls"]}
        validation = {row["parent"] for row in r["validation"]["rows"]}
        final = {digest(c) for c in holdout()}
        self.assertEqual((len(train), len(validation), len(final)), (21, 18, 24))
        self.assertFalse(final & (train | validation))
        self.assertTrue(any("spacing" in a.get("error", "") for p in r["controls"] for a in p["records"]))

    def test_each_paid_batch_on_frozen_parent_and_budget(self):
        original = deepcopy(self.case)
        for budget in (0, 1, 4, 8):
            with patch("macro_agent.rule_evolution.evaluate", wraps=evaluate) as host:
                best, r = trial(self.case, self.rule, budget)
            self.assertEqual(host.call_count, budget)
            if not budget:
                self.assertEqual(best, original)
            self.assertEqual(r["state_id"], digest(best))
            self.assertTrue(all(digest(c.args[0]) == r["parent"] for c in host.call_args_list))
            replay(self.case, self.rule, budget, 7, r)
        self.assertEqual(self.case, original)
        for bad in (True, 1.5, -1, 9):
            with self.assertRaises(ValueError):
                trial(self.case, self.rule, bad)

    def test_scope_never_exposes_fixed_or_non_targets(self):
        self.case["macros"][0]["fixed"] = True
        fixed = self.case["macros"][0]["id"]
        target = self.case["macros"][1]["id"]
        with self.assertRaises(ValueError):
            ranked(self.case, [fixed], self.rule, 7, 4)
        with self.assertRaises(ValueError):
            ranked(self.case, [target, target], self.rule, 7, 4)
        _, r = trial(self.case, self.rule, targets=[target])
        self.assertEqual(r["evaluated"], 6)
        self.assertEqual({m["macro_id"] for a in r["records"] for m in a["batch"]["moves"]}, {target})

    def test_reproducible_feedback_changes_the_program(self):
        r = self.program
        self.assertEqual(r["initial"], constant("mean"))
        self.assertEqual(r["proposed"], dict(when="fixed_risk", use="defer", otherwise="pair"))
        self.assertTrue(r["validation"]["accepted"])
        self.assertFalse(r["cross_design_certified"])
        self.assertGreater(r["search"]["feedback"]["inversions"], r["search"]["remaining"])
        self.assertEqual(r["search"]["feedback"]["unsafe"]["fixed_risk"], 1)
        for case, report in zip(self.fit, r["training"], strict=True):
            replay(case, r["initial"], 8, 7, report)
        for case, report in zip(self.fit, r["controls"][1::2], strict=True):
            replay(case, constant("pair"), 8, 7, report)
        without_controls, _ = synthesize(r["training"], r["initial"])
        self.assertNotEqual(without_controls, r["selected"])
        selected, validation = compare_on_validation(self.validation, r["initial"], without_controls)
        self.assertGreater(validation["delta"], 0)
        self.assertFalse(validation["accepted"])
        self.assertEqual(selected, r["initial"])

    def test_no_evidence_no_rewrite_or_promotion(self):
        initial = constant("mean")
        self.case["nets"] = []
        best, r = trial(self.case, initial)
        self.assertEqual(best, self.case)
        self.assertEqual(r["gain"], 0)
        selected, audit = synthesize([r], initial)
        self.assertEqual(audit["searched"], 0)
        self.assertEqual(selected, initial)
        _, check = compare_on_validation([self.case], initial, self.rule)
        self.assertFalse(check["accepted"])

    def test_holdout_cannot_enter_development(self):
        copy = dict(self.fit[0], case_id="other_name")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            evolve(self.fit, [copy])
        foreign = trial(holdout()[0], constant("pair"))[1]
        with self.assertRaisesRegex(ValueError, "outside"):
            synthesize(self.program["training"], self.program["initial"], [foreign])

    def test_replay_rejects_tampering(self):
        _, r = trial(self.case, self.rule)
        for key in ("budget", "parent", "rule_hash", "generated", "after", "state_id", "features", "moves"):
            broken = deepcopy(r)
            if key == "features":
                broken["records"][0]["features"]["pair"] += 10
            elif key == "moves":
                broken["records"][0]["batch"]["moves"][0]["x"] += 1
            else:
                broken[key] = None
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay(self.case, self.rule, 8, 7, broken)

    def test_model_receives_aggregate_feedback_only_and_has_two_calls(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(agent, "quota_guard") as guard:
            provider = Mock()
            provider.generate.side_effect = [(constant("mean"), {"total_tokens": 38}), (self.rule, {"total_tokens": 53})]
            propose = ModelProposer(tmp, "test-model", provider=provider)
            r = evolve(self.fit, self.validation, initial=propose(), generate=propose)
            self.assertEqual(r["proposed"], self.rule)
            with self.assertRaisesRegex(ValueError, "limit"):
                propose(self.rule, {"inversions": 1})
            self.assertEqual(guard.call_count, 2)
            calls = read_json(Path(tmp) / "generation.json")["calls"]
            self.assertEqual(calls[1]["context"]["feedback"], r["search"]["feedback"])
            self.assertNotIn("macros", str(calls))
            self.assertNotIn(self.fit[0]["case_id"], str(calls))
            self.assertEqual(provider.generate.call_count, 2)

    def test_quota_and_provider_failures_are_not_silent_fallbacks(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(agent, "quota_guard") as guard:
            provider = Mock()
            request = ModelProposer(tmp, "test-model", provider=provider)
            guard.side_effect = ValueError("QUOTA_ACCOUNT_MISMATCH")
            with self.assertRaisesRegex(ValueError, "QUOTA"):
                request()
            provider.generate.assert_not_called()
            guard.side_effect = None
            provider.generate.side_effect = TimeoutError()
            with self.assertRaises(TimeoutError):
                request()
            self.assertEqual(request.calls[0]["status"], "failed")
            self.assertEqual(len(request.calls), 1)

    def test_def_ordering_keeps_independent_pin_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            old = preview(SAMPLE, out / "old", budget=1)
            result = preview(SAMPLE, out / "rule", budget=1, rule=self.rule)
            self.assertEqual(result["ranking_proxy"], "component_centers")
            self.assertEqual(result["acceptance_metric"], "rectangular_pin_hpwl_dbu")
            self.assertEqual(result["after_dbu"], 76000)
            self.assertLess(result["after_dbu"], old["after_dbu"])
            self.assertTrue(result["readback"])
            self.assertFalse(result["native_execution"])
            with self.assertRaises(ValueError):
                preview(SAMPLE, out / "bad", budget=9, rule=self.rule)

    def new_request(self):
        root = agent.ROOT / "runs"
        root.mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(temporary.cleanup)
        run = Path(temporary.name) / "job"
        state = initialize(run, CASE)
        targets = [m["id"] for m in state["case"]["macros"] if not m["fixed"]]
        request = agent.create_request(run, state, dict(target_ids=targets, metric="weighted_macro_center_hpwl",
                                                       reason="check placement scoring"), "test")
        return run, request["request_id"], state

    def test_staging_verifies_hash_and_prevents_duplicate_jobs(self):
        run, rid, state = self.new_request()
        with self.assertRaisesRegex(ValueError, "selection"):
            stage_rule(run, rid, {**self.program, "selected_hash": "wrong"})
        sha = stage_rule(run, rid, self.program)
        directory = agent.job_path(run, rid)
        self.assertEqual(read_json(directory / "rule.json")["source_hash"], sha)
        with self.assertRaisesRegex(ValueError, "fresh"):
            stage_rule(run, rid, self.program)
        path = directory / "code.json"
        write_json(path, dict(read_json(path), source="tampered"))
        with self.assertRaisesRegex(ValueError, "source hash"):
            agent.advance(run, rid, "step", sandbox=Mock())
        self.assertEqual(state["case"], self.case)

    def test_sandbox_timeout_keeps_design_and_delivers_nothing(self):
        run, rid, state = self.new_request()
        stage_rule(run, rid, self.program)
        worker = Mock()
        worker.run.side_effect = TimeoutError("expired")
        report = agent.advance(run, rid, "check", sandbox=worker)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(agent.packages(run), [])
        self.assertEqual(state["case"], self.case)
        self.assertEqual(agent.advance(run, rid, "check", sandbox=worker), report)
        worker.run.assert_called_once()
