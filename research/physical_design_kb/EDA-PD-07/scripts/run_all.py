"""One-command reproducible runner for EDA-PD-07:
  1. Audit live PD-01~PD-06 artifacts & generate data/holdout_freeze_manifest_v1.json + reports/isolation_audit_report_v1.json
  2. Build & validate data/ablation_protocol_v1.json
  3. Generate SIMULATED_DRY_RUN_SMOKE_ONLY records & run metrics_aggregator -> reports/smoke_ablation_summary_v1.json
  4. Run full unittest suite (tests/test_pd07_ablation_and_isolation.py)
  5. Write deterministic reports/SHA256SUMS.txt
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CHECKSUM_TARGETS = [
    "README.md",
    "docs/EDA-PD-07_留出集三组消融实验协议_v1.md",
    "schemas/holdout_freeze_manifest_v1.schema.json",
    "schemas/ablation_protocol_v1.schema.json",
    "schemas/ablation_run_record_v1.schema.json",
    "schemas/ablation_summary_report_v1.schema.json",
    "data/holdout_freeze_manifest_v1.json",
    "data/ablation_protocol_v1.json",
    "data/smoke_ablation_records_v1.json",
    "src/__init__.py",
    "src/schema_check.py",
    "src/holdout_isolation.py",
    "src/ablation_protocol.py",
    "src/edagent_adapter.py",
    "src/metrics_aggregator.py",
    "src/ablation_runner.py",
    "src/holdout_remote_worker.py",
    "src/live_ablation_driver.py",
    "src/deterministic_holdout_ablation.py",
    "src/sync_detached_holdout.py",
    "scripts/run_all.py",
    "tests/test_pd07_ablation_and_isolation.py",
    "tests/test_live_ablation_driver.py",
    "tests/test_deterministic_holdout_ablation.py",
    "reports/holdout_preflight_live_2026-12-24.json",
    "reports/live_deterministic_holdout_v1.json",
    "reports/EDA-PD-07_零LLM真机留出集对照与ES03b泛化验证报告.md",
    "reports/isolation_audit_report_v1.json",
    "reports/smoke_ablation_summary_v1.json",
    "reports/EDA-PD-07_留出集消融协议与统计脚手架验收报告.md",
    "reports/EDA-PD-07_验收记录.md",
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
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            lines.append(f"{h}  {rel}")
    out = ROOT / "reports/SHA256SUMS.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n>>> [SHA256SUMS] wrote {len(lines)} entries -> {out}")


def main() -> None:
    py = sys.executable
    run_step([py, "src/holdout_isolation.py"], "1/4 Holdout Isolation Audit & Freeze Manifest")
    run_step([py, "src/ablation_protocol.py"], "2/4 Build & Validate Ablation Protocol")
    run_step([py, "src/metrics_aggregator.py"], "3/4 Run Smoke Aggregation & Paired Statistics")
    run_step([py, "-m", "unittest", "discover", "-s", "tests", "-v"], "4/4 Run Unit Tests")
    write_checksums()
    print("\nALL EDA-PD-07 CHECKS PASSED.")


if __name__ == "__main__":
    main()
