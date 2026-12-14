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


if __name__ == "__main__":
    unittest.main()
