"""Safety-gated sweep runner for EDA-PD-05 (defaults to --dry-run; refuses server execution if disk < 20 GB)."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def check_remote_safety_gates(host: str = "office", *, min_disk_gb: int = 20, max_pd01_mb: int = 450) -> dict[str, Any]:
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


def main() -> None:
    ap = argparse.ArgumentParser(description="EDA-PD-05 safety-gated parameter sweep runner")
    ap.add_argument("--execute", action="store_true", help="Attempt real server runs (strictly blocked if disk < 20 GB or active iEDA procs > 0)")
    ap.add_argument("--check-gates", action="store_true", help="Run read-only SSH safety gate check")
    args = ap.parse_args()

    matrix = json.loads((ROOT / "data/sweep_matrix_v1.json").read_text(encoding="utf-8"))
    pass_n = sum(1 for r in matrix["runs"] if r["pd04_precheck_status"] == "PASS")
    conf_n = sum(1 for r in matrix["runs"] if r["pd04_precheck_status"] != "PASS")
    print(f"Loaded {matrix['run_count']} sweep runs (PD-04 precheck PASS={pass_n}, CONFLICT/FLAGGED={conf_n})")

    if args.check_gates or args.execute:
        gates = check_remote_safety_gates()
        print("Remote safety gates:", json.dumps(gates, ensure_ascii=False))
        if args.execute and not gates["allowed"]:
            print("REFUSED TO EXECUTE: server safety gate blocked ->", gates["blocked_reasons"])
            raise SystemExit(2)
        if args.execute:
            print("Safety gates OPEN. Ready to dispatch bwrap-isolated sweeps into ~/pd01/sweep/ (cleanup_large_artifacts=true).")
    else:
        print("Dry-run complete (0 server writes). Re-run with --check-gates or --execute once disk >= 20 GB.")


if __name__ == "__main__":
    main()
