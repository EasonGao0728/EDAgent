"""One-command cross-runtime verification runner for EDA-PD-Bridge.

Runs:
1. Python unittest suite (tests/test_python_bridge.py) with -B (0 .pyc writes)
2. Node.js native test suite (tests/test_node_bridge.mjs)
3. Generates reports/integration_verification_report.json & reports/SHA256SUMS.txt
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from python.bridge_cli import handle_action  # noqa: E402

TZ_CN = timezone(timedelta(hours=8))

CHECKSUM_TARGETS = [
    "README.md",
    "package.json",
    "docs/EDA-PD-Bridge_EDAgent零侵入联调接入指南_v1.md",
    "python/__init__.py",
    "python/paths.py",
    "python/kb_bridge.py",
    "python/modelspec_bridge.py",
    "python/reflexion_bridge.py",
    "python/bridge_cli.py",
    "node/python_rpc.mjs",
    "node/context_manager_bridge.mjs",
    "node/decision_context_bridge.mjs",
    "node/tool_library_bridge.mjs",
    "node/index.mjs",
    "tests/test_python_bridge.py",
    "tests/test_node_bridge.mjs",
    "scripts/run_all.py",
    "reports/EDA-PD-Bridge_验收与联调报告.md",
]


def _run(cmd: list[str], title: str) -> tuple[int, str, str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    print(f"\n>>> [{title}] {' '.join(cmd)}")
    proc = subprocess.run(
        cmd,
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.stderr:
        print(proc.stderr.rstrip())
    return proc.returncode, proc.stdout, proc.stderr


def write_checksums() -> int:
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
    return len(lines)


def main() -> None:
    py = sys.executable
    py_rc, py_out, py_err = _run(
        [py, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
        "1/2 Python Cross-Module Bridge Tests",
    )
    node_rc, node_out, node_err = _run(
        ["node", "--test", "tests/test_node_bridge.mjs"],
        "2/2 Node.js ESM <-> Live EDAgent Bridge Tests",
    )

    health = handle_action("health", {})
    report = {
        "schema_version": "eda-pd-bridge-verification-v1",
        "verified_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "python_executable": Path(py).name,
        "python_tests_passed": py_rc == 0,
        "node_tests_passed": node_rc == 0,
        "all_passed": (py_rc == 0 and node_rc == 0),
        "bridge_health": health,
        "python_summary_tail": (py_err or py_out).strip().splitlines()[-3:],
        "node_summary_tail": [ln for ln in (node_out + "\n" + node_err).splitlines() if ln.strip().startswith("ℹ") or ln.strip().startswith("#")][-8:],
    }
    rep_path = ROOT / "reports/integration_verification_report.json"
    rep_path.parent.mkdir(parents=True, exist_ok=True)
    rep_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    write_checksums()

    if not report["all_passed"]:
        raise SystemExit("EDA-PD-Bridge verification FAILED.")
    print("\nALL EDA-PD-Bridge DUAL-RUNTIME CHECKS PASSED.")


if __name__ == "__main__":
    main()
