"""Independent v2 early-stop candidate evaluation adding ES-03b (iPL overflow / divergence catch).

Leaves frozen v1 baseline (`early_stop_calibrator.py`, `early_stop_calibration_v1.json`,
`sweep_matrix_v1.json`, `early_stop_calibration_live.json`) 100% untouched so EDA-PD-07's
cryptographic freeze lock (`e1f939b9776a`) remains byte-for-byte invariant.

Usage:
  py -3 -B src/early_stop_v2.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from early_stop_calibrator import (  # noqa: E402
    EARLY_STOP_RULES,
    calibrate_on_observations,
    evaluate_early_stop,
)

TZ_CN = timezone(timedelta(hours=8))
DEFAULT_OVERFLOW_THRESHOLD = 0.10

EARLY_STOP_RULE_ES03B: dict[str, Any] = {
    "rule_id": "ES-03b",
    "trigger_stage": "placement",
    "predicate": (
        "placement_failed or (final_overflow is not None and final_overflow > 0.10) "
        "or nesterov_divergence_detected"
    ),
    "threshold": DEFAULT_OVERFLOW_THRESHOLD,
    "unit": "overflow_ratio",
    "rationale": (
        "Empirical PD-05 live calibration (34 executed runs): all 33 passing runs converged with "
        "final_overflow in [0.0, 0.0999433] and zero divergence warnings, whereas SWP-031 failed "
        "in iPL NesterovPlace at Iter 380 with Overflow=0.12952 > 0.10 and divergence warning."
    ),
}

EARLY_STOP_RULES_V2: list[dict[str, Any]] = [
    *EARLY_STOP_RULES,
    EARLY_STOP_RULE_ES03B,
]


def evaluate_early_stop_v2(
    run_obs: dict[str, Any],
    *,
    overflow_threshold: float = DEFAULT_OVERFLOW_THRESHOLD,
) -> dict[str, Any]:
    """Evaluate v1 ES-01..ES-04 plus candidate ES-03b at placement stage."""
    base = evaluate_early_stop(run_obs)
    if base["stopped"]:
        return {**base, "policy_version": "v2_with_es03b"}

    final_ov = run_obs.get("final_overflow")
    hit_es03b = (
        bool(run_obs.get("placement_failed", False))
        or bool(run_obs.get("nesterov_divergence_detected", False))
        or (final_ov is not None and float(final_ov) > float(overflow_threshold))
    )
    if not hit_es03b:
        return {**base, "policy_version": "v2_with_es03b"}

    stage_s = run_obs.get("stage_seconds", {})
    ordered_stages = ["import_netlist", "floorplan", "macro_placement", "placement", "cts", "legalization", "routing", "drc"]
    total_s = sum(float(stage_s.get(s, 0.0) or 0.0) for s in ordered_stages)
    spent_s = 0.0
    for s in ordered_stages:
        spent_s += float(stage_s.get(s, 0.0) or 0.0)
        if s == "placement":
            break
    saved_s = max(0.0, total_s - spent_s)
    return {
        "case_id": run_obs["case_id"],
        "stopped": True,
        "triggered_rule": "ES-03b",
        "stop_stage": "placement",
        "actual_outcome": run_obs["actual_outcome"],
        "total_seconds": round(total_s, 3),
        "spent_seconds": round(spent_s, 3),
        "saved_seconds": round(saved_s, 3),
        "policy_version": "v2_with_es03b",
    }


def _metrics_from_decisions(decisions: list[dict[str, Any]]) -> dict[str, Any]:
    tp = sum(1 for d in decisions if d["stopped"] and d["actual_outcome"] == "FAIL_OR_UNROUTABLE")
    fp = sum(1 for d in decisions if d["stopped"] and d["actual_outcome"] == "ACCEPTABLE_PASS")
    fn = sum(1 for d in decisions if not d["stopped"] and d["actual_outcome"] == "FAIL_OR_UNROUTABLE")
    tn = sum(1 for d in decisions if not d["stopped"] and d["actual_outcome"] == "ACCEPTABLE_PASS")
    total_pos = fp + tn
    total_fail = tp + fn
    total_s = sum(d["total_seconds"] for d in decisions)
    saved_s = sum(d["saved_seconds"] for d in decisions)
    return {
        "true_stops": tp,
        "false_stops": fp,
        "missed_failures": fn,
        "true_continues": tn,
        "false_stop_rate": round(fp / total_pos, 6) if total_pos else 0.0,
        "true_stop_recall": round(tp / total_fail, 6) if total_fail else 1.0,
        "total_baseline_seconds": round(total_s, 3),
        "saved_backend_seconds": round(saved_s, 3),
        "saved_time_ratio": round(saved_s / total_s, 6) if total_s > 0 else 0.0,
    }


def build_live_v2_observations(
    sweep_results_path: Path = ROOT / "reports/sweep_results_live.json",
    overflow_path: Path = ROOT / "data/sweep_overflow_live.json",
) -> list[dict[str, Any]]:
    sw = json.loads(sweep_results_path.read_text(encoding="utf-8"))
    ov_rows = json.loads(overflow_path.read_text(encoding="utf-8"))
    ov_by_id = {r["run_id"]: r for r in ov_rows}

    baseline_hpwl: dict[str, float] = {}
    for rec in sw["receipts"]:
        if rec.get("sweep_factor") == "baseline" and rec.get("status") == "PASS" and rec.get("hpwl_um"):
            baseline_hpwl[rec["case_id"]] = float(rec["hpwl_um"])

    observations: list[dict[str, Any]] = []
    for rec in sw["receipts"]:
        rid = str(rec["run_id"])
        cid = str(rec["case_id"])
        status = str(rec.get("status") or "")
        ov_meta = ov_by_id.get(rid, {})
        failed_stage = str(rec.get("failed_stage") or "")
        is_fail = status != "PASS"
        observations.append({
            "case_id": f"{cid}:{rid}",
            "macro_area_ratio": float(rec.get("pd04_precheck_macro_area_ratio") or 0.0),
            "allow_core_resize": bool("MS-ASPECT_RATIO_TARGET" not in (rec.get("pd04_precheck_violated_rules") or []))
            if status == "ABORT_SPEC_CONFLICT" and float(rec.get("pd04_precheck_macro_area_ratio") or 0.0) <= 0.45
            else False,
            "pd04_macro_hard_violations": len(rec.get("pd04_precheck_violated_rules") or [])
            if status == "ABORT_SPEC_CONFLICT"
            else 0,
            "mp_failed": bool(rec.get("mp_failed", False)),
            "ipl_legality_violations": int(rec.get("ipl_legality_violations") or 0),
            "legalization_failed": failed_stage == "legalization",
            "baseline_hpwl_um": baseline_hpwl.get(cid),
            "hpwl_um": rec.get("hpwl_um"),
            "placement_failed": failed_stage == "placement" or bool(ov_meta.get("ipl_fail_msg", False)),
            "final_overflow": ov_meta.get("final_overflow"),
            "nesterov_divergence_detected": bool(ov_meta.get("divergence", False)),
            "stage_seconds": dict(rec.get("stage_seconds") or {}),
            "actual_outcome": "FAIL_OR_UNROUTABLE" if is_fail else "ACCEPTABLE_PASS",
        })
    return observations


def run_v2_calibration_comparison(
    out_path: Path = ROOT / "reports/early_stop_calibration_v2_es03b.json",
) -> dict[str, Any]:
    """Compare v1 vs v2(ES-03b) on PD-01 (N=5) and PD-05 live (N=36) plus overflow threshold sweep."""
    # Historical PD-01 5 runs (exact match to early_stop_calibrator.py; v1 files untouched)
    pd01_runs = [
        {
            "case_id": "sky130_sram_pair",
            "macro_area_ratio": 0.096518,
            "allow_core_resize": False,
            "mp_failed": False,
            "ipl_legality_violations": 0,
            "legalization_failed": False,
            "placement_failed": False,
            "final_overflow": None,
            "nesterov_divergence_detected": False,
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
            "placement_failed": False,
            "final_overflow": None,
            "nesterov_divergence_detected": False,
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
            "placement_failed": False,
            "final_overflow": None,
            "nesterov_divergence_detected": False,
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
            "placement_failed": False,
            "final_overflow": None,
            "nesterov_divergence_detected": False,
            "stage_seconds": {"import_netlist": 2.0, "floorplan": 5.0, "macro_placement": 12.0},
            "actual_outcome": "FAIL_OR_UNROUTABLE",
        },
        {
            "case_id": "bp_fe_1p6x_bringup",
            "macro_area_ratio": 0.184275,
            "allow_core_resize": True,
            "mp_failed": False,
            "ipl_legality_violations": 0,
            "legalization_failed": False,
            "placement_failed": False,
            "final_overflow": None,
            "nesterov_divergence_detected": False,
            "stage_seconds": {"import_netlist": 2.0, "floorplan": 4.0, "macro_placement": 14.0, "placement": 35.0, "cts": 15.0, "legalization": 10.0},
            "actual_outcome": "ACCEPTABLE_PASS",
        },
    ]
    pd01_v1 = calibrate_on_observations(pd01_runs, scope_note="PD-01 historical N=5 v1 parity check")
    pd01_v2_dec = [evaluate_early_stop_v2(obs) for obs in pd01_runs]
    pd01_v2_metrics = _metrics_from_decisions(pd01_v2_dec)

    live_obs = build_live_v2_observations()
    live_v1_dec = [evaluate_early_stop(obs) for obs in live_obs]
    live_v1_metrics = _metrics_from_decisions(live_v1_dec)
    live_v2_dec = [evaluate_early_stop_v2(obs) for obs in live_obs]
    live_v2_metrics = _metrics_from_decisions(live_v2_dec)

    # Sensitivity sweep on overflow threshold using real measured final_overflow values
    sensitivity: list[dict[str, Any]] = []
    for thr in (0.095, 0.099, 0.100, 0.105, 0.120, 0.130):
        decs = [evaluate_early_stop_v2(obs, overflow_threshold=thr) for obs in live_obs]
        m = _metrics_from_decisions(decs)
        sensitivity.append({
            "overflow_threshold": thr,
            "false_stops": m["false_stops"],
            "false_stop_rate": m["false_stop_rate"],
            "true_stops": m["true_stops"],
            "true_stop_recall": m["true_stop_recall"],
            "note": "SWP-031 also caught by placement_failed/divergence flags when thr >= 0.130"
            if thr >= 0.130
            else ("tighter than max passing overflow 0.0999433" if thr < 0.100 else "clean separation above max passing overflow 0.0999433"),
        })

    pass_ovs = [
        float(o["final_overflow"])
        for o in live_obs
        if o["actual_outcome"] == "ACCEPTABLE_PASS" and o.get("final_overflow") is not None
    ]
    fail_ovs = [
        {"case_id": o["case_id"], "final_overflow": o["final_overflow"], "divergence": o["nesterov_divergence_detected"]}
        for o in live_obs
        if o["actual_outcome"] == "FAIL_OR_UNROUTABLE" and o.get("final_overflow") is not None
    ]

    report = {
        "schema_version": "pd05-early-stop-calibration-v2-candidate",
        "generated_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "v1_baseline_frozen_untouched": True,
        "candidate_rule_added": EARLY_STOP_RULE_ES03B,
        "rules_v2": EARLY_STOP_RULES_V2,
        "observed_overflow_distribution": {
            "pass_runs_with_overflow": len(pass_ovs),
            "pass_overflow_min": min(pass_ovs) if pass_ovs else None,
            "pass_overflow_max": max(pass_ovs) if pass_ovs else None,
            "pass_divergence_count": sum(1 for o in live_obs if o["actual_outcome"] == "ACCEPTABLE_PASS" and o["nesterov_divergence_detected"]),
            "fail_runs_with_overflow": fail_ovs,
        },
        "pd01_historical_n5": {
            "v1_metrics": pd01_v1["metrics"],
            "v2_metrics": pd01_v2_metrics,
            "parity_exact": pd01_v1["metrics"] == pd01_v2_metrics,
        },
        "pd05_live_n36": {
            "v1_metrics": live_v1_metrics,
            "v2_metrics": live_v2_metrics,
            "newly_caught_failures": [
                d2["case_id"]
                for d1, d2 in zip(live_v1_dec, live_v2_dec)
                if (not d1["stopped"]) and d2["stopped"]
            ],
            "downstream_cost_note": (
                "Because this L1/L2 sweep terminates at placement, measured saved_backend_seconds on SWP-031 is 0.0 s; "
                "in a full-backend flow, stopping at placement avoids downstream CTS+legalization+iRT "
                "(e.g. tinyram baseline measured 408.5 s post-placement; swerv orig measured 11,374.6 s post-placement)."
            ),
            "v2_non_continue_decisions": [d for d in live_v2_dec if d["stopped"]],
        },
        "overflow_threshold_sensitivity": sensitivity,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    rep = run_v2_calibration_comparison()
    m1 = rep["pd05_live_n36"]["v1_metrics"]
    m2 = rep["pd05_live_n36"]["v2_metrics"]
    print(
        f"ES-03b v2 eval complete | PD-01 parity={rep['pd01_historical_n5']['parity_exact']} | "
        f"PD-05 N=36 v1 recall={m1['true_stop_recall']} FSR={m1['false_stop_rate']} -> "
        f"v2 recall={m2['true_stop_recall']} FSR={m2['false_stop_rate']} | "
        f"newly_caught={rep['pd05_live_n36']['newly_caught_failures']}"
    )


if __name__ == "__main__":
    main()
