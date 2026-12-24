"""One-command reproducible runner for EDA-PD-06:
  1. Run end-to-end Dual-Layer Reflexion Closed-Loop Demo -> reports/closed_loop_demo_report.json
  2. Run full unittest suite
  3. Write deterministic reports/SHA256SUMS.txt
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CHECKSUM_TARGETS = [
    "README.md",
    "docs/EDA-PD-06_双层Reflexion架构与准入协议_v1.md",
    "schemas/short_term_reflection.schema.json",
    "schemas/failure_rework_record.schema.json",
    "schemas/promotion_decision.schema.json",
    "src/__init__.py",
    "src/short_term_memory.py",
    "src/rework_protocol.py",
    "src/promotion_gate.py",
    "src/long_term_store.py",
    "src/closed_loop_demo.py",
    "src/batch_ingest.py",
    "scripts/run_all.py",
    "tests/test_pd06_dual_reflexion.py",
    "reports/rework_l1_pass_receipt.json",
    "reports/demo_overlay_kb.json",
    "reports/closed_loop_demo_report.json",
    "reports/live_overlay_kb.json",
    "reports/live_batch_ingest_report.json",
    "reports/live_promotion_audit_log.jsonl",
    "reports/EDA-PD-06_双层Reflexion实现与闭环验收报告.md",
    "reports/EDA-PD-06_验收记录.md",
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
    run_step([py, "src/closed_loop_demo.py"], "1/2 Run Dual-Layer Reflexion Closed-Loop Demo")
    run_step([py, "-m", "unittest", "discover", "-s", "tests", "-v"], "2/2 Run Unit Tests")
    write_checksums()
    print("\nALL EDA-PD-06 CHECKS PASSED.")


if __name__ == "__main__":
    main()
