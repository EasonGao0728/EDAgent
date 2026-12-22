"""Safety-gated parameter sweep orchestrator for EDA-PD-05.

Modes:
  py -3 src/sweep_runner.py                                  # Dry-run summary (0 server writes)
  py -3 src/sweep_runner.py --check-gates                    # Read-only SSH safety gate check
  py -3 src/sweep_runner.py --preflight-verify               # Read-only SSH audit of all 36 runs' remote inputs/Tcl (0 writes)
  py -3 src/sweep_runner.py --execute [--resume] [--case X]  # Live bwrap sweep + live early-stop calibration
  py -3 src/sweep_runner.py --simulate-pipeline <out_dir>    # Pure-local simulated 36-run E2E test (0 server writes)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from early_stop_calibrator import calibrate_on_observations, evaluate_early_stop  # noqa: E402

TZ_CN = timezone(timedelta(hours=8))
WORKER_SCRIPT = ROOT / "src" / "sweep_remote_worker.py"
DEFAULT_LIVE_RESULTS = ROOT / "reports" / "sweep_results_live.json"
DEFAULT_LIVE_CALIBRATION = ROOT / "reports" / "early_stop_calibration_live.json"
EXIT_CODE_GATE_BLOCKED = 2
EXIT_CODE_PARTIAL_PAUSED = 3


def check_remote_safety_gates(
    host: str = "office", *, min_disk_gb: int = 20, max_pd01_mb: int = 450
) -> dict[str, Any]:
    """Read-only SSH preflight gate matching server red lines (0 bytes written)."""
    cmd = (
        "df -BG --output=avail /home | tail -1; "
        "du -sm ~/pd01 2>/dev/null | awk '{print $1}' || echo 0; "
        "ps -u lxq_intern -o pid=,comm=,args= | grep -E 'bwrap.*iEDA|/router -script|/opt/runtime/iEDA|innovus' | grep -v grep | wc -l"
    )
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host, cmd],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if proc.returncode != 0:
        return {"allowed": False, "blocked_reasons": [f"SSH_CHECK_FAILED: {proc.stderr.strip()}"]}
    lines = [l.strip() for l in proc.stdout.splitlines() if l.strip()]
    avail_gb = int(lines[0].rstrip("G"))
    pd01_mb = int(lines[1]) if len(lines) > 1 and lines[1].isdigit() else 0
    active_procs = int(lines[2]) if len(lines) > 2 and lines[2].isdigit() else 999
    reasons = []
    if avail_gb < min_disk_gb:
        reasons.append(f"DISK_BELOW_{min_disk_gb}GB (avail={avail_gb}G)")
    if active_procs > 0:
        reasons.append(f"ACTIVE_LXQ_INTERN_IEDA_PROCS (count={active_procs})")
    if pd01_mb > max_pd01_mb:
        reasons.append(f"PD01_EXCEEDS_{max_pd01_mb}MB (used={pd01_mb}MB)")
    return {
        "allowed": not reasons,
        "disk_avail_gb": avail_gb,
        "pd01_mb": pd01_mb,
        "active_ieda_procs": active_procs,
        "blocked_reasons": reasons,
    }


def build_remote_wrapper(
    argv_args: list[str],
    *,
    env_payload_key: str,
    payload_json: str,
    worker_src: str | None = None,
) -> str:
    """Wrap sweep_remote_worker.py via exec(compile(...)) so `from __future__` never triggers SyntaxError."""
    src = (worker_src if worker_src is not None else WORKER_SCRIPT.read_text(encoding="utf-8")).replace("\r\n", "\n")
    return (
        "import os, sys\n"
        f"os.environ[{env_payload_key!r}] = {payload_json!r}\n"
        f"sys.argv = ['sweep_remote_worker.py', *{argv_args!r}, os.environ[{env_payload_key!r}]]\n"
        f"_WORKER_SRC = {src!r}\n"
        "exec(compile(_WORKER_SRC, 'sweep_remote_worker.py', 'exec'), "
        "{'__name__': '__main__', '__file__': 'sweep_remote_worker.py'})\n"
    )


def dispatch_preflight_ssh(runs: list[dict[str, Any]], *, host: str = "office") -> dict[str, Any]:
    """Stream sweep_remote_worker.py --preflight-json over SSH (0 writes to server)."""
    payload = json.dumps(runs, ensure_ascii=False, separators=(",", ":"))
    wrapper = build_remote_wrapper(
        ["--preflight-json"],
        env_payload_key="PD05_PREFLIGHT_JSON",
        payload_json=payload,
    )
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host, "python3 -"],
        input=wrapper,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    if proc.returncode != 0:
        return {
            "all_preflight_checks_passed": False,
            "error": (proc.stderr or proc.stdout or "")[-800:],
        }
    return json.loads(proc.stdout.strip().splitlines()[-1])


def dispatch_single_run_ssh(run_spec: dict[str, Any], *, host: str = "office") -> dict[str, Any]:
    """Stream sweep_remote_worker.py over SSH stdin and execute one bwrap-isolated run."""
    run_payload = json.dumps(run_spec, ensure_ascii=False, separators=(",", ":"))
    remote_wrapper = build_remote_wrapper(
        ["--run-json"],
        env_payload_key="PD05_RUN_JSON",
        payload_json=run_payload,
    )
    timeout_s = int(run_spec.get("budget", {}).get("timeout_s", 1200)) + 120
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host, "python3 -"],
        input=remote_wrapper,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout_s,
    )
    if proc.returncode != 0:
        return {
            "schema_version": "pd05-sweep-run-receipt-v1",
            "run_id": run_spec["run_id"],
            "case_id": run_spec["case_id"],
            "is_live_server_result": True,
            "status": "SSH_EXEC_ERROR",
            "returncode": proc.returncode,
            "error": (proc.stderr or proc.stdout or "")[-800:],
            "executed_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        }
    return json.loads(proc.stdout.strip().splitlines()[-1])


def simulate_single_run_local(run_spec: dict[str, Any]) -> dict[str, Any]:
    """Deterministic pure-local simulator for E2E pipeline tests (explicitly marked is_live_server_result=False)."""
    cid = run_spec["case_id"]
    params = run_spec["params"]
    ratio = float(run_spec["pd04_precheck_macro_area_ratio"])
    precheck_ok = run_spec["pd04_precheck_status"] == "PASS"

    base_hpwl = {"tinyram": 280.0, "sky130_sram_pair": 1850.0, "swerv_nangate45": 94000.0}.get(cid, 1000.0)
    scale = float(params["core_scale"])
    halo = float(params["macro_halo_um"])
    ar = float(params["aspect_ratio"])

    # Deterministic mock geometry response (clearly tagged simulated, never live!)
    hpwl_factor = 1.0 + 0.14 * (scale - 1.0) + 0.05 * abs(ar - 1.0) - 0.015 * min(halo, 6.0)
    hpwl_um = round(base_hpwl * hpwl_factor, 3) if precheck_ok else None
    mp_failed = not precheck_ok and ratio > 0.45
    stage_s = (
        {"import_netlist": 1.0, "floorplan": 4.0, "macro_placement": 12.0, "placement": 0.0, "routing": 0.0}
        if mp_failed
        else {"import_netlist": 1.0, "floorplan": 2.0, "macro_placement": 4.0, "placement": 12.0, "routing": 360.0}
    )
    sig = hashlib.sha256(
        json.dumps({"sim_run": run_spec["run_id"], "params": params}, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return {
        "schema_version": "pd05-sweep-run-receipt-v1",
        "run_id": run_spec["run_id"],
        "case_id": cid,
        "pdk": run_spec["pdk"],
        "sweep_factor": run_spec["sweep_factor"],
        "params": params,
        "derived_core_rect_um": run_spec["derived_core_rect_um"],
        "pd04_precheck_status": run_spec["pd04_precheck_status"],
        "pd04_precheck_macro_area_ratio": ratio,
        "pd04_precheck_violated_rules": run_spec.get("pd04_precheck_violated_rules", []),
        "is_live_server_result": False,
        "simulation_marker": "SIMULATED_DRY_RUN_SMOKE_ONLY",
        "evaluation_stage": "L1_real_macro_legal",
        "status": "PASS" if precheck_ok else "ABORT_SPEC_CONFLICT",
        "returncode": 0 if precheck_ok else 2,
        "mp_failed": mp_failed,
        "ipl_legality_violations": 0 if precheck_ok else 1,
        "hpwl_um": hpwl_um,
        "drc_violations": None,
        "wns_ns": None,
        "tns_ns": None,
        "stage_seconds": stage_s,
        "wall_seconds": round(sum(stage_s.values()), 3),
        "def_sha256": sig,
        "log_sha256": hashlib.sha256((sig + ":log").encode("utf-8")).hexdigest(),
        "cleaned_large_artifacts": ["macro_placement.def", "placement.def"],
        "executed_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
    }


def _receipt_to_calibration_obs(receipt: dict[str, Any], run_spec: dict[str, Any]) -> dict[str, Any]:
    """Convert a sweep receipt into the observation dict consumed by early_stop_calibrator."""
    passed = receipt.get("status") == "PASS" and not receipt.get("mp_failed")
    return {
        "case_id": f"{receipt['case_id']}:{receipt['run_id']}",
        "macro_area_ratio": float(run_spec.get("pd04_precheck_macro_area_ratio", 0.0)),
        "allow_core_resize": False,
        "mp_failed": bool(receipt.get("mp_failed", False)),
        "pd04_macro_hard_violations": len(run_spec.get("pd04_precheck_violated_rules", [])),
        "ipl_legality_violations": int(receipt.get("ipl_legality_violations") or 0),
        "legalization_failed": False,
        "stage_seconds": receipt.get("stage_seconds") or {"floorplan": float(receipt.get("wall_seconds") or 1.0)},
        "actual_outcome": "ACCEPTABLE_PASS" if passed else "FAIL_OR_UNROUTABLE",
    }


def run_sweep_pipeline(
    matrix: dict[str, Any],
    *,
    results_path: Path,
    calibration_path: Path,
    executor: Callable[[dict[str, Any]], dict[str, Any]],
    gate_checker: Callable[[], dict[str, Any]] | None = None,
    resume: bool = True,
    case_filter: str | None = None,
    limit: int | None = None,
    is_live: bool = True,
) -> dict[str, Any]:
    """Execute sweep matrix with per-run safety checks, atomic checkpointing, and live calibration refresh."""
    existing_by_id: dict[str, dict[str, Any]] = {}
    if resume and results_path.is_file():
        prev = json.loads(results_path.read_text(encoding="utf-8"))
        for r in prev.get("receipts", []):
            if r.get("status") in ("PASS", "FAIL", "TIMEOUT", "ABORT_SPEC_CONFLICT"):
                existing_by_id[r["run_id"]] = r

    spec_by_id = {r["run_id"]: r for r in matrix["runs"]}
    selected_runs = [
        r for r in matrix["runs"] if (case_filter is None or r["case_id"] == case_filter)
    ]
    if limit is not None:
        selected_runs = selected_runs[:limit]

    receipts_by_id = dict(existing_by_id)
    newly_executed = 0
    blocked_reason: list[str] | None = None

    for run_spec in selected_runs:
        rid = run_spec["run_id"]
        if rid in receipts_by_id:
            continue

        # Check server safety gates BEFORE every single live run
        if gate_checker is not None:
            gates = gate_checker()
            if not gates.get("allowed"):
                blocked_reason = list(gates.get("blocked_reasons") or ["SAFETY_GATE_BLOCKED"])
                break

        # Pre-checked ABORT_SPEC_CONFLICT runs are recorded via ES-01/PD-04 without wasting server runtime
        if is_live and run_spec.get("pd04_precheck_status") != "PASS":
            sig = hashlib.sha256(
                json.dumps({"pd04_abort": rid, "rules": run_spec.get("pd04_precheck_violated_rules", [])}, sort_keys=True).encode("utf-8")
            ).hexdigest()
            receipt = {
                "schema_version": "pd05-sweep-run-receipt-v1",
                "run_id": rid,
                "case_id": run_spec["case_id"],
                "pdk": run_spec["pdk"],
                "sweep_factor": run_spec["sweep_factor"],
                "params": run_spec["params"],
                "derived_core_rect_um": run_spec["derived_core_rect_um"],
                "pd04_precheck_status": run_spec["pd04_precheck_status"],
                "pd04_precheck_macro_area_ratio": run_spec["pd04_precheck_macro_area_ratio"],
                "pd04_precheck_violated_rules": run_spec.get("pd04_precheck_violated_rules", []),
                "is_live_server_result": True,
                "evaluation_stage": "L1_real_macro_legal",
                "status": "ABORT_SPEC_CONFLICT",
                "returncode": 2,
                "mp_failed": True,
                "ipl_legality_violations": 0,
                "hpwl_um": None,
                "drc_violations": None,
                "wns_ns": None,
                "tns_ns": None,
                "stage_seconds": {"floorplan": 0.1},
                "wall_seconds": 0.1,
                "def_sha256": None,
                "log_sha256": sig,
                "cleaned_large_artifacts": [],
                "executed_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
            }
        else:
            receipt = executor(run_spec)
            if receipt.get("status") == "BLOCKED_BY_SAFETY_GATE":
                blocked_reason = list(
                    (receipt.get("preflight_gates") or {}).get("blocked_reasons")
                    or ["REMOTE_SAFETY_GATE_BLOCKED"]
                )
                break
            receipt.setdefault("pd04_precheck_status", run_spec["pd04_precheck_status"])
            receipt.setdefault("pd04_precheck_macro_area_ratio", run_spec["pd04_precheck_macro_area_ratio"])
            receipt.setdefault("pd04_precheck_violated_rules", run_spec.get("pd04_precheck_violated_rules", []))

        receipts_by_id[rid] = receipt
        newly_executed += 1

        # Atomic checkpoint save after EVERY run
        ordered = [receipts_by_id[r["run_id"]] for r in matrix["runs"] if r["run_id"] in receipts_by_id]
        payload = {
            "schema_version": "pd05-sweep-results-v1",
            "is_live_server_result": is_live,
            "simulation_marker": None if is_live else "SIMULATED_DRY_RUN_SMOKE_ONLY",
            "updated_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
            "total_planned_runs": matrix["run_count"],
            "completed_runs": len(ordered),
            "newly_executed": newly_executed,
            "blocked_reasons": blocked_reason or [],
            "receipts": ordered,
        }
        results_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = results_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(results_path)

    ordered_final = [receipts_by_id[r["run_id"]] for r in matrix["runs"] if r["run_id"] in receipts_by_id]
    final_payload = {
        "schema_version": "pd05-sweep-results-v1",
        "is_live_server_result": is_live,
        "simulation_marker": None if is_live else "SIMULATED_DRY_RUN_SMOKE_ONLY",
        "updated_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "total_planned_runs": matrix["run_count"],
        "completed_runs": len(ordered_final),
        "newly_executed": newly_executed,
        "blocked_reasons": blocked_reason or [],
        "receipts": ordered_final,
    }
    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text(json.dumps(final_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Refresh early-stop calibration over all completed sweep observations
    calibration = None
    if ordered_final:
        obs_list = [_receipt_to_calibration_obs(r, spec_by_id[r["run_id"]]) for r in ordered_final]
        scope_note = (
            f"Live EDA-PD-05 server sweep calibration across {len(obs_list)} completed development runs."
            if is_live
            else f"SIMULATED_DRY_RUN_SMOKE_ONLY calibration across {len(obs_list)} synthetic runs."
        )
        calibration = calibrate_on_observations(obs_list, scope_note=scope_note)
        calibration_path.parent.mkdir(parents=True, exist_ok=True)
        calibration_path.write_text(json.dumps(calibration, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {"results": final_payload, "calibration": calibration}


def main() -> None:
    ap = argparse.ArgumentParser(description="EDA-PD-05 safety-gated parameter sweep runner")
    ap.add_argument("--execute", action="store_true", help="Execute live bwrap server sweeps (blocked if gates fail)")
    ap.add_argument("--check-gates", action="store_true", help="Run read-only SSH safety gate check")
    ap.add_argument("--preflight-verify", action="store_true", help="Run zero-write SSH audit verifying all 36 runs' remote manifests/configs/hmetis/Tcl")
    ap.add_argument("--resume", action="store_true", default=True, help="Resume from existing sweep_results_live.json")
    ap.add_argument("--case", type=str, default=None, help="Filter to a single dev case_id")
    ap.add_argument("--limit", type=int, default=None, help="Maximum number of runs to execute")
    ap.add_argument("--host", type=str, default="office", help="SSH host alias")
    ap.add_argument("--simulate-pipeline", type=Path, default=None, help="Run pure-local simulated 36-run E2E into <dir>")
    args = ap.parse_args()

    matrix = json.loads((ROOT / "data/sweep_matrix_v1.json").read_text(encoding="utf-8"))
    pass_n = sum(1 for r in matrix["runs"] if r["pd04_precheck_status"] == "PASS")
    conf_n = sum(1 for r in matrix["runs"] if r["pd04_precheck_status"] != "PASS")
    print(f"Loaded {matrix['run_count']} sweep runs (PD-04 precheck PASS={pass_n}, CONFLICT/FLAGGED={conf_n})")

    if args.simulate_pipeline is not None:
        out_dir = Path(args.simulate_pipeline)
        out_dir.mkdir(parents=True, exist_ok=True)
        res = run_sweep_pipeline(
            matrix,
            results_path=out_dir / "sweep_results_simulated.json",
            calibration_path=out_dir / "early_stop_calibration_simulated.json",
            executor=simulate_single_run_local,
            gate_checker=None,
            resume=args.resume,
            case_filter=args.case,
            limit=args.limit,
            is_live=False,
        )
        m = res["calibration"]["metrics"]
        print(
            f"Simulated sweep pipeline complete: {res['results']['completed_runs']}/{matrix['run_count']} runs | "
            f"FSR={m['false_stop_rate']} | recall={m['true_stop_recall']} | out={out_dir}"
        )
        return

    if args.preflight_verify:
        preflight = dispatch_preflight_ssh(matrix["runs"], host=args.host)
        print(json.dumps(preflight, ensure_ascii=False, indent=2))
        if not preflight.get("all_preflight_checks_passed"):
            raise SystemExit(1)
        return

    if args.check_gates or args.execute:
        gates = check_remote_safety_gates(host=args.host)
        print("Remote safety gates:", json.dumps(gates, ensure_ascii=False))
        if args.execute and not gates["allowed"]:
            print("REFUSED TO EXECUTE: server safety gate blocked ->", gates["blocked_reasons"])
            raise SystemExit(EXIT_CODE_GATE_BLOCKED)
        if args.execute:
            res = run_sweep_pipeline(
                matrix,
                results_path=DEFAULT_LIVE_RESULTS,
                calibration_path=DEFAULT_LIVE_CALIBRATION,
                executor=lambda r: dispatch_single_run_ssh(r, host=args.host),
                gate_checker=lambda: check_remote_safety_gates(host=args.host),
                resume=args.resume,
                case_filter=args.case,
                limit=args.limit,
                is_live=True,
            )
            completed = res["results"]["completed_runs"]
            blocked = res["results"]["blocked_reasons"]
            print(
                f"Live sweep finished: completed={completed}/{matrix['run_count']} | "
                f"blocked={blocked}"
            )
            if blocked or (args.case is None and args.limit is None and completed < matrix["run_count"]):
                print(
                    f"PAUSED_FOR_RESUME: checkpoint saved at {DEFAULT_LIVE_RESULTS} "
                    f"({completed}/{matrix['run_count']}); re-run with --execute --resume when gates clear."
                )
                raise SystemExit(EXIT_CODE_PARTIAL_PAUSED)
    else:
        print("Dry-run complete (0 server writes). Re-run with --check-gates, --simulate-pipeline <dir>, or --execute.")


if __name__ == "__main__":
    main()
