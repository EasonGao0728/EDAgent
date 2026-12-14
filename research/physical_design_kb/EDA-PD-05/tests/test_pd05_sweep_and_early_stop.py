"""Unit tests for EDA-PD-05 Parameter Sweep Matrix, Safety Gates & Early-Stop Calibrator."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PD04_SRC = ROOT.parent / "EDA-PD-04/src"
for p in (ROOT / "src", PD04_SRC):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from early_stop_calibrator import calibrate_on_observations, evaluate_early_stop, run_pd01_historical_calibration  # noqa: E402
from schema_validator import load_schema, validate_against_schema  # noqa: E402
from sweep_matrix import DEV_CASES, HOLDOUT_CASES_EXCLUDED, build_sweep_matrix  # noqa: E402


class TestPD05SweepAndEarlyStop(unittest.TestCase):
    def test_01_sweep_matrix_has_36_runs_3_dev_cases_and_no_holdout_leakage(self):
        matrix = build_sweep_matrix()
        self.assertGreaterEqual(matrix["run_count"], 30)
        self.assertEqual(matrix["run_count"], 36)
        self.assertEqual(matrix["dev_cases"], DEV_CASES)
        used_cases = {r["case_id"] for r in matrix["runs"]}
        self.assertEqual(used_cases, set(DEV_CASES))
        self.assertFalse(used_cases & set(HOLDOUT_CASES_EXCLUDED))
        self.assertGreaterEqual(matrix["safety_gates"]["min_disk_avail_gb"], 20)
        self.assertEqual(matrix["safety_gates"]["max_active_ieda_procs"], 0)
        self.assertTrue(matrix["safety_gates"]["cleanup_large_artifacts"])

        # swerv baseline (scale=1.0, macro_area_ratio=0.4742) must be flagged by PD-04 precheck, while 1.30x expansion passes
        swerv_base = next(r for r in matrix["runs"] if r["case_id"] == "swerv_nangate45" and r["sweep_factor"] == "baseline")
        swerv_exp = next(r for r in matrix["runs"] if r["case_id"] == "swerv_nangate45" and r["params"]["core_scale"] == 1.30 and r["sweep_factor"] == "core_scale")
        self.assertEqual(swerv_base["pd04_precheck_status"], "ABORT_SPEC_CONFLICT")
        self.assertIn("MS-MACRO_AREA_RATIO_CAP", swerv_base["pd04_precheck_violated_rules"])
        self.assertEqual(swerv_exp["pd04_precheck_status"], "PASS")
        self.assertLess(swerv_exp["pd04_precheck_macro_area_ratio"], 0.30)

        errs = validate_against_schema(matrix, load_schema(ROOT / "schemas/sweep_matrix_v1.schema.json"))
        self.assertEqual(errs, [])

    def test_02_early_stop_rules_and_pd01_historical_calibration(self):
        rep = run_pd01_historical_calibration()
        self.assertEqual(rep["sample_count"], 5)
        self.assertEqual(rep["metrics"]["false_stop_rate"], 0.0)
        self.assertEqual(rep["metrics"]["true_stop_recall"], 1.0)
        self.assertGreater(rep["metrics"]["saved_backend_seconds"], 11000.0)

        # Synthetic ES-02 & ES-03 trigger checks
        d2 = evaluate_early_stop({
            "case_id": "synth_mp_fail", "macro_area_ratio": 0.25, "mp_failed": True,
            "stage_seconds": {"import_netlist": 1, "floorplan": 2, "macro_placement": 5, "placement": 100, "routing": 3000},
            "actual_outcome": "FAIL_OR_UNROUTABLE",
        })
        self.assertTrue(d2["stopped"])
        self.assertEqual(d2["triggered_rule"], "ES-02")
        self.assertEqual(d2["saved_seconds"], 3100.0)

        d3 = evaluate_early_stop({
            "case_id": "synth_hpwl_blowup", "macro_area_ratio": 0.20, "mp_failed": False,
            "ipl_legality_violations": 0, "baseline_hpwl_um": 28000.0, "hpwl_um": 42000.0,
            "stage_seconds": {"import_netlist": 1, "floorplan": 1, "macro_placement": 1, "placement": 10, "routing": 1000},
            "actual_outcome": "FAIL_OR_UNROUTABLE",
        })
        self.assertTrue(d3["stopped"])
        self.assertEqual(d3["triggered_rule"], "ES-03")
        self.assertEqual(d3["saved_seconds"], 1000.0)

        # False-stop accounting test
        cal = calibrate_on_observations([
            {"case_id": "false_stop_sample", "macro_area_ratio": 0.46, "allow_core_resize": False, "stage_seconds": {"floorplan": 2, "routing": 100}, "actual_outcome": "ACCEPTABLE_PASS"},
            {"case_id": "good_continue", "macro_area_ratio": 0.20, "stage_seconds": {"floorplan": 2, "routing": 100}, "actual_outcome": "ACCEPTABLE_PASS"},
        ], scope_note="unit test false-stop rate")
        self.assertEqual(cal["metrics"]["false_stops"], 1)
        self.assertAlmostEqual(cal["metrics"]["false_stop_rate"], 0.5, places=6)

    def test_03_remote_worker_tcl_generation_and_ipl_parser(self):
        from sweep_remote_worker import build_sweep_tcl, parse_ipl_summary_report

        matrix = build_sweep_matrix()
        run0 = matrix["runs"][0]
        tcl = build_sweep_tcl(
            run0,
            lef_mounts=["/in/cell_0.lef"],
            lib_mounts=["/in/lib_0.lib"],
            die_rect_um=[0.0, 0.0, 98.23, 106.4],
            core_rect_um=run0["derived_core_rect_um"],
            top_module="tinyram",
        )
        self.assertIn("placer_run_mp", tcl)
        self.assertIn("placer_run_pl", tcl)
        self.assertIn("PD05_SWEEP_RUN_OK", tcl)

        sample_report = (
            "| Instances Count | 3053 |\n"
            "| Total HPWL | 555380 |\n"
            "| Core Range Violated Count | 0 |\n"
            "| Row/Site Alignment Violated Count | 0 |\n"
            "| Power Alignment Violated Count | 0 |\n"
            "| Overlap Violated Count | 0 |\n"
        )
        parsed = parse_ipl_summary_report(sample_report)
        self.assertEqual(parsed["hpwl_dbu"], 555380)
        self.assertEqual(parsed["total_legality_violations"], 0)
        self.assertTrue(parsed["placement_checks_passed"])

    def test_04_sweep_runner_safety_gate_block_resume_and_simulated_36_run_pipeline(self):
        import tempfile
        from sweep_runner import run_sweep_pipeline, simulate_single_run_local

        matrix = build_sweep_matrix()
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # 1. Gate block halts immediately with 0 runs executed
            blocked = run_sweep_pipeline(
                matrix,
                results_path=td_path / "blocked.json",
                calibration_path=td_path / "blocked_cal.json",
                executor=simulate_single_run_local,
                gate_checker=lambda: {"allowed": False, "blocked_reasons": ["ACTIVE_LXQ_INTERN_IEDA_PROCS (count=4)"]},
                is_live=False,
            )
            self.assertEqual(blocked["results"]["completed_runs"], 0)
            self.assertIn("ACTIVE_LXQ_INTERN_IEDA_PROCS", blocked["results"]["blocked_reasons"][0])

            # 2. Partial execution (10 runs) -> resume remaining 26 -> exact 36/36 idempotency
            res_p1 = run_sweep_pipeline(
                matrix,
                results_path=td_path / "sim_results.json",
                calibration_path=td_path / "sim_cal.json",
                executor=simulate_single_run_local,
                resume=True,
                limit=10,
                is_live=False,
            )
            self.assertEqual(res_p1["results"]["completed_runs"], 10)
            self.assertEqual(res_p1["results"]["newly_executed"], 10)

            res_full = run_sweep_pipeline(
                matrix,
                results_path=td_path / "sim_results.json",
                calibration_path=td_path / "sim_cal.json",
                executor=simulate_single_run_local,
                resume=True,
                is_live=False,
            )
            self.assertEqual(res_full["results"]["completed_runs"], 36)
            self.assertEqual(res_full["results"]["newly_executed"], 26)
            self.assertFalse(res_full["results"]["is_live_server_result"])
            self.assertEqual(res_full["calibration"]["sample_count"], 36)
            self.assertEqual(res_full["calibration"]["metrics"]["false_stop_rate"], 0.0)


if __name__ == "__main__":
    unittest.main()
