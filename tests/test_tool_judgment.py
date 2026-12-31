import tempfile
import unittest
from pathlib import Path

from macro_agent import tool_evaluation as te
from macro_agent import tool_judgment as tj
from macro_agent.common import read_json, write_json

RID = "req_" + "b" * 24


def make_job(run, status="delivered", improved=True):
    directory = run / "algorithm" / RID
    directory.mkdir(parents=True)
    job = {"request": {"request_id": RID, "capability_gap": "need ranked local search"},
           "status": status, "model_calls": 2, "code_attempts": 1,
           "tool_package": {"tool_id": "generated_x", "source_hash": "abc"}
           if status == "delivered" else None}
    write_json(directory / "job.json", job)
    write_json(directory / "response-1.json",
               {"result": {}, "usage": {"model": "fixture", "total_tokens": 1200}})
    if status != "failed":
        write_json(directory / "validation-1.json",
                   {"execution_ok": True, "legal": True, "improved": improved,
                    "elapsed_seconds": 0.5, "generalization_tested": False,
                    "records": [{"legal": True, "improved": improved,
                                 "before": {"weighted_hpwl": 100.0},
                                 "after": {"weighted_hpwl": 90.0 if improved else 100.0}}]})
    return directory


class JudgeFixture:
    def __init__(self, verdicts=None, summary="Cheap and improving; reuse after retest."):
        self.verdicts = verdicts
        self.summary = summary
        self.contexts = []
        self.calls = 0

    def generate(self, system, context, schema, seed, reasoning_effort=None):
        self.calls += 1
        self.contexts.append(context)
        report = context["evaluation_report"]
        verdicts = self.verdicts
        if verdicts is None:
            verdicts = [{"request_id": r["request_id"], "recommendation": "accept",
                         "reason": "improved at low token cost"} for r in report["requests"]]
        return {"verdicts": verdicts, "summary": self.summary}, {
            "provider": "offline_fixture", "total_tokens": 900}


class JudgmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.run = Path(self.temp.name) / "run"
        self.run.mkdir()
        self.guard_calls = []

    def tearDown(self):
        self.temp.cleanup()

    def judge(self, provider):
        return tj.judge_run(self.run, provider=provider,
                            guard=lambda: self.guard_calls.append(1))

    def test_accept_allowed_for_delivered_improved_tool(self):
        make_job(self.run)
        provider = JudgeFixture()
        judgment = self.judge(provider)
        self.assertEqual(judgment["status"], "completed")
        self.assertTrue(judgment["advisory"])
        self.assertEqual(judgment["verdicts"][0]["recommendation"], "accept")
        self.assertFalse(judgment["verdicts"][0]["host_clamped"])
        self.assertEqual(judgment["usage"]["total_tokens"], 900)
        self.assertEqual(self.guard_calls, [1])
        self.assertEqual(set(provider.contexts[0]), {"evaluation_report"})
        markdown = (self.run / "tool-evaluation.md").read_text(encoding="utf-8")
        self.assertIn("Advisory LLM judgment", markdown)
        self.assertIn("accept", markdown)

    def test_accept_clamped_for_failed_job(self):
        make_job(self.run, status="failed")
        judgment = self.judge(JudgeFixture())
        verdict = judgment["verdicts"][0]
        self.assertEqual(verdict["recommendation"], "reject")
        self.assertTrue(verdict["host_clamped"])
        self.assertEqual(judgment["host_clamps"][0]["from"], "accept")
        self.assertEqual(judgment["host_clamps"][0]["to"], "reject")

    def test_accept_clamped_without_improvement(self):
        make_job(self.run, improved=False)
        judgment = self.judge(JudgeFixture())
        self.assertEqual(judgment["verdicts"][0]["recommendation"], "retest")
        self.assertTrue(judgment["verdicts"][0]["host_clamped"])

    def test_unknown_request_id_fails_without_touching_report(self):
        make_job(self.run)
        te.evaluate_run(self.run)
        before = (self.run / "tool-evaluation.json").read_bytes()
        provider = JudgeFixture(verdicts=[{"request_id": "req_unknown",
                                           "recommendation": "accept", "reason": "x"}])
        judgment = self.judge(provider)
        self.assertEqual(judgment["status"], "failed")
        self.assertIn("unknown request_id", judgment["error"])
        self.assertEqual((self.run / "tool-evaluation.json").read_bytes(), before)

    def test_missing_verdict_filled_by_host(self):
        make_job(self.run)
        judgment = self.judge(JudgeFixture(verdicts=[]))
        verdict = judgment["verdicts"][0]
        self.assertEqual(verdict["recommendation"], "retest")
        self.assertTrue(verdict["host_clamped"])
        self.assertEqual(judgment["host_clamps"][0]["rule"], "missing verdict filled by host")

    def test_same_report_reuses_judgment_without_second_call(self):
        make_job(self.run)
        provider = JudgeFixture()
        first = self.judge(provider)
        te.evaluate_run(self.run)
        second = self.judge(provider)
        self.assertEqual(first, second)
        self.assertEqual(provider.calls, 1)

    def test_failed_calls_consume_budget_then_stop(self):
        make_job(self.run)

        class Broken:
            def generate(self, *args, **kwargs):
                raise RuntimeError("offline simulated failure")

        for _ in range(tj.CALL_LIMIT):
            judgment = self.judge(Broken())
            self.assertEqual(judgment["status"], "failed")
        with self.assertRaisesRegex(ValueError, "budget exhausted"):
            self.judge(Broken())

    def test_host_recommendation_defaults(self):
        delivered = {"status": "delivered",
                     "latest_attempt": {"legal": True, "improved": True}}
        self.assertEqual(tj.host_recommendation(delivered), "retest")
        self.assertEqual(tj.host_recommendation({"status": "failed", "latest_attempt": None}), "reject")
        self.assertEqual(tj.host_recommendation({"status": "repair", "latest_attempt": None}), "retest")
        flat = {"status": "delivered", "latest_attempt": {"legal": True, "improved": False}}
        self.assertEqual(tj.host_recommendation(flat), "reject")

    def test_accept_clamped_when_generalization_failed_or_strict_required(self):
        directory = make_job(self.run)
        # Strict mode requires certified cross-design reuse
        strict = tj.judge_run(self.run, provider=JudgeFixture(), guard=lambda: None,
                              require_generalization=True)
        self.assertEqual(strict["verdicts"][0]["recommendation"], "retest")
        self.assertTrue(strict["verdicts"][0]["host_clamped"])
        self.assertEqual(strict["verdicts"][0]["scope_note"], "request_snapshot_only")
        # Attempted generalization that failed/incompatible clamps even without strict flag
        write_json(directory / "generalization-1.json", {
            "case_id": "blocked_channel", "test_state_id": "1" * 64,
            "status": "incompatible_scope", "legal": False, "improved": False,
            "cross_design_reuse_certified": False, "missing_target_ids": ["a", "b"],
        })
        te.evaluate_run(self.run)
        after = self.judge(JudgeFixture())
        self.assertEqual(after["verdicts"][0]["recommendation"], "retest")
        self.assertTrue(after["verdicts"][0]["host_clamped"])
        self.assertIn("generalization retest", after["host_clamps"][0]["rule"])

    def test_accept_clamped_when_native_regression_or_baseline_underperforms(self):
        make_job(self.run)
        # Add a native regression receipt in the same run
        nat = self.run / "decision-experiments" / "plan-reg"
        (nat / "result").mkdir(parents=True)
        (nat / "result" / "routed.def").write_bytes(b"DEF")
        import hashlib
        write_json(nat / "receipt.json", {
            "status": "completed", "plan_id": "plan-reg", "baseline_reused": True,
            "production_modified": False, "sources_unchanged": True,
            "stages": [{"stage": "route", "returncode": 0, "seconds": 10.0}],
            "baseline": {"drc": {"total": 100, "by_type": {"Short": 100}}},
            "candidate": {"drc": {"total": 150, "by_type": {"Short": 150}},
                          "artifact_sha256": hashlib.sha256(b"DEF").hexdigest()},
            "comparison": {"comparable": True, "experimental_improvement": False,
                           "regressed_rule_types": ["Short"]},
        })
        te.evaluate_run(self.run)
        judgment = self.judge(JudgeFixture())
        self.assertEqual(judgment["verdicts"][0]["recommendation"], "retest")
        self.assertTrue(judgment["verdicts"][0]["host_clamped"])
        self.assertIn("native_drc_regression", judgment["host_clamps"][0]["rule"])

    def test_default_model_aligned_with_workbench(self):
        self.assertEqual(tj.default_model(), "gpt-6-astra")


if __name__ == "__main__":
    unittest.main()