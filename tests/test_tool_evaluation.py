import hashlib
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from macro_agent import algorithm_agent as aa
from macro_agent import tool_evaluation as te
from macro_agent.common import digest, read_json, write_json

RID = "req_" + "a" * 24


def make_job(run, rid=RID, status="delivered", improved=True, elapsed=0.5,
             tokens=1200, records=None):
    directory = run / "algorithm" / rid
    directory.mkdir(parents=True)
    request = {"request_id": rid, "capability_gap": "need ranked local search",
               "budget": {"model_calls": 3, "code_attempts": 2,
                          "max_candidates": 8, "sandbox_seconds": 10}}
    job = {"request": request, "status": status, "model_calls": 2, "code_attempts": 1,
           "tool_package": {"tool_id": "generated_x", "source_hash": "abc"}
           if status == "delivered" else None}
    write_json(directory / "job.json", job)
    write_json(directory / "response-1.json",
               {"result": {}, "usage": {"provider": "offline_fixture"}})
    usage = {"model": "fixture-model", "wall_seconds": 3.5}
    if tokens is not None:
        usage.update(prompt_tokens=tokens - 200, output_tokens=200, total_tokens=tokens)
    write_json(directory / "response-2.json", {"result": {}, "usage": usage})
    if records is None:
        records = [{"legal": True, "improved": improved,
                    "before": {"weighted_hpwl": 100.0},
                    "after": {"weighted_hpwl": 90.0 if improved else 100.0}},
                   {"legal": False, "improved": False}]
    write_json(directory / "validation-1.json",
               {"execution_ok": True, "legal": True, "improved": improved,
                "elapsed_seconds": elapsed, "generalization_tested": False,
                "records": records})
    return directory


class SyntheticArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.run = Path(self.temp.name) / "run"
        self.run.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_simultaneous_report_refreshes_keep_complete_files(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            reports = list(pool.map(te.evaluate_run, [self.run] * 12))
        expected = te.report_hash(reports[0])
        self.assertTrue(all(te.report_hash(report) == expected for report in reports))
        self.assertEqual(te.report_hash(read_json(self.run / "tool-evaluation.json")), expected)
        self.assertEqual((self.run / "tool-evaluation.md").read_text(encoding="utf-8"),
                         te.render_markdown(reports[0]))

    def test_delivered_job_aggregates_quality_efficiency_cost(self):
        make_job(self.run)
        report = te.evaluate_run(self.run)
        self.assertEqual(report["schema_version"], "tool-evaluation-v2")
        self.assertTrue(report["advisory"])
        self.assertEqual(report["totals"], {"requests": 1, "delivered": 1, "failed": 0,
                                            "model_calls": 2, "code_attempts": 1,
                                            "total_tokens": 1200, "native_experiments": 0,
                                            "l1_audits": 0, "l2_reviews": 0,
                                            "l3_qualifications": 0,
                                            "dispatch_runs": 0, "evolution_runs": 0})
        r = report["requests"][0]
        self.assertEqual(r["status"], "delivered")
        self.assertEqual(r["tool_id"], "generated_x")
        self.assertEqual(r["cost"]["total_tokens"], 1200)
        self.assertEqual(r["cost"]["prompt_tokens"], 1000)
        self.assertEqual(r["cost"]["model_wall_seconds"], 3.5)
        self.assertEqual(r["efficiency"]["sandbox_seconds"], 0.5)
        self.assertEqual(r["efficiency"]["overall_legality_rate"], 0.5)
        self.assertEqual(r["latest_attempt"]["candidates"], 2)
        self.assertEqual(r["latest_attempt"]["legal_candidates"], 1)
        self.assertEqual(r["cost_effectiveness"]["best_improvement_ratio"], 0.1)
        self.assertEqual(r["cost_effectiveness"]["tokens_per_improvement_percent"], 120.0)
        self.assertFalse(r["generalization_tested"])
        self.assertEqual(r["validation_level"], "toy_geometry_and_macro_center_proxy")
        self.assertEqual(report["validation_levels"], ["L0_toy_macro_center_proxy"])

    def test_report_is_read_only_towards_job_artifacts(self):
        directory = make_job(self.run)
        before = {p.name: digest(read_json(p)) for p in directory.glob("*.json")}
        te.evaluate_run(self.run)
        after = {p.name: digest(read_json(p)) for p in directory.glob("*.json")}
        self.assertEqual(before, after)

    def test_failed_job_without_validation_is_reported_not_crashed(self):
        directory = self.run / "algorithm" / RID
        directory.mkdir(parents=True)
        write_json(directory / "job.json",
                   {"request": {"request_id": RID}, "status": "failed",
                    "model_calls": 3, "code_attempts": 0, "tool_package": None})
        report = te.evaluate_run(self.run)
        r = report["requests"][0]
        self.assertEqual(r["status"], "failed")
        self.assertIsNone(r["latest_attempt"])
        self.assertIsNone(r["cost"]["total_tokens"])
        self.assertIsNone(r["cost_effectiveness"]["best_improvement_ratio"])
        self.assertEqual(report["totals"]["failed"], 1)

    def test_no_improvement_has_no_cost_effectiveness(self):
        make_job(self.run, improved=False)
        r = te.evaluate_run(self.run)["requests"][0]
        self.assertIsNone(r["cost_effectiveness"]["best_improvement_ratio"])
        self.assertIsNone(r["cost_effectiveness"]["tokens_per_improvement_percent"])

    def test_zero_before_hpwl_does_not_divide_by_zero(self):
        make_job(self.run, records=[{"legal": True, "improved": True,
                                     "before": {"weighted_hpwl": 0.0},
                                     "after": {"weighted_hpwl": -1.0}}])
        r = te.evaluate_run(self.run)["requests"][0]
        self.assertIsNone(r["cost_effectiveness"]["best_improvement_ratio"])

    def test_numbered_artifacts_sort_numerically(self):
        directory = make_job(self.run)
        write_json(directory / "response-10.json",
                   {"result": {}, "usage": {"model": "tenth", "total_tokens": 50}})
        r = te.evaluate_run(self.run)["requests"][0]
        self.assertEqual([c["model"] for c in r["cost"]["calls"]],
                         [None, "fixture-model", "tenth"])
        self.assertEqual(r["cost"]["total_tokens"], 1250)

    def test_empty_run_and_missing_directory(self):
        report = te.evaluate_run(self.run)
        self.assertEqual(report["totals"]["requests"], 0)
        self.assertTrue((self.run / "tool-evaluation.json").is_file())
        self.assertTrue((self.run / "tool-evaluation.md").is_file())
        with self.assertRaises(ValueError):
            te.evaluate_run(self.run / "absent")

    def test_markdown_lists_requests_and_unknown_tokens(self):
        make_job(self.run, tokens=None)
        report = te.evaluate_run(self.run)
        markdown = (self.run / "tool-evaluation.md").read_text(encoding="utf-8")
        self.assertIn(RID, markdown)
        self.assertIn("n/a", markdown)
        self.assertIn("Advisory", markdown)
        self.assertEqual(report["totals"]["total_tokens"], None)


def make_receipt(run, plan_id="plan-test", status="completed", def_bytes=b"DEF CONTENT"):
    directory = run / "decision-experiments" / plan_id
    (directory / "result").mkdir(parents=True)
    (directory / "result" / "routed.def").write_bytes(def_bytes)
    receipt = {"schema_version": "main-experiment-v1", "status": status, "plan_id": plan_id,
               "baseline_reused": True, "production_modified": False, "sources_unchanged": True,
               "scope": "frozen 308-net local neighborhood",
               "factor": {"name": "top_routing_layer", "baseline": "met5", "candidate": "met3"},
               "stages": [{"stage": "route", "returncode": 0, "seconds": 120.5},
                          {"stage": "check", "returncode": 0, "seconds": 8.0}],
               "baseline": {"drc": {"total": 60, "by_type": {"Short": 60}}},
               "candidate": {"drc": {"total": 48, "by_type": {"Short": 48}},
                             "artifact_sha256": hashlib.sha256(def_bytes).hexdigest()},
               "comparison": {"comparable": True, "experimental_improvement": True}}
    if status == "failed":
        receipt["error"] = "Native route failed: 1"
        for key in ("baseline", "candidate", "comparison"):
            receipt.pop(key)
    write_json(directory / "receipt.json", receipt)
    return directory


class NativeReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.run = Path(self.temp.name) / "run"
        self.run.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_completed_receipt_ingested_with_real_metrics(self):
        make_receipt(self.run)
        report = te.evaluate_run(self.run)
        self.assertEqual(report["validation_level"], "native_single_stage_replay")
        self.assertEqual(report["validation_levels"], ["L3_native_single_stage_replay"])
        self.assertEqual(report["totals"]["native_experiments"], 1)
        n = report["native_experiments"][0]
        self.assertEqual(n["status"], "completed")
        self.assertEqual(n["baseline_drc_total"], 60)
        self.assertEqual(n["candidate_drc_total"], 48)
        self.assertEqual(n["drc_delta_total"], -12)
        self.assertEqual(n["drc_delta_by_type"], {"Short": -12})
        self.assertEqual(n["native_seconds"], 128.5)
        self.assertTrue(n["artifact_verified"])
        self.assertTrue(n["comparison"]["experimental_improvement"])
        self.assertEqual(n["validation_level"], "native_single_stage_replay")
        self.assertFalse(n["production_modified"])
        markdown = (self.run / "tool-evaluation.md").read_text(encoding="utf-8")
        self.assertIn("Native single-stage replay evidence", markdown)
        self.assertIn("verified", markdown)
        self.assertIn("-12", markdown)

    def test_tiered_l1_l2_l3_evidence_ingested_including_both_pilots(self):
        root = Path(__file__).resolve().parents[1]
        l1 = {"case_id": "swerv_nangate45", "passed": True, "native_dbu": 272810809,
              "independent_dbu": 272810809, "difference_dbu": 0, "tolerance_dbu": 0,
              "measurement": {"hpwl_um": 136405.4045, "instances": 6777, "nets": 7200, "units": 2000}}
        l2 = {"schema_version": "hold-cost-review-v1", "case_id": "swerv_nangate45",
              "status": "accepted_for_pre_route", "passed": True, "selected": "cap05",
              "routing_allowed": True, "signoff_clean": False, "production_replaced": False,
              "policy": {"version": "hold-cost-review-v1"},
              "candidates": [
                  {"label": "skip", "added_buffers": 0, "area_growth": 0.0, "net_growth": 0.0,
                   "hpwl_change_um": 0.0, "timing": {"max_worst_slack_ns": 0.7, "min_worst_slack_ns": -0.2, "min_tns_ns": -10.0},
                   "measurement": {"standard_cell_area_um2": 100.0}, "eligible": False, "rejection_reasons": ["hold_not_clean"]},
                  {"label": "cap05", "added_buffers": 5, "area_growth": 0.05, "net_growth": 0.05,
                   "hpwl_change_um": 12.5, "timing": {"max_worst_slack_ns": 0.7, "min_worst_slack_ns": 0.0, "min_tns_ns": 0.0},
                   "measurement": {"standard_cell_area_um2": 105.0}, "eligible": True, "rejection_reasons": []}]}
        write_json(self.run / "hpwl-audit.json", l1)
        write_json(self.run / "quality-review.json", l2)
        (self.run / "qualification").mkdir()
        pilots = [root / "docs" / name for name in ("pilot-s35932_nangate45_t.json", "pilot-tinyram.json")
                  if (root / "docs" / name).is_file()]
        for p in pilots:
            (self.run / "qualification" / p.name).write_bytes(p.read_bytes())
        report = te.evaluate_run(self.run)
        self.assertEqual(report["validation_level"], "mixed_tiered_evidence")
        self.assertEqual(report["totals"]["l1_audits"], 1)
        self.assertEqual(report["totals"]["l2_reviews"], 1)
        self.assertEqual(report["totals"]["l3_qualifications"], len(pilots))
        by_case = {x["case_id"]: x for x in report["tiered_evidence"]["l3_full_backend"]}
        if "s35932_nangate45_t" in by_case:
            self.assertEqual(by_case["s35932_nangate45_t"]["drc_violations"], 48)
        if "tinyram" in by_case:
            self.assertEqual(by_case["tinyram"]["drc_violations"], 1041)
            self.assertEqual(by_case["tinyram"]["hard_macros"], 2)
        markdown = (self.run / "tool-evaluation.md").read_text(encoding="utf-8")
        self.assertIn("Tiered physical evidence (L1–L3)", markdown)
        self.assertIn("swerv_nangate45", markdown)

    def test_import_tiered_evidence_is_idempotent_and_validates(self):
        root = Path(__file__).resolve().parents[1]
        pilot = root / "docs" / "pilot-tinyram.json"
        if not pilot.is_file():
            self.skipTest("pilot receipt absent")
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            run_dir = fake_root / "runs" / "tier-run"
            run_dir.mkdir(parents=True)
            first = te.import_tiered_evidence(run_dir, "l3", pilot, root=fake_root)
            self.assertEqual(first["outcome"], "imported")
            self.assertEqual(first["totals"]["l3_qualifications"], 1)
            second = te.import_tiered_evidence(run_dir, "l3", pilot, root=fake_root)
            self.assertEqual(second["outcome"], "up_to_date")
            bad = fake_root / "bad.json"
            write_json(bad, {"hello": "world"})
            with self.assertRaisesRegex(ValueError, "does not satisfy L3"):
                te.import_tiered_evidence(run_dir, "l3", bad, root=fake_root)

    def test_fixed_baseline_comparison_on_request_snapshot(self):
        root = Path(__file__).resolve().parents[1]
        case = read_json(root / "cases/toy/connected_groups.json")
        comp = te.evaluate_fixed_baselines(case, ["a", "b"], max_candidates=8)
        self.assertIsNotNone(comp)
        ids = [b["tool_id"] for b in comp["baselines"]]
        self.assertEqual(ids, ["neighbor_v1", "swap_v1"])
        self.assertIsNotNone(comp["best_baseline"])
        self.assertGreater(comp["best_baseline"]["best_improvement_ratio"], 0)

    def test_dispatch_and_evolution_ingestion_with_cost_and_fidelity(self):
        write_json(self.run / "dispatch-report.json", {
            "id": "dispatch-" + "a" * 32,
            "plan": {"case": "swerv_nangate45", "family": "full_backend", "stages": [{"id": "placement"}, {"id": "routing"}]},
            "values": {"native_hpwl_um": 120000.0, "wire_um": 180000.0, "drc_count": 12, "flow_s": 420.5, "score": 0.94},
            "reference": {"native_hpwl_um": 125000.0, "wire_um": 190000.0, "drc_count": 20, "score": 1.0},
            "scope": "full backend test",
        })
        write_json(self.run / "evolution.json", {
            "id": "evolution-" + "b" * 32,
            "case": {"id": "sky130_sram_pair", "family": "sram"},
            "params": {"proposer": "qwen3.5:4b", "rounds": 2},
            "status": "completed",
            "elite": "r2-mut",
            "trials": [
                {"slot": "seed", "status": "completed", "score": 1.0,
                 "values": {"native_hpwl_um": 500.0, "wire_um": 1000.0, "flow_s": 30.0}},
                {"slot": "r1-cross", "status": "completed", "score": 0.96,
                 "values": {"native_hpwl_um": 480.0, "wire_um": 960.0, "flow_s": 32.0},
                 "usage": {"prompt_tokens": 500, "output_tokens": 100, "total_tokens": 600}},
                {"slot": "r2-mut", "status": "completed", "score": 0.92,
                 "values": {"native_hpwl_um": 450.0, "wire_um": 910.0, "flow_s": 34.0},
                 "usage": {"prompt_tokens": 600, "output_tokens": 200, "total_tokens": 800}},
            ],
            "short": [],
        })
        report = te.evaluate_run(self.run)
        self.assertEqual(report["totals"]["dispatch_runs"], 1)
        self.assertEqual(report["totals"]["evolution_runs"], 1)
        self.assertEqual(report["dispatch_runs"][0]["deltas_vs_reference"]["drc_count"], -8)
        evo = report["evolution_runs"][0]
        self.assertEqual(evo["cost_summary"]["total_tokens"], 1400)
        self.assertEqual(evo["cost_summary"]["best_qor_gain_ratio"], 0.08)
        self.assertEqual(evo["cost_summary"]["tokens_per_1pct_qor_gain"], 175.0)
        self.assertEqual(evo["proxy_fidelity"]["comparisons"][0]["spearman_rho"], 1.0)
        md = (self.run / "tool-evaluation.md").read_text(encoding="utf-8")
        self.assertIn("Full-flow / stage dispatch reports", md)
        self.assertIn("Placement evolution cost & fidelity summary", md)

    def test_tampered_artifact_is_flagged(self):
        directory = make_receipt(self.run)
        (directory / "result" / "routed.def").write_bytes(b"TAMPERED")
        n = te.evaluate_run(self.run)["native_experiments"][0]
        self.assertFalse(n["artifact_verified"])
        self.assertEqual(n["integrity"], "artifact_hash_mismatch")
        markdown = (self.run / "tool-evaluation.md").read_text(encoding="utf-8")
        self.assertIn("MISMATCH", markdown)

    def test_archived_receipt_without_artifact(self):
        directory = make_receipt(self.run)
        (directory / "result" / "routed.def").unlink()
        n = te.evaluate_run(self.run)["native_experiments"][0]
        self.assertIsNone(n["artifact_verified"])
        self.assertEqual(n["integrity"], "archived_receipt_only")

    def test_failed_receipt_reports_error_without_quality_claim(self):
        make_receipt(self.run, status="failed")
        n = te.evaluate_run(self.run)["native_experiments"][0]
        self.assertEqual(n["status"], "failed")
        self.assertEqual(n["error"], "Native route failed: 1")
        self.assertNotIn("candidate_drc_total", n)

    def test_no_receipts_is_stated_explicitly(self):
        report = te.evaluate_run(self.run)
        self.assertEqual(report["native_experiments"], [])
        markdown = (self.run / "tool-evaluation.md").read_text(encoding="utf-8")
        self.assertIn("No native experiment receipts", markdown)


SOURCE = '''def propose_moves(context, budget, rng):
    candidates=[]
    step=context.summary()['grid']*5
    for m in context.macros(budget['target_macro_ids']):
        for dx,dy in [(step,0),(0,step),(-step,0),(0,-step)]:
            moves=[{'macro_id':m['id'],'x':m['x']+dx,'y':m['y']+dy}]
            if context.is_legal(moves):
                candidates.append((context.hpwl(moves),moves))
    candidates.sort(key=lambda item:item[0])
    return [{'moves':item[1]} for item in candidates[:budget['max_candidates']]]
'''


class ProviderFixture:
    def generate(self, system, context, schema, seed, reasoning_effort=None):
        if "metric" in schema["properties"]:
            result = {"metric": context["tool_request"]["metric"],
                      "units": context["tool_request"]["units"],
                      "variables": "lower-left x/y on the frozen core grid",
                      "hard_constraints": aa.CONSTRAINTS,
                      "method": "rank legal axial neighbors by the host HPWL",
                      "assumptions": "toy macro-center pins",
                      "limitations": "local search, no PPA guarantee"}
        else:
            result = {"description": "OFFLINE TEST FIXTURE, not LLM-generated",
                      "source": SOURCE}
        return result, {"provider": "offline_fixture",
                        "reasoning_effort": reasoning_effort}


@unittest.skipUnless(os.name == "nt", "Windows AppContainer sandbox required")
class RealDeliveryTests(unittest.TestCase):
    def test_evaluation_of_a_real_sandbox_delivery(self):
        from macro_agent.dsh_host import initialize, ROOT
        from macro_agent.windows_sandbox import WindowsSandbox
        (ROOT / "runs").mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "runs") as temp:
            run = Path(temp) / "run"
            state = initialize(run, ROOT / "cases/toy/connected_groups.json")
            action = {"tool": "request_tool", "state_id": digest(state["case"]),
                      "reason": "need reusable ranked local search",
                      "target_ids": ["a", "b"], "metric": "weighted_macro_center_hpwl"}
            request = aa.create_request(run, state, action, "request")
            rid = request["request_id"]
            sandbox = WindowsSandbox(ROOT, timeout=10)
            for step in ("1", "2", "3"):
                result = aa.advance(run, rid, step, provider=ProviderFixture(),
                                    sandbox=sandbox, guard=lambda: None)
            self.assertEqual(result["status"], "delivered", result)
            report = te.evaluate_run(run)
            r = report["requests"][0]
            self.assertEqual(r["status"], "delivered")
            self.assertTrue(r["latest_attempt"]["improved"])
            self.assertIsNotNone(r["efficiency"]["sandbox_seconds"])
            self.assertGreater(r["cost_effectiveness"]["best_improvement_ratio"], 0)
            self.assertIsNone(r["cost"]["total_tokens"])
            self.assertEqual(report["totals"]["delivered"], 1)


if __name__ == "__main__":
    unittest.main()
