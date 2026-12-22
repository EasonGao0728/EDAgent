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

    def test_03_remote_worker_tcl_generation_wrapper_and_ipl_parser(self):
        import tempfile
        from sweep_remote_worker import adapt_sweep_configs, build_sweep_tcl, parse_ipl_summary_report
        from sweep_runner import build_remote_wrapper

        matrix = build_sweep_matrix()
        run0 = matrix["runs"][0]  # tinyram (nangate45)
        run_sky = next(r for r in matrix["runs"] if r["case_id"] == "sky130_sram_pair")

        tcls_ng = build_sweep_tcl(
            run0,
            lef_mounts=["/reference/data/input3.lef"],
            lib_mounts=["/reference/data/input5.lib"],
            die_rect_um=[0.0, 0.0, 98.23, 106.4],
            core_rect_um=run0["derived_core_rect_um"],
            top_module="tinyram",
        )
        self.assertIn("init_floorplan", tcls_ng["floorplan"])
        self.assertIn("-core_site FreePDK45_38x28_10R_NP_162NW_34O", tcls_ng["floorplan"])
        self.assertIn("gern_track -layer metal1", tcls_ng["floorplan"])
        self.assertIn("init_pl -config /work/config/pl_default_config.json", tcls_ng["macro_placement"])
        self.assertIn("placer_run_mp", tcls_ng["macro_placement"])
        self.assertIn("run_placer -config /work/config/pl_default_config.json", tcls_ng["placement"])
        self.assertNotIn("placer_init", tcls_ng["macro_placement"])
        self.assertNotIn("placer_run_pl", tcls_ng["placement"])

        tcls_sky = build_sweep_tcl(
            run_sky,
            lef_mounts=["/reference/pdk/lef/sky130_fd_sc_hs_merged.lef"],
            lib_mounts=["/reference/pdk/lib/sky130_fd_sc_hs__tt_025C_1v80.lib"],
            die_rect_um=[0.0, 0.0, 1500.0, 1500.0],
            core_rect_um=run_sky["derived_core_rect_um"],
            top_module="gcd",
            core_site="unit",
            io_rule={"layer": "met5", "width_dbu": 2000, "height_dbu": 2000},
        )
        self.assertIn("-core_site unit -io_site unit -corner_site unit", tcls_sky["floorplan"])
        self.assertIn("gern_track -layer met5", tcls_sky["floorplan"])

        # Verify SSH remote wrapper compiles cleanly with `from __future__ import annotations` inside worker!
        wrapper = build_remote_wrapper(
            ["--run-json"],
            env_payload_key="PD05_RUN_JSON",
            payload_json=json.dumps(run0, ensure_ascii=False),
        )
        compile(wrapper, "<remote_wrapper_test>", "exec")

        # Verify adapt_sweep_configs patches target_density & strips legacy PL.MP
        with tempfile.TemporaryDirectory() as td:
            src_cfg = Path(td) / "src_cfg"
            dst_cfg = Path(td) / "dst_cfg"
            src_cfg.mkdir()
            (src_cfg / "pl_default_config.json").write_text(
                json.dumps({"PL": {"MP": {"halo_x": 0}, "num_threads": 2, "GP": {"Density": {"target_density": 0.6}}}}),
                encoding="utf-8",
            )
            (src_cfg / "flow_config.json").write_text(
                '{"ConfigPath":{"idb_path":"${CONFIG_DIR}/db_default_config.json"}}',
                encoding="utf-8",
            )
            applied = adapt_sweep_configs(
                src_cfg,
                dst_cfg,
                run_spec={"params": {"target_density": 0.45}, "budget": {"cpu_threads": 4}},
                manifest={"placement_profile": {"bin_cnt_x": 64, "bin_cnt_y": 64}},
            )
            self.assertEqual(applied["target_density"], 0.45)
            self.assertEqual(applied["num_threads"], 4)
            patched = json.loads((dst_cfg / "pl_default_config.json").read_text(encoding="utf-8"))
            self.assertNotIn("MP", patched["PL"])
            self.assertEqual(patched["PL"]["GP"]["Density"]["bin_cnt_x"], 64)
            self.assertIn("/work/config/db_default_config.json", (dst_cfg / "flow_config.json").read_text(encoding="utf-8"))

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

            # 1b. Remote-worker safety gate refusal also stops cleanly without polluting completed_runs
            remote_blocked = run_sweep_pipeline(
                matrix,
                results_path=td_path / "remote_blocked.json",
                calibration_path=td_path / "remote_blocked_cal.json",
                executor=lambda r: {
                    "run_id": r["run_id"],
                    "status": "BLOCKED_BY_SAFETY_GATE",
                    "preflight_gates": {"blocked_reasons": ["ACTIVE_LXQ_INTERN_IEDA_PROCS (count=4)"]},
                },
                is_live=False,
            )
            self.assertEqual(remote_blocked["results"]["completed_runs"], 0)
            self.assertIn("ACTIVE_LXQ_INTERN_IEDA_PROCS", remote_blocked["results"]["blocked_reasons"][0])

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

            # 3. Mid-sweep teammate preemption pauses cleanly after N runs and resumes to 36/36
            call_counter = {"n": 0}

            def _preempt_after_5():
                call_counter["n"] += 1
                if call_counter["n"] <= 5:
                    return {"allowed": True, "blocked_reasons": []}
                return {"allowed": False, "blocked_reasons": ["ACTIVE_LXQ_INTERN_IEDA_PROCS (count=4)"]}

            paused = run_sweep_pipeline(
                matrix,
                results_path=td_path / "preempt.json",
                calibration_path=td_path / "preempt_cal.json",
                executor=simulate_single_run_local,
                gate_checker=_preempt_after_5,
                resume=True,
                is_live=False,
            )
            self.assertEqual(paused["results"]["completed_runs"], 5)
            self.assertIn("ACTIVE_LXQ_INTERN_IEDA_PROCS", paused["results"]["blocked_reasons"][0])

            resumed = run_sweep_pipeline(
                matrix,
                results_path=td_path / "preempt.json",
                calibration_path=td_path / "preempt_cal.json",
                executor=simulate_single_run_local,
                gate_checker=lambda: {"allowed": True, "blocked_reasons": []},
                resume=True,
                is_live=False,
            )
            self.assertEqual(resumed["results"]["completed_runs"], 36)
            self.assertEqual(resumed["results"]["newly_executed"], 31)
            self.assertEqual(resumed["results"]["blocked_reasons"], [])


if __name__ == "__main__":
    unittest.main()
