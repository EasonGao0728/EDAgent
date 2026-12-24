"""One-command reproducible runner for EDA-PD-04:
  1. Build & validate data/modelspec_rules_v1.json (19 rules)
  2. Run 4-track iEDA & EDAgent cross-checker consistency suite -> reports/ieda_consistency_report.json
  3. Run full unittest suite
  4. Write deterministic reports/SHA256SUMS.txt
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CHECKSUM_TARGETS = [
    "README.md",
    "docs/EDA-PD-04_ModelSpec规则库_v1.md",
    "data/modelspec_rules_v1.json",
    "schemas/modelspec_rules_catalog.schema.json",
    "schemas/modelspec_instance_v1.schema.json",
    "schemas/layout_state_v1.schema.json",
    "schemas/modelspec_check_result.schema.json",
    "examples/tinyram_modelspec_valid.json",
    "examples/tinyram_layout_state.json",
    "examples/l0_toy_modelspec_valid.json",
    "examples/conflict_cases.json",
    "src/__init__.py",
    "src/schema_validator.py",
    "src/rule_registry.py",
    "src/def_adapter.py",
    "src/geometry_checker.py",
    "src/ieda_consistency.py",
    "scripts/build_rules_v1.py",
    "scripts/run_all.py",
    "tests/test_pd04_modelspec_and_checker.py",
    "reports/ieda_consistency_report.json",
    "reports/EDA-PD-04_规则库与检查器验收报告.md",
    "reports/EDA-PD-04_验收记录.md",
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
    run_step([py, "scripts/build_rules_v1.py"], "1/3 Build & Validate Rules Catalog v1")
    run_step([py, "src/ieda_consistency.py"], "2/3 Run iEDA Consistency Suite")
    run_step([py, "-m", "unittest", "discover", "-s", "tests", "-v"], "3/3 Run Unit Tests")
    write_checksums()
    print("\nALL EDA-PD-04 CHECKS PASSED.")


if __name__ == "__main__":
    main()
