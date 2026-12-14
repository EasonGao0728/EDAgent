"""One-command reproducible runner & SHA-256 manifest generator for EDA-PD-02."""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CHECKSUM_TARGETS = [
    "README.md",
    "docs/EDA-PD-02_接口约定_v1.md",
    "schemas/knowledge_entry.schema.json",
    "schemas/retrieval_api.schema.json",
    "schemas/model_spec_template.schema.json",
    "examples/knowledge_entries_valid.json",
    "examples/knowledge_entries_invalid.json",
    "examples/retrieval_examples.json",
    "examples/model_spec_examples.json",
    "src/pd02_contracts.py",
    "tests/test_pd02_contracts.py",
    "scripts/run_all.py",
    "reports/EDA-PD-02_验收与联调确认清单.md",
]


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
    proc = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=str(ROOT))
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)
    write_checksums()
    print("\nALL EDA-PD-02 CHECKS PASSED.")


if __name__ == "__main__":
    main()
