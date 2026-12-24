"""One-command reproducible runner for EDA-PD-05 offline scaffold & early-stop calibration."""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CHECKSUM_TARGETS = [
    "README.md",
    "docs/EDA-PD-05_参数扫描方案与早停判据_v1.md",
    "schemas/sweep_matrix_v1.schema.json",
    "schemas/early_stop_calibration_v1.schema.json",
    "data/sweep_matrix_v1.json",
    "src/__init__.py",
    "src/sweep_matrix.py",
    "src/early_stop_calibrator.py",
    "src/sweep_remote_worker.py",
    "src/sweep_runner.py",
    "src/early_stop_v2.py",
    "scripts/run_all.py",
    "tests/test_pd05_sweep_and_early_stop.py",
    "tests/test_es03b_v2.py",
    "data/sweep_overflow_live.json",
    "reports/early_stop_calibration_v1.json",
    "reports/early_stop_calibration_live.json",
    "reports/early_stop_calibration_v2_es03b.json",
    "reports/sweep_results_live.json",
    "reports/EDA-PD-05_离线扫描与早停标定脚手架报告.md",
    "reports/EDA-PD-05_真机扫描与早停再标定报告.md",
    "reports/EDA-PD-05_ES03b早停判据v2独立验证报告.md",
]


def run_step(cmd: list[str], title: str) -> None:
    print(f"\n>>> [{title}] {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(ROOT))
    if proc.returncode != 0:
        raise SystemExit(f"Step failed ({proc.returncode}): {title}")


def write_checksums() -> None:
    lines: list[str] = []
    for rel in CHECKSUM_TARGETS:
        p = ROOT / rel
        if p.is_file():
            lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {rel}")
    out = ROOT / "reports/SHA256SUMS.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n>>> [SHA256SUMS] wrote {len(lines)} entries -> {out}")


def main() -> None:
    py = sys.executable
    run_step([py, "src/sweep_matrix.py"], "1/5 Build & PD-04 Precheck 36-Run Sweep Matrix")
    run_step([py, "src/early_stop_calibrator.py"], "2/5 Run Historical PD-01 Early-Stop Calibration")
    run_step([py, "src/sweep_runner.py"], "3/5 Dry-Run Safety-Gated Sweep Runner")
    run_step([py, "src/early_stop_v2.py"], "4/5 Validate Candidate Early-Stop ES-03b (v2)")
    run_step([py, "-m", "unittest", "discover", "-s", "tests", "-v"], "5/5 Run Unit Tests")
    write_checksums()
    print("\nALL EDA-PD-05 CHECKS PASSED.")


if __name__ == "__main__":
    main()
