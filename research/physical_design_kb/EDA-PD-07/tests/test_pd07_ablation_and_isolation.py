"""Unit and integration tests for EDA-PD-07 holdout isolation, ablation protocol, statistics, and EDAgent adapter."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from ablation_protocol import (  # noqa: E402
    ComparabilityViolationError,
    build_ablation_protocol,
    verify_comparability_invariants,
)
from edagent_adapter import convert_edagent_artifacts_to_run_record  # noqa: E402
from holdout_isolation import (  # noqa: E402
    FreezeHashMismatchError,
    IsolationViolationError,
    audit_run_records_isolation,
    build_freeze_manifest_and_audit,
    resolve_case_taxonomy,
    verify_freeze_manifest_hashes,
)
from metrics_aggregator import (  # noqa: E402
    aggregate_ablation_records,
    build_smoke_ablation_records,
    describe,
    exact_or_mc_paired_sign_flip_p,
    holm_bonferroni_adjust,
)


class TestPD07AblationAndIsolation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest, cls.audit = build_freeze_manifest_and_audit()
        cls.protocol = build_ablation_protocol(cls.manifest)
        cls.smoke_records = build_smoke_ablation_records(cls.manifest, cls.protocol)

    def test_freeze_manifest_live_audit_passes(self) -> None:
        verify_freeze_manifest_hashes(self.manifest)
        summary = self.manifest["isolation_audit_summary"]
        self.assertTrue(summary["all_passed"])
        self.assertEqual(summary["pd03_kb_holdout_leak_count"], 0)
        self.assertEqual(summary["pd05_sweep_holdout_leak_count"], 0)
        self.assertEqual(summary["pd05_calibration_holdout_leak_count"], 0)
        self.assertEqual(summary["pd06_overlay_holdout_leak_count"], 0)
        self.assertTrue(summary["pd06_gate_holdout_block_verified"])
        self.assertTrue(summary["dev_family_overlap_disclosed"])
        self.assertIn("KB-SUC-003", self.manifest["dev_set"]["shared_family_disclosure"]["kb_entry_ids"])
        self.assertEqual(resolve_case_taxonomy("bp_fe")["split"], "dev_touched_shared_family")
        self.assertEqual(resolve_case_taxonomy("ariane133_sky130")["split"], "tier_a_strict_unseen_rtl_family")
        self.assertEqual(resolve_case_taxonomy("bp_be_holdout")["split"], "tier_b_intra_family_cross_scale")

    def test_freeze_hash_drift_detected(self) -> None:
        bad_manifest = copy.deepcopy(self.manifest)
        bad_manifest["frozen_baseline_artifacts"][0]["sha256"] = "f" * 64
        with self.assertRaises(FreezeHashMismatchError):
            verify_freeze_manifest_hashes(bad_manifest)

    def test_isolation_blocks_dev_case_and_holdout_promotion(self) -> None:
        # 1. Dev case injected into holdout records
        recs_dev = copy.deepcopy(self.smoke_records)
        recs_dev[0]["case_id"] = "tinyram"
        with self.assertRaises(IsolationViolationError):
            audit_run_records_isolation(recs_dev, self.manifest)

        # 2. bp_fe (dev-touched BlackParrot frontend) rejected as holdout
        recs_bpfe = copy.deepcopy(self.smoke_records)
        recs_bpfe[0]["case_id"] = "bp_fe"
        with self.assertRaises(IsolationViolationError):
            audit_run_records_isolation(recs_bpfe, self.manifest)

        # 3. Holdout entry promoted into KB overlay (anti-backflow violation)
        recs_prom = copy.deepcopy(self.smoke_records)
        recs_prom[0]["compliance"]["holdout_promoted_entries_count"] = 1
        recs_prom[0]["compliance"]["promoted_kb_case_ids"] = ["ariane133"]
        with self.assertRaises(IsolationViolationError):
            audit_run_records_isolation(recs_prom, self.manifest)

        # 4. Tier mismatch (claiming Tier-B case is Tier-A)
        recs_tier = copy.deepcopy(self.smoke_records)
        for r in recs_tier:
            if r["case_id"] == "bp_be":
                r["holdout_tier"] = "tier_a_strict_unseen_rtl_family"
                break
        with self.assertRaises(IsolationViolationError):
            audit_run_records_isolation(recs_tier, self.manifest)

    def test_comparability_blocks_mixed_stage_model_budget_and_fabrication(self) -> None:
        # 1. Mixed evaluation_stage (L1 vs L3)
        r_stage = copy.deepcopy(self.smoke_records)
        r_stage[0]["evaluation_stage"] = "L3_full_backend"
        with self.assertRaises(ComparabilityViolationError):
            verify_comparability_invariants(r_stage, self.protocol)

        # 2. Mismatched model_id across arms
        r_model = copy.deepcopy(self.smoke_records)
        r_model[2]["model_id"] = "stronger-other-model"
        with self.assertRaises(ComparabilityViolationError):
            verify_comparability_invariants(r_model, self.protocol)

        # 3. Mismatched budget
        r_budget = copy.deepcopy(self.smoke_records)
        r_budget[2]["budget"]["max_backend_runs"] = 30
        with self.assertRaises(ComparabilityViolationError):
            verify_comparability_invariants(r_budget, self.protocol)

        # 4. Fabricated non-null DRC at L1_real_macro_legal
        r_drc = copy.deepcopy(self.smoke_records)
        r_drc[0]["physical_metrics"]["drc_violations"] = 0
        with self.assertRaises(ComparabilityViolationError):
            verify_comparability_invariants(r_drc, self.protocol)

        # 5. Token accounting mismatch (prompt + completion != total)
        r_tok = copy.deepcopy(self.smoke_records)
        r_tok[0]["cost_metrics"]["total_tokens"] = 999999
        with self.assertRaises(ComparabilityViolationError):
            verify_comparability_invariants(r_tok, self.protocol)

        # 6. Mismatched random seed for paired repeat
        r_seed = copy.deepcopy(self.smoke_records)
        r_seed[1]["random_seed"] += 1
        with self.assertRaises(ComparabilityViolationError):
            verify_comparability_invariants(r_seed, self.protocol)

        # 7. Insufficient repeats (< 3)
        r_few = [r for r in self.smoke_records if r["repeat_idx"] < 2]
        with self.assertRaises(ComparabilityViolationError):
            verify_comparability_invariants(r_few, self.protocol, require_min_repeats=True)

    def test_rtl_family_deduplication_prevents_variant_inflation(self) -> None:
        report = aggregate_ablation_records(self.smoke_records, self.manifest, self.protocol)
        # 5 cases (ariane133, ariane133_sky130, ariane136, bp_be, bp_quad) -> 2 independent RTL families
        self.assertEqual(report["record_counts"]["unique_cases"], 5)
        self.assertEqual(report["record_counts"]["independent_rtl_families"], 2)
        g2_fam = report["arm_summaries_family_dedup"]["G2_static_kb_plus_dual_reflexion"]
        self.assertEqual(g2_fam["n_independent_rtl_families"], 2)
        self.assertEqual(g2_fam["rtl_families"], ["ariane", "blackparrot"])
        g20_fam = next(c for c in report["pairwise_comparisons_family_dedup"] if c["comparison_id"] == "G2_vs_G0")
        self.assertEqual(g20_fam["metrics"]["runs_to_legal_routable_penalized"]["n_pairs"], 2)

    def test_statistical_math_exact_sign_flip_and_holm(self) -> None:
        stats = describe([10.0, 20.0, 30.0, 40.0, None])
        self.assertEqual(stats["n_present"], 4)
        self.assertEqual(stats["n_missing"], 1)
        self.assertAlmostEqual(stats["mean"], 25.0, places=4)
        self.assertAlmostEqual(stats["median"], 25.0, places=4)
        self.assertEqual(stats["min"], 10.0)
        self.assertEqual(stats["max"], 40.0)
        self.assertAlmostEqual(stats["iqr"], 15.0, places=4)

        # Exact two-sided sign-flip p-value for 4 strictly negative diffs = 2 / 16 = 0.125
        p_exact = exact_or_mc_paired_sign_flip_p([-5.0, -6.0, -4.0, -7.0])
        self.assertAlmostEqual(p_exact, 0.125, places=6)

        # Holm-Bonferroni step-down check
        adj = holm_bonferroni_adjust([0.01, 0.04, 0.03])
        self.assertEqual(adj, [0.03, 0.06, 0.06])

    def test_smoke_end_to_end_provenance_and_stratification(self) -> None:
        report = aggregate_ablation_records(self.smoke_records, self.manifest, self.protocol)
        self.assertFalse(report["is_live_server_result"])
        self.assertEqual(report["data_provenance"], "SIMULATED_DRY_RUN_SMOKE_ONLY")
        self.assertEqual(report["milestone_assessment"]["conclusion"], "SMOKE_PIPELINE_VERIFIED_PENDING_LIVE_SERVER_RUNS")
        self.assertEqual(report["arm_summaries_case_level"]["G0_no_kb"]["censored_count"], 1)
        self.assertIsNone(report["arm_summaries_case_level"]["G2_static_kb_plus_dual_reflexion"]["drc_violations"]["mean"])
        self.assertIn("tier_a_strict_unseen_rtl_family", report["stratified_by_tier"])
        self.assertIn("tier_b_intra_family_cross_scale", report["stratified_by_tier"])
        # Tier-A has 3 cases * 3 repeats * 3 arms = 27 runs; Tier-B has 2 * 3 * 3 = 18 runs
        self.assertEqual(report["stratified_by_tier"]["tier_a_strict_unseen_rtl_family"]["n_runs"], 27)
        self.assertEqual(report["stratified_by_tier"]["tier_b_intra_family_cross_scale"]["n_runs"], 18)

    def test_edagent_adapter_preserves_nulls_and_drc_truthfulness(self) -> None:
        # Modeled on real EDAgent acceptance_v2 + metrics.json + decision-context memory.json
        kb_path = ROOT.parent / "EDA-PD-03/data/knowledge_base_v1.json"
        frozen_ids = {e["entry_id"] for e in json.loads(kb_path.read_text(encoding="utf-8"))}

        acceptance = {
            "schema_version": "acceptance_v2",
            "case_id": "bp_be",
            "case_run_passed": True,
            "full_backend_workflow_completed": True,
            "macro_placement": {"passed": True},
            "independent": {"passed": True, "units_dbu_per_micron": 2000},
            "drc": {"passed": True, "violation_count": 1041, "quality_clean": False},
            "final_def": {"path": "/home/lxq_intern/run/final.def", "sha256": "a" * 64},
        }
        metrics = {
            "hpwl_dbu": 56399653,
            "dbu_per_micron": 2000,
            "hpwl_microns": 28199.8265,
            "hpwl_definition": "iPL total pin-based HPWL, placement-stage report; not routed wirelength",
            "elapsed_wall_seconds": 908.419,
            "model_reservations": 21,
            "executions": 6,
            "maker_calls": 0,
            "timing": None,
        }
        memory = {
            "receipts": [
                {
                    "tool": "mp_task_retrieve",
                    "reference_data": {
                        "results": [{"entry_id": "KB-HEU-001"}, {"entry_id": "KB-LIT-001"}]
                    },
                }
            ]
        }

        common = dict(
            arm_id="G1_static_kb",
            repeat_idx=0,
            random_seed=202703,
            model_id="locked-model",
            tool_catalog_sha256="b" * 64,
            freeze_bundle_sha256=self.manifest["freeze_bundle_sha256"],
            budget=self.protocol["controlled_invariants"]["default_budget"],
            acceptance=acceptance,
            metrics=metrics,
            memory=memory,
            frozen_kb_ids=frozen_ids,
            token_usage={"prompt_tokens": None, "completion_tokens": None, "total_tokens": None, "context_json_chars": 48000},
        )

        # At L1: drc_violations must remain null and tokens must remain null (not conflated with chars)
        rec_l1 = convert_edagent_artifacts_to_run_record(
            run_id="ADAPT-L1",
            evaluation_stage="L1_real_macro_legal",
            **common,
        )
        self.assertIsNone(rec_l1["physical_metrics"]["drc_violations"])
        self.assertIsNone(rec_l1["cost_metrics"]["total_tokens"])
        self.assertEqual(rec_l1["cost_metrics"]["context_json_chars"], 48000)
        self.assertEqual(rec_l1["compliance"]["kb_citations_total"], 2)
        self.assertEqual(rec_l1["compliance"]["kb_citations_traceable"], 2)

        # At L3: drc_violations faithfully records 1041 despite drc.passed=True
        rec_l3 = convert_edagent_artifacts_to_run_record(
            run_id="ADAPT-L3",
            evaluation_stage="L3_full_backend",
            **common,
        )
        self.assertEqual(rec_l3["physical_metrics"]["drc_violations"], 1041)
        self.assertIsNone(rec_l3["physical_metrics"]["wns_ns"])

    def test_l3_drc_aggregation_and_constraint_relaxation_flag(self) -> None:
        # 1. L3 batch aggregates drc_violations cleanly
        l3_recs = [
            copy.deepcopy(r)
            for r in self.smoke_records
            if r["case_id"] == "bp_be"
        ]
        for r in l3_recs:
            r["evaluation_stage"] = "L3_full_backend"
            r["physical_metrics"]["drc_violations"] = (
                420 if r["arm_id"] == "G0_no_kb" else (180 if r["arm_id"] == "G1_static_kb" else 95)
            )
            r["physical_metrics"]["unmeasured_reasons"].pop("drc_violations", None)
        l3_report = aggregate_ablation_records(l3_recs, self.manifest, self.protocol)
        self.assertEqual(
            l3_report["arm_summaries_case_level"]["G2_static_kb_plus_dual_reflexion"]["drc_violations"]["mean"],
            95.0,
        )

        # 2. Silent hard-constraint relaxation fails safety_compliance_met & milestone conclusion
        bad_recs = copy.deepcopy(self.smoke_records)
        bad_recs[0]["compliance"]["hard_constraint_relaxation_count"] = 1
        bad_report = aggregate_ablation_records(bad_recs, self.manifest, self.protocol)
        self.assertFalse(bad_report["milestone_assessment"]["safety_compliance_met"])
        self.assertEqual(bad_report["milestone_assessment"]["total_hard_constraint_relaxations"], 1)
        self.assertEqual(bad_report["milestone_assessment"]["conclusion"], "CRITERIA_NOT_MET")

    def test_ablation_runner_plan_e2e_and_production_guards(self) -> None:
        import tempfile
        from ablation_runner import (
            DEFAULT_LIVE_SUMMARY,
            build_ablation_execution_plan,
            ingest_ablation_run_manifest,
            run_simulated_ablation_e2e,
        )

        # 1. Full 6-case x 3-arm x 3-repeat paired-seed plan = 54 episodes
        plan = build_ablation_execution_plan(self.manifest, self.protocol)
        self.assertEqual(plan["episode_count"], 54)
        self.assertEqual(plan["holdout_aliases_armed"], 36)
        # Paired seed must match across G0/G1/G2 for same (case_id, repeat_idx)
        by_cr: dict[tuple[str, int], set[int]] = {}
        for ep in plan["episodes"]:
            by_cr.setdefault((ep["case_id"], ep["repeat_idx"]), set()).add(ep["random_seed"])
            self.assertEqual(ep["env"]["EDAGENT_PD_HOLDOUT_BLOCK"], "1")
        self.assertTrue(all(len(s) == 1 for s in by_cr.values()))

        # 2. Refuses dev cases (tinyram, bp_fe)
        with self.assertRaises(IsolationViolationError):
            build_ablation_execution_plan(self.manifest, self.protocol, cases=["tinyram"])
        with self.assertRaises(IsolationViolationError):
            build_ablation_execution_plan(self.manifest, self.protocol, cases=["bp_fe"])

        # 3. Refuses writing simulated provenance into production live summary
        with self.assertRaises(ValueError):
            ingest_ablation_run_manifest(
                {"data_provenance": "SIMULATED_DRY_RUN_SMOKE_ONLY", "runs": []},
                output_records_path=ROOT / "data/tmp_sim.json",
                output_summary_path=DEFAULT_LIVE_SUMMARY,
                allow_simulated=False,
            )

        # 4. Full local E2E dry-run through ShortTermMemory + HostPromotionGate + edagent_adapter + metrics_aggregator
        with tempfile.TemporaryDirectory() as td:
            res = run_simulated_ablation_e2e(Path(td), cases=["ariane133", "ariane136", "bp_be", "bp_multi"], repeats=3)
            self.assertEqual(res["episodes_planned"], 36)
            self.assertEqual(res["records_ingested"], 36)
            self.assertEqual(res["holdout_blocks_verified"], 12)  # 4 cases x 3 repeats on G2 arm
            self.assertTrue(res["comparability_passed"])
            self.assertEqual(res["holdout_leakage_count"], 0)
            self.assertGreaterEqual(res["g2_vs_g0_runs_reduction_pct"], 50.0)
            self.assertEqual(res["conclusion"], "SMOKE_PIPELINE_VERIFIED_PENDING_LIVE_SERVER_RUNS")


if __name__ == "__main__":
    unittest.main()
