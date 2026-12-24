"""Unit tests for EDA-PD-06 Dual-Layer Reflexion Framework."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PD03_KB = ROOT.parent / "EDA-PD-03/data/knowledge_base_v1.json"
PD04_ROOT = ROOT.parent / "EDA-PD-04"
for p in (ROOT / "src", PD04_ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from closed_loop_demo import run_closed_loop_demo  # noqa: E402
from geometry_checker import check_model_spec  # noqa: E402
from promotion_gate import HostPromotionGate, file_sha256  # noqa: E402
from rework_protocol import ReworkProtocolError, build_failure_rework_record  # noqa: E402
from schema_validator import load_schema  # noqa: E402
from short_term_memory import ShortTermMemory, ShortTermMemoryError  # noqa: E402


class TestPD06DualReflexion(unittest.TestCase):
    def test_01_schemas_valid_draft_2020_12(self):
        for name in (
            "short_term_reflection.schema.json",
            "failure_rework_record.schema.json",
            "promotion_decision.schema.json",
        ):
            sc = load_schema(ROOT / "schemas" / name)
            self.assertEqual(sc["$schema"], "https://json-schema.org/draft/2020-12/schema")

    def test_02_short_term_isolation_and_decision_context_compat(self):
        task_a = {
            "run": "run-a",
            "state_id": "state_aaa111",
            "contract": {"case_id": "tinyram", "backend_version": "v2", "goal": "full_backend"},
        }
        task_b = {
            "run": "run-b",
            "state_id": "state_bbb222",
            "contract": {"case_id": "swerv", "backend_version": "v2", "goal": "full_backend"},
        }
        with tempfile.TemporaryDirectory() as td:
            stm = ShortTermMemory(Path(td) / "mem")
            rec_a = stm.record_receipt(task_a, "mp_quality_inspect", {"kind": "quality"}, {"status": "review_required"})
            refl_a = stm.reflect(
                task_a,
                state_id="state_aaa111",
                evidence_ids=[rec_a["id"]],
                lesson="当前宏通道过窄，保留原检查点。",
                next_action="返工调整通道宽度后重检。",
            )
            self.assertEqual(refl_a["validation"], "unverified")
            self.assertEqual(refl_a["authority"], "model_hypothesis_not_instruction")
            self.assertEqual(refl_a["promotion"], "none; no cross-task generalization or tool generation")

            # Stale state rejected
            with self.assertRaises(ShortTermMemoryError) as ctx:
                stm.reflect(task_a, state_id="stale_state", evidence_ids=[rec_a["id"]], lesson="x", next_action="y")
            self.assertEqual(ctx.exception.code, "STALE_REFLECTION_STATE")

            # Cross-task evidence rejected (mirrors dsh/decision-context.mjs)
            with self.assertRaises(ShortTermMemoryError) as ctx2:
                stm.reflect(task_b, state_id="state_bbb222", evidence_ids=[rec_a["id"]], lesson="x", next_action="y")
            self.assertEqual(ctx2.exception.code, "UNKNOWN_OR_CROSS_TASK_EVIDENCE")

            # Unknown receipt rejected
            with self.assertRaises(ShortTermMemoryError) as ctx3:
                stm.reflect(task_a, state_id="state_aaa111", evidence_ids=["deadbeef00"], lesson="x", next_action="y")
            self.assertEqual(ctx3.exception.code, "UNKNOWN_OR_CROSS_TASK_EVIDENCE")

            # Task B sees ZERO reflections from Task A
            self.assertEqual(len(stm.get_task_reflections(task_a)), 1)
            self.assertEqual(len(stm.get_task_reflections(task_b)), 0)
            fb_a = stm.to_decision_context_attempts_feedback(task_a)
            fb_b = stm.to_decision_context_attempts_feedback(task_b)
            self.assertEqual(len(fb_a["reflections"]), 1)
            self.assertEqual(len(fb_b["reflections"]), 0)

    def test_03_failure_rework_record_and_spec_conflict_no_relax(self):
        tiny_spec = json.loads((PD04_ROOT / "examples/tinyram_modelspec_valid.json").read_text(encoding="utf-8"))
        tiny_state = json.loads((PD04_ROOT / "examples/tinyram_layout_state.json").read_text(encoding="utf-8"))
        # Induce a spec conflict: fixed core vs tight macro_area_ratio_cap
        conflict_spec = copy.deepcopy(tiny_spec)
        for hc in conflict_spec["hard_constraints"]:
            if hc["rule_id"] == "MS-MACRO_AREA_RATIO_CAP":
                hc["params"]["max_ratio"] = 0.10
        chk = check_model_spec(conflict_spec, tiny_state)
        self.assertEqual(chk["status"], "ABORT_SPEC_CONFLICT")

        task = {
            "run": "run-conflict",
            "state_id": "state_conf_01",
            "contract": {"case_id": "tinyram", "backend_version": "v2", "goal": "floorplan"},
        }
        rec = build_failure_rework_record(
            task,
            stage="floorplan",
            evidence_refs=[{"path": "/home/lxq_intern/ev.json", "sha256": "a" * 64, "kind": "stage_receipt"}],
            root_cause_summary="Fixed core macro_area_ratio 0.1775 exceeds cap 0.10; contract conflict.",
            rework_actions=["Escalate to host/human for controlled site-aligned core resize branch"],
            check_result=chk,
        )
        self.assertEqual(rec["status"], "aborted_contract_conflict")
        self.assertTrue(rec["rework_plan"]["preserve_hard_constraints"])
        self.assertTrue(rec["rework_plan"]["requires_human_contract_revision"])
        self.assertIn("MS-MACRO_AREA_RATIO_CAP", rec["violated_rule_ids"])

        # Reject unknown MS-* rule ID
        with self.assertRaises(ReworkProtocolError):
            build_failure_rework_record(
                task,
                stage="floorplan",
                evidence_refs=[{"path": "/home/lxq_intern/ev.json", "sha256": "a" * 64, "kind": "stage_receipt"}],
                root_cause_summary="Invalid fabricated MS rule ID test.",
                rework_actions=["Do not accept unknown rule"],
                violated_rule_ids=["MS-NONEXISTENT_RULE"],
            )

    def test_04_promotion_gate_rejects_fabricated_metrics_and_unknown_rules(self):
        gate = HostPromotionGate(holdout_case_ids={"ariane133_holdout"}, verify_local_evidence_files=True)
        with tempfile.TemporaryDirectory() as td:
            ev_file = Path(td) / "receipt.json"
            ev_file.write_text('{"ok": true}\n', encoding="utf-8")
            ev_sha = file_sha256(ev_file)

            valid_cand = {
                "schema_version": "pd02-knowledge-entry-v1",
                "entry_id": "KB-RFL-099",
                "title": "Nangate45 测试条目用于验证宿主门禁数值一致性检查",
                "source_type": "success_case",
                "polarity": "positive",
                "authority": "reference_data_only",
                "source": {"source_ref": str(ev_file), "section_or_page": "unit test", "content_version": ev_sha[:12]},
                "applicability": {
                    "pdks": ["nangate45"],
                    "stages": ["floorplan"],
                    "backend_versions": ["catalog-nangate-full-v1-ssh-bwrap-quality-v2"],
                    "case_ids": ["tinyram"],
                    "macro_scale": {"min_macros": 2, "max_macros": 2},
                    "evaluation_levels": ["L1_real_macro_legal"],
                },
                "preconditions": ["Nangate45 L1 单元测试"],
                "content": {
                    "summary": "L1 几何校验通过测试条目，用于核验宿主指标一致性与未知 MS 规则拦截。",
                    "recommendation": "仅接受与宿主独立测算一致的指标。",
                    "rationale": "防止模型在总结时虚构指标或规则编号。",
                    "limitations": ["单元测试样例"],
                    "related_rule_ids": ["MS-CHANNEL_WIDTH"],
                },
                "verification": {
                    "status": "verified_from_run",
                    "host_verified": True,
                    "state_id": "state_test_999",
                    "evidence_refs": [{"path": str(ev_file), "sha256": ev_sha, "kind": "stage_receipt"}],
                    "metrics_snapshot": {"pin_based_hpwl_um": 277.69, "drc_violations": None},
                    "reviewed_at": "2026-12-13",
                    "reviewed_by": "host_gate",
                },
                "tags": ["unit_test", "reflexion"],
            }

            # Passes when host_verified_metrics matches
            ok_dec = gate.evaluate(valid_cand, host_verified_metrics={"pin_based_hpwl_um": 277.69, "drc_violations": None})
            self.assertEqual(ok_dec["outcome"], "ADMITTED")

            # Rejected when claimed metric diverges from host_verified_metrics
            bad_val = copy.deepcopy(valid_cand)
            bad_val["verification"]["metrics_snapshot"]["pin_based_hpwl_um"] = 100.0
            dec_m = gate.evaluate(bad_val, host_verified_metrics={"pin_based_hpwl_um": 277.69, "drc_violations": None})
            self.assertEqual(dec_m["outcome"], "REJECTED")
            self.assertIn("fabricated_metric_mismatch", dec_m["rejection_codes"])

            # Rejected when unknown MS-* rule ID is cited
            bad_rule = copy.deepcopy(valid_cand)
            bad_rule["content"]["related_rule_ids"] = ["MS-BOGUS_RULE"]
            dec_r = gate.evaluate(bad_rule)
            self.assertEqual(dec_r["outcome"], "REJECTED")
            self.assertIn("unknown_ms_rule_id", dec_r["rejection_codes"])

    def test_05_full_closed_loop_demo_and_baseline_immutability(self):
        before_kb_sha = file_sha256(PD03_KB)
        with tempfile.TemporaryDirectory() as td:
            rep = run_closed_loop_demo(work_dir=Path(td))
            self.assertTrue(rep["all_passed"])
            self.assertEqual(rep["unverified_admitted_count"], 0)
            self.assertEqual(rep["short_term_cross_task_leakage"], 0)
            self.assertEqual(rep["overlay_entry_ids"], ["KB-RFL-001", "KB-RFL-002"])
            self.assertTrue(rep["loop1_failure_rework_promotion"]["promoted_entry_retrieved"])
            self.assertTrue(rep["loop2_rework_success_promotion"]["promoted_entry_retrieved"])
            self.assertEqual(rep["loop3_adversarial_gate_stress"]["blocked_count"], 10)
            self.assertEqual(rep["loop3_adversarial_gate_stress"]["duplicate_idempotency_outcome"], "SKIPPED_DUPLICATE")
        # Guarantee read-only PD-03 baseline KB was never modified
        self.assertEqual(file_sha256(PD03_KB), before_kb_sha)

    def test_06_batch_ingest_pd05_36_runs_crosses_120_with_zero_regression_and_holdout_armor(self):
        pd05_src = ROOT.parent / "EDA-PD-05/src"
        if str(pd05_src) not in sys.path:
            sys.path.insert(0, str(pd05_src))
        from batch_ingest import run_batch_ingest
        from sweep_matrix import build_sweep_matrix
        from sweep_runner import run_sweep_pipeline, simulate_single_run_local

        matrix = build_sweep_matrix()
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            sim_results_path = td_path / "sim_sweep.json"
            run_sweep_pipeline(
                matrix,
                results_path=sim_results_path,
                calibration_path=td_path / "sim_cal.json",
                executor=simulate_single_run_local,
                is_live=False,
            )

            # 1. Refuses writing simulated runs into production live_overlay_kb.json
            with self.assertRaisesRegex(ValueError, "REFUSED_SIMULATED_TO_PRODUCTION"):
                run_batch_ingest(sim_results_path, allow_simulated=False)

            # 2. Full 36-run batch ingest into temp dir crosses >= 120 verified entries (86 + 36 = 122) with 0 regression
            rep = run_batch_ingest(
                sim_results_path,
                overlay_path=td_path / "sim_overlay.json",
                audit_log_path=td_path / "sim_audit.jsonl",
                report_path=td_path / "sim_report.json",
                allow_simulated=True,
            )
            self.assertEqual(rep["admitted_count"], 36)
            self.assertEqual(rep["rejected_count"], 0)
            self.assertEqual(rep["consolidated_kb_total_entries"], 122)
            self.assertTrue(rep["m4_target_120_reached"])
            self.assertTrue(rep["pd03_76query_regression"]["zero_regression_passed"])

            # 3. Re-running on same overlay is 100% idempotent (36 SKIPPED_DUPLICATE)
            rep2 = run_batch_ingest(
                sim_results_path,
                overlay_path=td_path / "sim_overlay.json",
                audit_log_path=td_path / "sim_audit.jsonl",
                report_path=td_path / "sim_report2.json",
                allow_simulated=True,
            )
            self.assertEqual(rep2["admitted_count"], 0)
            self.assertEqual(rep2["duplicate_count"], 36)

            # 4. Injecting a holdout case (ariane133) into sweep input MUST be blocked at Gate 3
            raw = json.loads(sim_results_path.read_text(encoding="utf-8"))
            ho = copy.deepcopy(raw["receipts"][0])
            ho["run_id"] = "SWP-HOLDOUT-PROBE"
            ho["case_id"] = "ariane133"
            raw["receipts"] = [ho]
            ho_path = td_path / "holdout_probe.json"
            ho_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
            rep_ho = run_batch_ingest(
                ho_path,
                overlay_path=td_path / "ho_overlay.json",
                audit_log_path=td_path / "ho_audit.jsonl",
                report_path=td_path / "ho_report.json",
                allow_simulated=True,
            )
            self.assertEqual(rep_ho["admitted_count"], 0)
            self.assertEqual(rep_ho["rejected_count"], 1)
            self.assertIn("holdout_case_promotion_blocked", rep_ho["decisions"][0]["rejection_codes"])

    def test_07_live_three_stage_receipts_and_non_physical_error_guard(self) -> None:
        from batch_ingest import run_batch_ingest

        fake_sha_a = "a" * 64
        fake_sha_b = "b" * 64
        fake_sha_c = "c" * 64
        live_payload = {
            "schema_version": "pd05-sweep-results-v1",
            "is_live_server_result": True,
            "simulation_marker": None,
            "total_planned_runs": 5,
            "completed_runs": 5,
            "receipts": [
                {
                    "schema_version": "pd05-sweep-run-receipt-v1",
                    "run_id": "SWP-LIVE-01",
                    "case_id": "tinyram",
                    "pdk": "nangate45",
                    "sweep_factor": "core_scale",
                    "params": {"core_scale": 1.15, "aspect_ratio": 1.0, "macro_halo_um": 4.0, "min_channel_um": 8.0, "target_density": 0.6},
                    "pd04_precheck_status": "PASS",
                    "pd04_precheck_macro_area_ratio": 0.133664,
                    "pd04_precheck_violated_rules": [],
                    "is_live_server_result": True,
                    "evaluation_stage": "L2_std_placement_proxy",
                    "status": "PASS",
                    "mp_failed": False,
                    "macro_geometry_audit": {"passed": True, "errors": [], "actual_min_channel_um": 12.4, "actual_min_halo_um": 4.2, "halo_intrusion_count": 0},
                    "ipl_legality_violations": 0,
                    "hpwl_um": 274.5,
                    "drc_violations": None,
                    "wns_ns": None,
                    "tns_ns": None,
                    "wall_seconds": 18.2,
                    "def_sha256": fake_sha_a,
                    "log_path": "/home/lxq_intern/pd01/sweep/SWP-LIVE-01/run.log",
                    "log_sha256": fake_sha_a,
                },
                {
                    "schema_version": "pd05-sweep-run-receipt-v1",
                    "run_id": "SWP-LIVE-02",
                    "case_id": "swerv_nangate45",
                    "pdk": "nangate45",
                    "sweep_factor": "core_scale",
                    "params": {"core_scale": 1.15, "aspect_ratio": 1.0, "macro_halo_um": 4.0, "min_channel_um": 8.0, "target_density": 0.55},
                    "pd04_precheck_status": "PASS",
                    "pd04_precheck_macro_area_ratio": 0.358,
                    "pd04_precheck_violated_rules": [],
                    "is_live_server_result": True,
                    "evaluation_stage": "L1_real_macro_legal",
                    "status": "FAIL",
                    "failed_stage": "macro_placement_legality",
                    "mp_failed": True,
                    "macro_geometry_audit": {"passed": False, "errors": ["macro_overlap:gen_11599_:gen_5613_"]},
                    "ipl_legality_violations": None,
                    "hpwl_um": None,
                    "drc_violations": None,
                    "wns_ns": None,
                    "tns_ns": None,
                    "wall_seconds": 45.1,
                    "def_sha256": fake_sha_b,
                    "log_path": "/home/lxq_intern/pd01/sweep/SWP-LIVE-02/run.log",
                    "log_sha256": fake_sha_b,
                },
                {
                    "schema_version": "pd05-sweep-run-receipt-v1",
                    "run_id": "SWP-LIVE-03",
                    "case_id": "swerv_nangate45",
                    "pdk": "nangate45",
                    "sweep_factor": "target_density",
                    "params": {"core_scale": 1.30, "aspect_ratio": 1.0, "macro_halo_um": 4.0, "min_channel_um": 8.0, "target_density": 0.40},
                    "pd04_precheck_status": "PASS",
                    "pd04_precheck_macro_area_ratio": 0.281,
                    "pd04_precheck_violated_rules": [],
                    "is_live_server_result": True,
                    "evaluation_stage": "L1_real_macro_legal",
                    "status": "TIMEOUT",
                    "failed_stage": "placement",
                    "mp_failed": False,
                    "macro_geometry_audit": {"passed": True, "errors": []},
                    "ipl_legality_violations": None,
                    "hpwl_um": None,
                    "drc_violations": None,
                    "wns_ns": None,
                    "tns_ns": None,
                    "wall_seconds": 1800.0,
                    "def_sha256": fake_sha_c,
                    "log_path": "/home/lxq_intern/pd01/sweep/SWP-LIVE-03/run.log",
                    "log_sha256": fake_sha_c,
                },
                {"run_id": "SWP-SSH-ERR", "case_id": "tinyram", "status": "SSH_EXEC_ERROR"},
                {"run_id": "SWP-GATE-BLK", "case_id": "tinyram", "status": "BLOCKED_BY_SAFETY_GATE"},
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            inp = td_path / "live_receipts.json"
            inp.write_text(json.dumps(live_payload, indent=2), encoding="utf-8")
            ov = td_path / "live_ov.json"
            rep = run_batch_ingest(
                inp,
                overlay_path=ov,
                audit_log_path=td_path / "live_audit.jsonl",
                report_path=td_path / "live_rep.json",
                allow_simulated=False,
            )
            self.assertEqual(rep["admitted_count"], 3)
            self.assertEqual(rep["rejected_count"], 2)
            non_phys = [d for d in rep["decisions"] if d["outcome"] == "REJECTED_NON_PHYSICAL_ERROR"]
            self.assertEqual(len(non_phys), 2)
            entries = json.loads(ov.read_text(encoding="utf-8"))["entries"]
            self.assertEqual(entries[0]["verification"]["metrics_snapshot"]["actual_min_channel_um"], 12.4)
            self.assertEqual(entries[0]["verification"]["metrics_snapshot"]["actual_min_halo_um"], 4.2)
            self.assertIn("MS-NON_OVERLAP", entries[1]["content"]["related_rule_ids"])


if __name__ == "__main__":
    unittest.main()
