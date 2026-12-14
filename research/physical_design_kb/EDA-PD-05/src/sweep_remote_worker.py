#!/usr/bin/env python3
"""Server-side bwrap-isolated iEDA sweep worker for EDA-PD-05.

Designed to be streamed over SSH stdin (0 persistent scripts written to server):
  ssh -o BatchMode=yes office "python3 - --run-json '<json>'" < sweep_remote_worker.py

Hard safety guarantees enforced on the server before EVERY run:
  1. Never modifies /home/lxq_intern/ibench-demo/main-agent-remote-v1 (read-only $SR)
  2. Writes strictly under ~/pd01/sweep/<run_id>/
  3. Refuses execution if /home avail < 20 GB, ~/pd01 > 450 MB, or active iEDA/innovus procs > 0
  4. Deletes large .def/.gds/.v/.spef artifacts immediately after hashing & metric extraction
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
try:
    import resource
except ImportError:  # Windows local test environment
    resource = None  # type: ignore[assignment]
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SR = Path("/home/lxq_intern/ibench-demo/main-agent-remote-v1")
RT = Path("/home/lxq_intern/ibench-demo/portable-runtime-v1")
SWEEP_ROOT = Path.home() / "pd01" / "sweep"
TZ_CN = timezone(timedelta(hours=8))

LARGE_ARTIFACT_SUFFIXES = (".def", ".gds", ".gds2", ".spef", ".v", ".odb", ".idb")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check_server_safety_gates(
    *, min_disk_gb: int = 20, max_pd01_mb: int = 450, max_active_procs: int = 0
) -> dict[str, Any]:
    """Read-only server-side gate check matching EDA-PD-01/05 safety redlines."""
    avail_str = subprocess.check_output(
        ["bash", "-c", "df -BG --output=avail /home | tail -1"], text=True
    ).strip()
    avail_gb = int(re.sub(r"[^0-9]", "", avail_str) or "0")

    pd01_dir = Path.home() / "pd01"
    if pd01_dir.exists():
        pd01_mb = int(
            subprocess.check_output(
                ["bash", "-c", "du -sm ~/pd01 | awk '{print $1}'"], text=True
            ).strip()
            or "0"
        )
    else:
        pd01_mb = 0

    proc_out = subprocess.check_output(
        [
            "bash",
            "-c",
            "ps -u lxq_intern -o pid=,comm=,args= | grep -E 'bwrap.*iEDA|/router -script|/opt/runtime/iEDA|innovus' | grep -v grep || true",
        ],
        text=True,
    ).strip()
    active_lines = [ln.strip() for ln in proc_out.splitlines() if ln.strip()]
    active_count = len(active_lines)

    reasons: list[str] = []
    if avail_gb < min_disk_gb:
        reasons.append(f"DISK_BELOW_{min_disk_gb}GB (avail={avail_gb}G)")
    if pd01_mb > max_pd01_mb:
        reasons.append(f"PD01_EXCEEDS_{max_pd01_mb}MB (used={pd01_mb}MB)")
    if active_count > max_active_procs:
        reasons.append(f"ACTIVE_LXQ_INTERN_IEDA_PROCS (count={active_count})")

    return {
        "allowed": not reasons,
        "disk_avail_gb": avail_gb,
        "pd01_mb": pd01_mb,
        "active_ieda_procs": active_count,
        "blocked_reasons": reasons,
    }


def parse_ipl_summary_report(text: str) -> dict[str, Any]:
    """Parse native iEDA iPL summary_report.txt table."""
    fields = {k.strip(): v.strip() for k, v in re.findall(r"^\|\s*([^|]+)\|\s*([^|]+)\|", text, re.M)}
    check_keys = [
        "Core Range Violated Count",
        "Row/Site Alignment Violated Count",
        "Power Alignment Violated Count",
        "Overlap Violated Count",
    ]
    violations: dict[str, int] = {}
    for k in check_keys:
        if k in fields and fields[k].isdigit():
            violations[k] = int(fields[k])
    total_viol = sum(violations.values()) if violations else None
    hpwl_raw = fields.get("Total HPWL", "")
    hpwl_dbu = int(hpwl_raw) if re.fullmatch(r"\d+", hpwl_raw) else None
    return {
        "hpwl_dbu": hpwl_dbu,
        "violations": violations,
        "total_legality_violations": total_viol,
        "placement_checks_passed": (total_viol == 0) if total_viol is not None else None,
    }


def build_sweep_tcl(
    run_spec: dict[str, Any],
    *,
    lef_mounts: list[str],
    lib_mounts: list[str],
    die_rect_um: list[float],
    core_rect_um: list[float],
    top_module: str,
    run_placement: bool = True,
) -> str:
    """Generate deterministic iEDA Tcl script for floorplan -> iMP -> iPL -> def_save."""
    params = run_spec["params"]
    halo = float(params.get("macro_halo_um", 0.0))
    density = float(params.get("target_density", 0.60))
    dx0, dy0, dx1, dy1 = die_rect_um
    cx0, cy0, cx1, cy1 = core_rect_um

    lines = [
        "if {[catch {",
        "flow_init -config /in/flow_config.json",
        "db_init -config /in/db_default_config.json",
        "tech_lef_init -path /in/tech.lef",
        f"lef_init -path [list {' '.join(lef_mounts)}]",
        f"db_init -lib_path [list {' '.join(lib_mounts)}]",
        f"verilog_init -path /in/netlist.v -top {top_module}",
        "db_init -sdc_path /in/design.sdc",
        f'puts "SWEEP_STAGE_START:floorplan"',
        f"init_floorplan -die_area {{{dx0} {dy0} {dx1} {dy1}}} -core_area {{{cx0} {cy0} {cx1} {cy1}}}",
        f'puts "SWEEP_STAGE_DONE:floorplan"',
        f'puts "SWEEP_STAGE_START:macro_placement"',
        f"placer_init -config /in/pl_config.json",
        f"set SWEEP_HALO_UM {halo:.4f}",
        f"set SWEEP_TARGET_DENSITY {density:.4f}",
        "placer_run_mp",
        "def_save -path /work/macro_placement.def",
        f'puts "SWEEP_STAGE_DONE:macro_placement"',
    ]
    if run_placement:
        lines.extend([
            f'puts "SWEEP_STAGE_START:placement"',
            "placer_run_pl",
            "placer_run_lg",
            "def_save -path /work/placement.def",
            f'puts "SWEEP_STAGE_DONE:placement"',
        ])
    lines.extend([
        'puts "PD05_SWEEP_RUN_OK"',
        "} msg]} {puts stderr $msg; exit 1}",
        "flow_exit",
        "",
    ])
    return "\n".join(lines)


def cleanup_large_artifacts(work_dir: Path) -> list[str]:
    """Delete large DEF/GDS/ODB artifacts immediately after hashing while retaining tiny JSON/log summaries."""
    removed: list[str] = []
    if not work_dir.exists():
        return removed
    for p in sorted(work_dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in LARGE_ARTIFACT_SUFFIXES:
            removed.append(p.name)
            p.unlink(missing_ok=True)
    return removed


def execute_single_run(run_spec: dict[str, Any], *, cleanup: bool = True) -> dict[str, Any]:
    """Execute one bwrap-isolated sweep run under ~/pd01/sweep/<run_id>/."""
    gates = check_server_safety_gates()
    if not gates["allowed"]:
        return {
            "schema_version": "pd05-sweep-run-receipt-v1",
            "run_id": run_spec["run_id"],
            "case_id": run_spec["case_id"],
            "is_live_server_result": True,
            "status": "BLOCKED_BY_SAFETY_GATE",
            "preflight_gates": gates,
            "executed_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        }

    case_id = str(run_spec["case_id"])
    run_id = str(run_spec["run_id"])
    manifest_path = SR / "cases" / "ibench" / case_id / "manifest.json"
    if not manifest_path.is_file():
        return {
            "schema_version": "pd05-sweep-run-receipt-v1",
            "run_id": run_id,
            "case_id": case_id,
            "is_live_server_result": True,
            "status": "INPUT_MANIFEST_MISSING",
            "error": f"Manifest not found: {manifest_path}",
            "executed_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        }

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = manifest.get("files", manifest)
    work = SWEEP_ROOT / run_id
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)

    # Resolve read-only input files relative to $SR
    def _resolve(rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else (SR / p)

    netlist = _resolve(files["verilog"] if "verilog" in files else files["netlist"])
    tech_lef = _resolve(files["tech_lef"])
    sdc = _resolve(files["sdc"])
    cell_lefs = [_resolve(x) for x in files.get("cell_lefs", files.get("lefs", []))]
    libs = [_resolve(x) for x in files.get("libs", files.get("liberties", []))]
    flow_cfg = SR / "configs/flow_config.json"
    db_cfg = SR / "configs/db_default_config.json"
    pl_cfg = SR / "configs/pl_default_config.json"
    if not pl_cfg.is_file():
        pl_cfg = db_cfg

    core_rect = list(run_spec["derived_core_rect_um"])
    pad_x = max(2.0, core_rect[0])
    pad_y = max(2.0, core_rect[1])
    die_rect = [0.0, 0.0, round(core_rect[2] + pad_x, 4), round(core_rect[3] + pad_y, 4)]

    binds = [
        "--ro-bind", "/bin", "/bin",
        "--ro-bind", "/usr", "/usr",
        "--ro-bind", "/lib", "/lib",
        "--ro-bind", "/lib64", "/lib64",
        "--proc", "/proc",
        "--dev", "/dev",
        "--tmpfs", "/tmp",
        "--ro-bind", str(RT), "/opt/runtime",
        "--bind", str(work), "/work",
        "--ro-bind", str(netlist), "/in/netlist.v",
        "--ro-bind", str(tech_lef), "/in/tech.lef",
        "--ro-bind", str(sdc), "/in/design.sdc",
        "--ro-bind", str(flow_cfg), "/in/flow_config.json",
        "--ro-bind", str(db_cfg), "/in/db_default_config.json",
        "--ro-bind", str(pl_cfg), "/in/pl_config.json",
    ]
    lef_mounts: list[str] = []
    for i, lp in enumerate(cell_lefs):
        m = f"/in/cell_{i}.lef"
        binds += ["--ro-bind", str(lp), m]
        lef_mounts.append(m)
    lib_mounts: list[str] = []
    for i, lp in enumerate(libs):
        m = f"/in/lib_{i}.lib"
        binds += ["--ro-bind", str(lp), m]
        lib_mounts.append(m)

    top_module = str(manifest.get("top_module", case_id))
    tcl_text = build_sweep_tcl(
        run_spec,
        lef_mounts=lef_mounts,
        lib_mounts=lib_mounts,
        die_rect_um=die_rect,
        core_rect_um=core_rect,
        top_module=top_module,
        run_placement=("placement" in run_spec.get("target_stages", [])),
    )
    (work / "sweep.tcl").write_text(tcl_text, encoding="utf-8")

    budget = run_spec.get("budget", {})
    threads = int(budget.get("cpu_threads", 4))
    mem_gb = int(budget.get("memory_gb", 8))
    timeout_s = int(budget.get("timeout_s", 1200))

    cmd = [
        "timeout", "--kill-after=10", str(timeout_s),
        "bwrap", "--die-with-parent", "--unshare-user", "--unshare-pid",
        "--unshare-net", "--unshare-ipc", "--unshare-uts",
        *binds,
        "--chdir", "/work",
        "--clearenv",
        "--setenv", "PATH", "/usr/bin:/bin",
        "--setenv", "HOME", "/tmp",
        "--setenv", "TCL_LIBRARY", "/opt/runtime/tcl8.6",
        "--setenv", "OMP_NUM_THREADS", str(threads),
        "--setenv", "LC_ALL", "C",
        "/opt/runtime/ld-linux-x86-64.so.2",
        "--library-path", "/opt/runtime/lib",
        "/opt/runtime/iEDA", "-script", "/work/sweep.tcl",
    ]

    def _set_limits() -> None:
        if resource is not None:
            limit = mem_gb * 1024 * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))

    t0 = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, preexec_fn=_set_limits)
    wall_s = round(time.monotonic() - t0, 3)

    stdout = proc.stdout or ""
    stderr = proc.stderr or ""
    log_path = work / "run.log"
    log_path.write_text(stdout + "\n--- STDERR ---\n" + stderr, encoding="utf-8")
    log_sha = sha256_file(log_path)

    mp_def = work / "macro_placement.def"
    pl_def = work / "placement.def"
    mp_ok = mp_def.is_file() and "SWEEP_STAGE_DONE:macro_placement" in stdout
    pl_ok = pl_def.is_file() and "SWEEP_STAGE_DONE:placement" in stdout
    def_sha = sha256_file(pl_def if pl_def.is_file() else mp_def) if (pl_def.is_file() or mp_def.is_file()) else None

    ipl_summary = {}
    for rp in work.rglob("summary_report.txt"):
        ipl_summary = parse_ipl_summary_report(rp.read_text(encoding="utf-8", errors="replace"))
        break

    cleaned = cleanup_large_artifacts(work) if cleanup else []
    ok = proc.returncode == 0 and "PD05_SWEEP_RUN_OK" in stdout
    dbu_per_um = 2000 if run_spec.get("pdk") == "nangate45" else 1000
    hpwl_um = round(ipl_summary["hpwl_dbu"] / dbu_per_um, 4) if ipl_summary.get("hpwl_dbu") is not None else None

    return {
        "schema_version": "pd05-sweep-run-receipt-v1",
        "run_id": run_id,
        "case_id": case_id,
        "pdk": run_spec.get("pdk"),
        "sweep_factor": run_spec.get("sweep_factor"),
        "params": run_spec.get("params"),
        "derived_core_rect_um": core_rect,
        "is_live_server_result": True,
        "evaluation_stage": "L2_std_placement_proxy" if pl_ok else "L1_real_macro_legal",
        "status": "PASS" if ok else ("TIMEOUT" if proc.returncode == 124 else "FAIL"),
        "returncode": proc.returncode,
        "mp_failed": not mp_ok,
        "ipl_legality_violations": ipl_summary.get("total_legality_violations"),
        "hpwl_um": hpwl_um,
        "drc_violations": None,
        "wns_ns": None,
        "tns_ns": None,
        "stage_seconds": {"total_wall_s": wall_s},
        "wall_seconds": wall_s,
        "def_sha256": def_sha,
        "log_path": str(log_path),
        "log_sha256": log_sha,
        "cleaned_large_artifacts": cleaned,
        "preflight_gates": gates,
        "executed_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="EDA-PD-05 server-side bwrap sweep worker")
    ap.add_argument("--check-gates", action="store_true")
    ap.add_argument("--run-json", type=str, default=None)
    ap.add_argument("--no-cleanup", action="store_true")
    args = ap.parse_args()

    if args.check_gates:
        print(json.dumps(check_server_safety_gates(), ensure_ascii=False))
        return

    raw = args.run_json if args.run_json else sys.stdin.read()
    run_spec = json.loads(raw)
    receipt = execute_single_run(run_spec, cleanup=not args.no_cleanup)
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == "__main__":
    main()
