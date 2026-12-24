"""One-command reproducible runner for EDA-PD-08:
  1. Audit all upstream modules (EDA-PD-01 ~ EDA-PD-07) & package consolidated KB + midterm manifest
  2. Run live 4-scene workbench demo -> reports/workbench_demo_transcript.json + reports/midterm_workbench_showcase.html
  3. Run full unittest suite (tests/test_pd08_midterm_bundle.py)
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
    "schemas/midterm_asset_manifest_v1.schema.json",
    "data/kb_expansion_m4_static_v1.json",
    "data/kb_expansion_m4_source_registry.json",
    "data/kb_assets_consolidated_v1.json",
    "data/midterm_asset_manifest_v1.json",
    "docs/EDA-PD-08_专利交底书初稿_证据门控双层Reflexion版图规划系统.md",
    "docs/EDA-PD-08_专利交底书初稿_证据门控双层Reflexion版图规划系统.docx",
    "docs/EDA-PD-08_中期答辩PPT大纲与演示台词.md",
    "docs/EDA-PD-08_中期答辩演示文稿_物理设计与知识库.pptx",
    "docs/figures/fig1_architecture.png",
    "docs/figures/fig2_macro_ratio_baselines.png",
    "docs/figures/fig3_kb_retrieval_and_composition.png",
    "docs/figures/fig4_pd05_overflow_and_halo.png",
    "docs/figures/fig5_reflexion_8gates.png",
    "docs/figures/fig6_holdout_and_arms.png",
    "src/__init__.py",
    "src/kb_m4_expansion.py",
    "src/asset_packager.py",
    "src/showcase_renderer.py",
    "src/workbench_demo.py",
    "src/export_office_docs.py",
    "scripts/run_all.py",
    "tests/test_pd08_midterm_bundle.py",
    "reports/kb_m4_regression_eval_v1.json",
    "reports/workbench_demo_transcript.json",
    "reports/midterm_workbench_showcase.html",
    "reports/EDA-PD-08_中期实验总报告_物理设计与知识库.md",
    "reports/EDA-PD-08_验收记录.md",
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
    run_step([py, "src/kb_m4_expansion.py"], "1/5 Validate & Evaluate M4 Static KB Expansion (+36)")
    run_step([py, "src/asset_packager.py"], "2/5 Upstream Audit & Midterm Asset Packaging (122/120)")
    run_step([py, "src/workbench_demo.py"], "3/5 Live 4-Scene Workbench Demo & Offline HTML Showcase")
    run_step([py, "src/export_office_docs.py"], "4/5 Export 12-Slide Defense .pptx with 6 Embedded Figures (stdlib)")
    run_step([py, "-m", "unittest", "discover", "-s", "tests", "-v"], "5/5 Run Unit Tests")
    write_checksums()
    print("\nALL EDA-PD-08 CHECKS PASSED.")


if __name__ == "__main__":
    main()
