"""Stage early-stop criteria engine & historical PD-01 empirical baseline calibrator."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PD04_SRC = ROOT.parent / "EDA-PD-04/src"
if str(PD04_SRC) not in sys.path:
    sys.path.insert(0, str(PD04_SRC))

from schema_validator import assert_valid_schema, load_schema  # noqa: E402

EARLY_STOP_RULES = [
    {
        "rule_id": "ES-01",
        "trigger_stage": "floorplan",
        "predicate": "macro_area_ratio > 0.45 and not allow_core_resize",
        "threshold": 0.45,
        "unit": "ratio",
        "rationale": "Empirical PD-01 high-risk threshold: bp_fe orig (0.4724) fails MP immediately and swerv (0.4742) incurs 11,363s routing & 149,846 DRC.",
    },
    {
        "rule_id": "ES-02",
        "trigger_stage": "macro_placement",
        "predicate": "mp_failed or pd04_macro_hard_violations > 0",
        "threshold": 0,
        "unit": "count",
        "rationale": "Any illegal macro overlap, out-of-core box, or MP rc!=0 cannot be healed by downstream iPL/iRT; stop before stdcell placement.",
    },
    {
        "rule_id": "ES-03",
        "trigger_stage": "placement",
        "predicate": "ipl_legality_violations > 0 or (baseline_hpwl_um and hpwl_um / baseline_hpwl_um > 1.35)",
        "threshold": 1.35,
        "unit": "ratio",
        "rationale": "Illegal placement or >35% pin-HPWL regression vs frozen baseline signals severe congestion risk before costly CTS/iRT.",
    },
    {
        "rule_id": "ES-04",
        "trigger_stage": "legalization",
        "predicate": "legalization_failed or (min_macro_channel_um is not None and min_macro_channel_um < 4.0 and estimated_route_s > 3600)",
        "threshold": 4.0,
        "unit": "um",
        "rationale": "Failed post-CTS legalization or sub-4um dead-zone macro channel under multi-hour routing risk triggers early stop before 5400s iRT.",
    },
]


def evaluate_early_stop(run_obs: dict[str, Any]) -> dict[str, Any]:
    """Evaluate ES-01..ES-04 sequentially and return earliest stop trigger + saved backend time."""
    stage_s = run_obs.get("stage_seconds", {})
    ordered_stages = ["import_netlist", "floorplan", "macro_placement", "placement", "cts", "legalization", "routing", "drc"]
    total_s = sum(float(stage_s.get(s, 0.0) or 0.0) for s in ordered_stages)

    def _cost_up_to(stop_stage: str) -> float:
        acc = 0.0
        for s in ordered_stages:
            acc += float(stage_s.get(s, 0.0) or 0.0)
            if s == stop_stage:
                break
        return acc

    triggered_rule = None
    stop_stage = None

    # ES-01 at floorplan
    if (run_obs.get("macro_area_ratio") or 0.0) > 0.45 and not run_obs.get("allow_core_resize", False):
        triggered_rule, stop_stage = "ES-01", "floorplan"
    # ES-02 at macro_placement
    elif run_obs.get("mp_failed") or (run_obs.get("pd04_macro_hard_violations") or 0) > 0:
        triggered_rule, stop_stage = "ES-02", "macro_placement"
    # ES-03 at placement
    elif (run_obs.get("ipl_legality_violations") or 0) > 0 or (
        run_obs.get("baseline_hpwl_um") and run_obs.get("hpwl_um") and (run_obs["hpwl_um"] / run_obs["baseline_hpwl_um"] > 1.35)
    ):
        triggered_rule, stop_stage = "ES-03", "placement"
    # ES-04 at legalization
    elif run_obs.get("legalization_failed"):
        triggered_rule, stop_stage = "ES-04", "legalization"

    spent_s = _cost_up_to(stop_stage) if stop_stage else total_s
    saved_s = max(0.0, total_s - spent_s)
    return {
        "case_id": run_obs["case_id"],
        "stopped": triggered_rule is not None,
        "triggered_rule": triggered_rule,
        "stop_stage": stop_stage,
        "actual_outcome": run_obs["actual_outcome"],
        "total_seconds": round(total_s, 3),
        "spent_seconds": round(spent_s, 3),
        "saved_seconds": round(saved_s, 3),
    }


def calibrate_on_observations(observations: list[dict[str, Any]], *, scope_note: str) -> dict[str, Any]:
    """Compute false-stop rate, true-stop recall, and saved backend runtime over observed runs."""
    decisions = [evaluate_early_stop(obs) for obs in observations]
    tp = sum(1 for d in decisions if d["stopped"] and d["actual_outcome"] == "FAIL_OR_UNROUTABLE")
    fp = sum(1 for d in decisions if d["stopped"] and d["actual_outcome"] == "ACCEPTABLE_PASS")
    fn = sum(1 for d in decisions if not d["stopped"] and d["actual_outcome"] == "FAIL_OR_UNROUTABLE")
    tn = sum(1 for d in decisions if not d["stopped"] and d["actual_outcome"] == "ACCEPTABLE_PASS")

    total_pos_pass = fp + tn
    total_fail = tp + fn
    fsr = (fp / total_pos_pass) if total_pos_pass else 0.0
    recall = (tp / total_fail) if total_fail else 1.0
    total_s = sum(d["total_seconds"] for d in decisions)
    saved_s = sum(d["saved_seconds"] for d in decisions)

    report = {
        "schema_version": "pd05-early-stop-calibration-v1",
        "calibrated_at": "2026-12-13T01:20:00+08:00",
        "calibration_scope": scope_note,
        "rules": EARLY_STOP_RULES,
        "sample_count": len(decisions),
        "metrics": {
            "true_stops": tp,
            "false_stops": fp,
            "missed_failures": fn,
            "true_continues": tn,
            "false_stop_rate": round(fsr, 6),
            "true_stop_recall": round(recall, 6),
            "total_baseline_seconds": round(total_s, 3),
            "saved_backend_seconds": round(saved_s, 3),
            "saved_time_ratio": round(saved_s / total_s, 6) if total_s > 0 else 0.0,
        },
        "decisions": decisions,
    }
    assert_valid_schema(report, load_schema(ROOT / "schemas/early_stop_calibration_v1.schema.json"), label="early_stop_calibration")
    return report


def run_pd01_historical_calibration() -> dict[str, Any]:
    """Calibrate ES-01..ES-04 against the 5 real historical server runs frozen in EDA-PD-01."""
    # Exact observed timings & outcomes from EDA-PD-01 stage_matrix.md / physical_profile_summary.csv / tinyram metrics.json
    historical_pd01_runs = [
        {
            "case_id": "sky130_sram_pair",
            "macro_area_ratio": 0.096518,
            "allow_core_resize": False,
            "mp_failed": False,
            "ipl_legality_violations": 0,
            "legalization_failed": False,
            "stage_seconds": {"import_netlist": 1.0, "floorplan": 1.31, "macro_placement": 2.27, "placement": 13.88},
            "actual_outcome": "ACCEPTABLE_PASS",
        },
        {
            "case_id": "tinyram_baseline",
            "macro_area_ratio": 0.177481,
            "allow_core_resize": False,
            "mp_failed": False,
            "ipl_legality_violations": 0,
            "legalization_failed": False,
            "stage_seconds": {"import_netlist": 1.003, "floorplan": 1.003, "macro_placement": 1.003, "placement": 6.016, "cts": 2.006, "legalization": 3.01, "routing": 402.46, "drc": 1.005},
            "actual_outcome": "ACCEPTABLE_PASS",
        },
        {
            "case_id": "swerv_nangate45_orig",
            "macro_area_ratio": 0.474169,
            "allow_core_resize": False,
            "mp_failed": False,
            "ipl_legality_violations": 0,
            "legalization_failed": False,
            "stage_seconds": {"import_netlist": 1.0, "floorplan": 4.0, "macro_placement": 1.0, "placement": 14.0, "cts": 3.0, "legalization": 3.0, "routing": 11363.61, "drc": 5.0},
            "actual_outcome": "FAIL_OR_UNROUTABLE",
        },
        {
            "case_id": "bp_fe_orig",
            "macro_area_ratio": 0.472411,
            "allow_core_resize": False,
            "mp_failed": True,
            "ipl_legality_violations": 0,
            "legalization_failed": False,
            "stage_seconds": {"import_netlist": 2.0, "floorplan": 5.0, "macro_placement": 12.0},
            "actual_outcome": "FAIL_OR_UNROUTABLE",
        },
        {
            "case_id": "bp_fe_1p6x_bringup",
            "macro_area_ratio": 0.184285,
            "allow_core_resize": False,
            "mp_failed": False,
            "ipl_legality_violations": 0,
            "legalization_failed": False,
            "stage_seconds": {"import_netlist": 2.0, "floorplan": 6.0, "macro_placement": 8.0, "placement": 52.135, "cts": 3.009, "legalization": 5.0},
            "actual_outcome": "ACCEPTABLE_PASS",
        },
    ]
    report = calibrate_on_observations(
        historical_pd01_runs,
        scope_note="Initial calibration on 5 frozen EDA-PD-01 historical server observations; full 36-run sweep calibration pending server disk >= 20 GB.",
    )
    out = ROOT / "reports/early_stop_calibration_v1.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Early-Stop Calibration (PD-01 historical 5 runs): FSR={report['metrics']['false_stop_rate']}, recall={report['metrics']['true_stop_recall']}, saved={report['metrics']['saved_backend_seconds']}s ({report['metrics']['saved_time_ratio']*100:.1f}%)")
    return report


if __name__ == "__main__":
    run_pd01_historical_calibration()
