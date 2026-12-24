"""Unit tests for zero-LLM deterministic_holdout_ablation.py."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import deterministic_holdout_ablation as dha  # noqa: E402
import holdout_remote_worker as hrw  # noqa: E402


class TestDeterministicHoldoutAblation(unittest.TestCase):
    def test_plan_refuses_non_holdout_and_keeps_llm_summary_protected(self) -> None:
        plan = dha.build_trial_plan()
        self.assertEqual(len(plan), 20)  # 5 ready holdout cases x 4 dev policies
        with self.assertRaises(ValueError):
            dha.build_trial_plan(cases=["tinyram"])
        with self.assertRaises(ValueError):
            dha.build_trial_plan(cases=["bp_quad"])
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                dha.run_campaign(
                    out_dir=Path(td),
                    json_out=dha.DEFAULT_LIVE_SUMMARY,
                    is_mock_test=False,
                )

    def test_divergence_helper_and_ood_es03b_summary(self) -> None:
        self.assertTrue(hrw._detect_nesterov_divergence("Warning: NesterovPlace divergence at Iter 380"))
        self.assertFalse(hrw._detect_nesterov_divergence("Finished successfully Overflow=0.08"))

        def _fake_worker(*, ssh_host: str, preflight: bool = False, run_spec: dict | None = None, timeout_s: int = 60) -> dict:
            assert run_spec is not None
            is_stress = "D3_es03b_stress" in run_spec["attempt_id"]
            return {
                "status": "FAIL_PLACEMENT" if is_stress else "PASS",
                "stages": {
                    "floorplan": {"rc": 0, "ok": True, "seconds": 1.0},
                    "macro_placement": {"rc": 0, "ok": True, "seconds": 2.0},
                    "placement": {"rc": 1 if is_stress else 0, "ok": not is_stress, "seconds": 5.0, "final_overflow": 0.14 if is_stress else 0.08},
                },
                "macro_check": {"passed": True, "actual_min_channel_um": 6.5},
                "placement_summary": {"total_legality_violations": 0 if not is_stress else None},
                "hpwl_microns": 1000.0 if not is_stress else None,
                "hpwl_definition": "pin_based_hpwl_um" if not is_stress else None,
                "final_overflow": 0.14 if is_stress else 0.08,
                "nesterov_divergence_detected": is_stress,
                "es03b_triggered": is_stress,
                "elapsed_wall_seconds": 8.0,
            }

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            res = dha.run_campaign(
                out_dir=out_dir,
                cases=["bp_be", "ariane133"],
                json_out=out_dir / "summary.json",
                md_out=out_dir / "summary.md",
                worker_fn=_fake_worker,
                is_mock_test=True,
            )
            self.assertEqual(res["data_provenance"], "SIMULATED_DRY_RUN_SMOKE_ONLY")
            self.assertEqual(res["completed_trials"], 8)
            self.assertEqual(res["es03b_ood_evaluation"]["true_stops"], 2)
            self.assertEqual(res["es03b_ood_evaluation"]["false_stops"], 0)
            self.assertTrue((out_dir / "summary.md").is_file())

    def test_fast_linear_def_freeze(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            mp = d / "mp.def"
            fx = d / "fixed.def"
            mp.write_text(
                "VERSION 5.8 ;\nUNITS DISTANCE MICRONS 2000 ;\nCOMPONENTS 3 ;\n"
                "- m0 fakeram45_512x64 + PLACED ( 100 200 ) N ;\n"
                "- c0 INV_X1\n  + PLACED ( -1 -1 ) N ;\n"
                "- c1 BUF_X1 + PLACED ( 500 600 ) N ;\n"
                "END COMPONENTS\n",
                encoding="utf-8",
            )
            fc, rc = hrw._fast_freeze_def_linear(mp, fx, {"m0"}, {"c0"})
            self.assertEqual((fc, rc), (1, 1))
            units, comps = hrw._fast_read_def_components(fx)
            self.assertEqual(units, 2000)
            self.assertEqual(comps["m0"][1], ["FIXED", 100, 200, "N"])
            self.assertIsNone(comps["c0"][1])
            self.assertEqual(comps["c1"][1], ["PLACED", 500, 600, "N"])


if __name__ == "__main__":
    unittest.main()
