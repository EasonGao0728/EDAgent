"""Unit tests for independent EDA-PD-05 v2 early-stop candidate (ES-03b)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from early_stop_v2 import (  # noqa: E402
    build_live_v2_observations,
    evaluate_early_stop_v2,
    run_v2_calibration_comparison,
)


class TestES03bV2(unittest.TestCase):
    def test_01_live_n36_lifts_recall_to_100pct_with_zero_false_stops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rep = run_v2_calibration_comparison(Path(tmp) / "v2.json")
        self.assertTrue(rep["pd01_historical_n5"]["parity_exact"])
        self.assertEqual(rep["pd01_historical_n5"]["v2_metrics"]["saved_backend_seconds"], 11401.61)

        m1 = rep["pd05_live_n36"]["v1_metrics"]
        m2 = rep["pd05_live_n36"]["v2_metrics"]
        self.assertEqual(m1["true_stop_recall"], 0.666667)
        self.assertEqual(m2["true_stop_recall"], 1.0)
        self.assertEqual(m2["false_stop_rate"], 0.0)
        self.assertEqual(m2["true_stops"], 3)
        self.assertEqual(m2["false_stops"], 0)
        self.assertEqual(m2["missed_failures"], 0)
        self.assertEqual(m2["true_continues"], 33)
        self.assertEqual(rep["pd05_live_n36"]["newly_caught_failures"], ["swerv_nangate45:SWP-031"])

        dist = rep["observed_overflow_distribution"]
        self.assertEqual(dist["pass_runs_with_overflow"], 33)
        self.assertAlmostEqual(dist["pass_overflow_max"], 0.0999433, places=6)
        self.assertEqual(dist["pass_divergence_count"], 0)

    def test_02_boundary_thresholds_protect_00999433_pass_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rep = run_v2_calibration_comparison(Path(tmp) / "v2.json")
        sens = {row["overflow_threshold"]: row for row in rep["overflow_threshold_sensitivity"]}
        self.assertGreater(sens[0.095]["false_stops"], 0)
        self.assertGreater(sens[0.099]["false_stops"], 0)
        self.assertEqual(sens[0.100]["false_stops"], 0)
        self.assertEqual(sens[0.100]["true_stop_recall"], 1.0)

    def test_03_synthetic_triggers_and_downstream_savings(self) -> None:
        base = {
            "case_id": "synth_pass",
            "macro_area_ratio": 0.25,
            "allow_core_resize": False,
            "mp_failed": False,
            "ipl_legality_violations": 0,
            "legalization_failed": False,
            "placement_failed": False,
            "final_overflow": 0.0999433,
            "nesterov_divergence_detected": False,
            "stage_seconds": {"floorplan": 2.0, "macro_placement": 1.0, "placement": 10.0, "routing": 500.0},
            "actual_outcome": "ACCEPTABLE_PASS",
        }
        self.assertFalse(evaluate_early_stop_v2(base)["stopped"])

        ov_fail = {**base, "case_id": "synth_ov", "final_overflow": 0.1001, "actual_outcome": "FAIL_OR_UNROUTABLE"}
        d_ov = evaluate_early_stop_v2(ov_fail)
        self.assertTrue(d_ov["stopped"])
        self.assertEqual(d_ov["triggered_rule"], "ES-03b")
        self.assertEqual(d_ov["stop_stage"], "placement")
        self.assertEqual(d_ov["saved_seconds"], 500.0)

        div_fail = {**base, "case_id": "synth_div", "final_overflow": 0.098, "nesterov_divergence_detected": True, "actual_outcome": "FAIL_OR_UNROUTABLE"}
        self.assertEqual(evaluate_early_stop_v2(div_fail)["triggered_rule"], "ES-03b")

        rc_fail = {**base, "case_id": "synth_rc", "final_overflow": None, "placement_failed": True, "actual_outcome": "FAIL_OR_UNROUTABLE"}
        self.assertEqual(evaluate_early_stop_v2(rc_fail)["triggered_rule"], "ES-03b")

    def test_04_v1_frozen_files_untouched_and_zero_holdout_leak(self) -> None:
        obs = build_live_v2_observations()
        self.assertEqual(len(obs), 36)
        for o in obs:
            low = o["case_id"].lower()
            for tok in ("ariane", "bp_be", "bp_multi", "bp_quad"):
                self.assertNotIn(tok, low)
        v1 = json.loads((ROOT / "reports/early_stop_calibration_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(v1["sample_count"], 5)
        self.assertEqual(len(v1["rules"]), 4)


if __name__ == "__main__":
    unittest.main()
