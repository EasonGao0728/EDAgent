"""One-command reproducible runner for EDA-PD-03:
  1. Rebuild & validate 48-entry KB v1 + source_registry.json
  2. Run 76-query benchmark + EDA-PD-02 baseline ablation -> eval/eval_results_v1.json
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
    "data/bilingual_aliases.json",
    "data/knowledge_base_v1.json",
    "data/quarantine_unverified_samples.json",
    "data/source_registry.json",
    "eval/benchmark_v1.json",
    "eval/eval_results_v1.json",
    "src/kb_validator.py",
    "src/pd03_retriever.py",
    "src/eval_runner.py",
    "scripts/build_kb_v1.py",
    "scripts/run_all.py",
    "tests/test_pd03_kb_and_retrieval.py",
    "reports/EDA-PD-03_知识库构建与检索评测报告.md",
    "reports/EDA-PD-03_验收记录.md",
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
    run_step([py, "scripts/build_kb_v1.py"], "1/3 Build & Validate KB v1")
    run_step([py, "src/eval_runner.py"], "2/3 Run 76-Query Evaluation & Ablation")
    run_step([py, "-m", "unittest", "discover", "-s", "tests", "-v"], "3/3 Run Unit Tests")
    write_checksums()
    print("\nALL EDA-PD-03 CHECKS PASSED.")


if __name__ == "__main__":
    main()
