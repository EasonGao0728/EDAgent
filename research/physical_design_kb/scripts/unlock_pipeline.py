"""Unified server-unlock orchestration pipeline for EDA-PD-01 -> PD-05 -> PD-06 -> PD-07 -> PD-08.

Modes:
  py -3 -B scripts/unlock_pipeline.py --check-only       # Read-only server gate + local readiness check (0 writes)
  py -3 -B scripts/unlock_pipeline.py --preflight-verify # Zero-write SSH audit of E4-L2 + all 36 PD-05 inputs/configs/Tcl/iEDA SHA
  py -3 -B scripts/unlock_pipeline.py --simulate-e2e     # Full pure-local simulated E2E dry-run verifying 86 -> 122/120
  py -3 -B scripts/unlock_pipeline.py --execute          # Live server execution (strictly blocked unless disk >= 20GB & procs == 0)
  py -3 -B scripts/unlock_pipeline.py --wait-and-execute # Poll safety gates until clear, then run --execute automatically
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
PD05_SRC = WORKSPACE_ROOT / "EDA-PD-05/src"
PD06_SRC = WORKSPACE_ROOT / "EDA-PD-06/src"
PD08_SRC = WORKSPACE_ROOT / "EDA-PD-08/src"
for p in (PD05_SRC, PD06_SRC, PD08_SRC):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from asset_packager import consolidate_verified_kb_assets, verify_upstream_modules  # noqa: E402
from batch_ingest import run_batch_ingest  # noqa: E402
from sweep_matrix import build_sweep_matrix  # noqa: E402
from sweep_runner import (  # noqa: E402
    check_remote_safety_gates,
    dispatch_preflight_ssh,
    run_sweep_pipeline,
    simulate_single_run_local,
)

TZ_CN = timezone(timedelta(hours=8))


def _run_step(cmd: list[str], cwd: Path, title: str) -> None:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    print(f"\n>>> [{title}] {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(cwd), env=env)
    if proc.returncode != 0:
        raise SystemExit(f"Step failed (rc={proc.returncode}): {title}")


def run_check_only(host: str) -> dict[str, Any]:
    gates = check_remote_safety_gates(host=host)
    audit = verify_upstream_modules(WORKSPACE_ROOT)
    _, kb_summary = consolidate_verified_kb_assets(WORKSPACE_ROOT)
    summary = {
        "mode": "check_only",
        "server_gates": gates,
        "upstream_all_passed": audit["all_checksum_manifests_passed"],
        "upstream_verified_files": audit["total_verified_files"],
        "verified_kb_entries": kb_summary["total_verified_active_entries"],
        "m4_target_entries": kb_summary["m4_target_entries"],
        "remaining_gap": kb_summary["remaining_gap_to_m4_target"],
        "ready_for_live_unlock": bool(gates.get("allowed") and audit["all_checksum_manifests_passed"]),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def run_preflight_verify(host: str) -> dict[str, Any]:
    """Pure read-only SSH preflight check for BOTH EDA-PD-01 E4-L2 and all 36 EDA-PD-05 runs (0 writes)."""
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"

    e4_proc = subprocess.run(
        [sys.executable, "-B", "scripts/run_e4.py", "--preflight-only"],
        cwd=str(WORKSPACE_ROOT / "EDA-PD-01"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=45,
    )
    e4_preflight = (
        json.loads(e4_proc.stdout)
        if e4_proc.returncode == 0 and e4_proc.stdout.strip()
        else {"all_preflight_checks_passed": False, "error": (e4_proc.stderr or e4_proc.stdout)[-600:]}
    )

    matrix = json.loads((WORKSPACE_ROOT / "EDA-PD-05/data/sweep_matrix_v1.json").read_text(encoding="utf-8"))
    pd05_preflight = dispatch_preflight_ssh(matrix["runs"], host=host)
    audit = verify_upstream_modules(WORKSPACE_ROOT)

    out = {
        "mode": "preflight_verify",
        "zero_server_writes": True,
        "checked_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "upstream_all_passed": audit["all_checksum_manifests_passed"],
        "upstream_verified_files": audit["total_verified_files"],
        "e4_l2_preflight": e4_preflight,
        "pd05_36run_preflight": pd05_preflight,
        "all_preflight_checks_passed": bool(
            audit["all_checksum_manifests_passed"]
            and e4_preflight.get("all_preflight_checks_passed")
            and pd05_preflight.get("all_preflight_checks_passed")
        ),
        "ready_for_live_unlock_now": bool(
            audit["all_checksum_manifests_passed"]
            and e4_preflight.get("all_preflight_checks_passed")
            and pd05_preflight.get("all_preflight_checks_passed")
            and (pd05_preflight.get("safety_gates") or {}).get("allowed")
        ),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    if not out["all_preflight_checks_passed"]:
        raise SystemExit("Preflight verification FAILED.")
    return out


def run_wait_and_execute(
    host: str,
    *,
    skip_e4: bool = False,
    poll_interval_s: int = 120,
    max_wait_minutes: int = 360,
) -> None:
    """Poll remote safety gates read-only until clear, then launch full live unlock pipeline."""
    deadline = time.monotonic() + max_wait_minutes * 60
    attempt = 0
    while True:
        attempt += 1
        gates = check_remote_safety_gates(host=host)
        ts = datetime.now(TZ_CN).isoformat(timespec="seconds")
        print(
            f"[{ts}] wait poll #{attempt}: allowed={gates.get('allowed')} | "
            f"disk={gates.get('disk_avail_gb')}G | pd01={gates.get('pd01_mb')}MB | "
            f"active_procs={gates.get('active_ieda_procs')} | blocked={gates.get('blocked_reasons')}",
            flush=True,
        )
        if gates.get("allowed"):
            print("Safety gates cleared! Starting live unlock pipeline...", flush=True)
            run_live_execute(host, skip_e4=skip_e4)
            return
        if time.monotonic() >= deadline:
            raise SystemExit(f"Timed out after {max_wait_minutes} min waiting for server safety gates to clear.")
        time.sleep(max(15, poll_interval_s))


def run_simulated_e2e() -> dict[str, Any]:
    """Run full pure-local simulated unlock pipeline inside a temp dir (0 writes to server or production KB)."""
    matrix = build_sweep_matrix()
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        sim_sweep = td_path / "sweep_results_simulated.json"
        sim_cal = td_path / "early_stop_calibration_simulated.json"
        sim_overlay = td_path / "simulated_overlay_kb.json"
        sim_audit = td_path / "simulated_promotion_audit.jsonl"
        sim_report = td_path / "simulated_batch_ingest_report.json"

        sweep_out = run_sweep_pipeline(
            matrix,
            results_path=sim_sweep,
            calibration_path=sim_cal,
            executor=simulate_single_run_local,
            resume=False,
            is_live=False,
        )
        ingest_out = run_batch_ingest(
            sim_sweep,
            overlay_path=sim_overlay,
            audit_log_path=sim_audit,
            report_path=sim_report,
            allow_simulated=True,
        )
        _, consolidated_summary = consolidate_verified_kb_assets(
            WORKSPACE_ROOT,
            live_overlay_path=sim_overlay,
        )

    out = {
        "mode": "simulate_e2e",
        "is_live_server_result": False,
        "simulation_marker": "SIMULATED_DRY_RUN_SMOKE_ONLY",
        "pd05_completed_runs": sweep_out["results"]["completed_runs"],
        "pd05_calibrated_fsr": sweep_out["calibration"]["metrics"]["false_stop_rate"],
        "pd06_admitted_count": ingest_out["admitted_count"],
        "pd06_rejected_count": ingest_out["rejected_count"],
        "pd06_76q_zero_regression": ingest_out["pd03_76query_regression"]["zero_regression_passed"],
        "pd08_consolidated_total": consolidated_summary["total_verified_active_entries"],
        "pd08_remaining_gap": consolidated_summary["remaining_gap_to_m4_target"],
        "pd08_holdout_leaks": consolidated_summary["holdout_leak_count"],
        "all_simulated_gates_passed": (
            sweep_out["results"]["completed_runs"] == 36
            and ingest_out["admitted_count"] == 36
            and ingest_out["pd03_76query_regression"]["zero_regression_passed"]
            and consolidated_summary["total_verified_active_entries"] >= 120
            and consolidated_summary["remaining_gap_to_m4_target"] == 0
            and consolidated_summary["holdout_leak_count"] == 0
        ),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    if not out["all_simulated_gates_passed"]:
        raise SystemExit("Simulated E2E unlock verification FAILED.")
    return out


def run_live_execute(host: str, *, skip_e4: bool = False) -> None:
    gates = check_remote_safety_gates(host=host)
    print("Remote safety gates:", json.dumps(gates, ensure_ascii=False))
    if not gates.get("allowed"):
        print("REFUSED LIVE EXECUTION:", gates.get("blocked_reasons"))
        raise SystemExit(2)

    py = sys.executable
    if not skip_e4:
        _run_step([py, "-B", "scripts/run_e4.py", "--run-l2"], WORKSPACE_ROOT / "EDA-PD-01", "1/5 EDA-PD-01 E4-L2 Native DEF Roundtrip")
    _run_step(
        [py, "-B", "src/sweep_runner.py", "--execute", "--resume", "--host", host],
        WORKSPACE_ROOT / "EDA-PD-05",
        "2/5 EDA-PD-05 36-Run Server Sweep & Live Early-Stop Calibration",
    )
    _run_step(
        [py, "-B", "src/batch_ingest.py", "--input", str(WORKSPACE_ROOT / "EDA-PD-05/reports/sweep_results_live.json")],
        WORKSPACE_ROOT / "EDA-PD-06",
        "3/5 EDA-PD-06 8-Gate Batch KB Promotion (>= 120 entries)",
    )
    _run_step([py, "-B", "scripts/run_all.py"], WORKSPACE_ROOT / "EDA-PD-07", "4/5 EDA-PD-07 Refresh Holdout Freeze Hash & Audit")
    _run_step([py, "-B", "scripts/run_all.py"], WORKSPACE_ROOT / "EDA-PD-08", "5/5 EDA-PD-08 Refresh Midterm Asset Bundle")
    print("\nALL LIVE UNLOCK PIPELINE STEPS COMPLETED.")


def main() -> None:
    ap = argparse.ArgumentParser(description="SRTP-EDA Unified Unlock Pipeline (PD-01 -> PD-05 -> PD-06 -> PD-07 -> PD-08)")
    ap.add_argument("--check-only", action="store_true", help="Read-only server gate & local readiness check")
    ap.add_argument("--preflight-verify", action="store_true", help="Zero-write SSH audit of E4-L2 + all 36 PD-05 inputs/configs/Tcl/iEDA")
    ap.add_argument("--simulate-e2e", action="store_true", help="Pure-local simulated 36-run E2E check (86 -> 122/120)")
    ap.add_argument("--execute", action="store_true", help="Execute full live server unlock sequence")
    ap.add_argument("--wait-and-execute", action="store_true", help="Poll server gates until clear, then execute live pipeline")
    ap.add_argument("--poll-interval", type=int, default=120, help="Seconds between gate polls for --wait-and-execute")
    ap.add_argument("--max-wait-minutes", type=int, default=360, help="Maximum minutes to wait for --wait-and-execute")
    ap.add_argument("--skip-e4", action="store_true", help="Skip EDA-PD-01 E4-L2 during --execute")
    ap.add_argument("--host", type=str, default="office")
    args = ap.parse_args()

    if args.simulate_e2e:
        run_simulated_e2e()
    elif args.preflight_verify:
        run_preflight_verify(args.host)
    elif args.wait_and_execute:
        run_wait_and_execute(
            args.host,
            skip_e4=args.skip_e4,
            poll_interval_s=args.poll_interval,
            max_wait_minutes=args.max_wait_minutes,
        )
    elif args.execute:
        run_live_execute(args.host, skip_e4=args.skip_e4)
    else:
        run_check_only(args.host)


if __name__ == "__main__":
    main()
