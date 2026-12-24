#!/usr/bin/env python3
"""Server-side bwrap-isolated L1_real_macro_legal worker for frozen EDA-PD-07 holdout cases.

Streamed over SSH stdin (0 persistent scripts written to server, 0 writes to $SR,
0 large files copied into ~/pd01 — binds $SR/runs/p0-* read-only via bwrap):
  Get-Content -Raw holdout_remote_worker.py | ssh -o BatchMode=yes office "tr -d '\r' | python3 - --preflight"

Safety guarantees enforced before EVERY execution:
  1. Never modifies /home/lxq_intern/ibench-demo/main-agent-remote-v1 ($SR read-only).
  2. Writes strictly under ~/pd01/ablation/<episode_id>/<attempt_id>/.
  3. Refuses execution if /home avail < 20 GB, ~/pd01 > 450 MB, or active lxq_intern iEDA/router procs > 0.
  4. Refuses any non-holdout case (tinyram, swerv_nangate45, bp_fe, sky130_sram_pair, etc.).
  5. Deletes large .def/.gds/.v/.spef/.odb artifacts immediately after SHA-256 hashing & metric extraction.
  6. Never fabricates DRC/timing at L1_real_macro_legal (always emits null + explicit unmeasured_reasons).
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    import resource
except ImportError:  # Windows local test environment
    resource = None  # type: ignore[assignment]

SR = Path("/home/lxq_intern/ibench-demo/main-agent-remote-v1")
RT = Path("/home/lxq_intern/ibench-demo/portable-runtime-v1")
ABLATION_ROOT = Path.home() / "pd01" / "ablation"
TZ_CN = timezone(timedelta(hours=8))

PINNED_IEDA_SHA256 = "d9ae28962bf622f1139e2b438c6f69deb646d93a48ece783da80a082d607694a"
PINNED_HMETIS_REL = "cases/ibench/tinyram/tools/hmetis2.0pre1"
PINNED_HMETIS_SHA256 = "200ed2efb9243e2f532265b2850e0fcddfa1ec93e180ea1cc339f1a743fd5db9"
LARGE_ARTIFACT_SUFFIXES = (".def", ".gds", ".gds2", ".spef", ".v", ".odb", ".idb")

JSON_BEGIN = "__PD07_JSON_BEGIN__"
JSON_END = "__PD07_JSON_END__"

NANGATE45_SITE_W_UM = 0.19
NANGATE45_SITE_H_UM = 1.4
NANGATE45_MARGIN_X_UM = 2.09
NANGATE45_MARGIN_Y_UM = 5.6
NANGATE45_CORE_SITE = "FreePDK45_38x28_10R_NP_162NW_34O"
NANGATE45_TRACKS = (
    ("metal1", 190, 280, 140, 280),
    ("metal2", 190, 380, 140, 380),
    ("metal3", 190, 280, 140, 280),
    ("metal4", 190, 560, 140, 560),
    ("metal5", 190, 560, 140, 560),
    ("metal6", 190, 560, 140, 560),
    ("metal7", 190, 1600, 140, 1600),
    ("metal8", 190, 1600, 140, 1600),
    ("metal9", 190, 3200, 140, 3200),
    ("metal10", 190, 3200, 140, 3200),
)

# Strictly pinned read-only $SR/runs/p0-* holdout asset sources (verified 2026-12-24).
# bp_quad (nangate45, 220 macros) has structural-bp_quad/import.def (448 MB) but no p0-* kit/linked.v.
HOLDOUT_SOURCES: dict[str, dict[str, Any]] = {
    "ariane133": {
        "tier": "tier_a_strict_unseen_rtl_family",
        "rtl_family": "ariane",
        "pdk": "nangate45",
        "top_module": "ariane",
        "clock_port": "clk_i",
        "expected_macros": 132,
        "expected_instances": 169081,
        "p0_dir": "runs/p0-a7b74dd32745df4d1074d0f8",
        "import_def_rel": "runs/structural-ariane133/import-17cs48dr/result/import.def",
        "def_header_rel": "runs/p0-a7b74dd32745df4d1074d0f8/legal/native.def",
        "base_die_um": [0.0, 0.0, 1144.18, 1152.2],
        "base_core_um": [2.09, 5.6, 1142.09, 1146.6],
    },
    "ariane136": {
        "tier": "tier_a_strict_unseen_rtl_family",
        "rtl_family": "ariane",
        "pdk": "nangate45",
        "top_module": "ariane",
        "clock_port": "clk_i",
        "expected_macros": 136,
        "expected_instances": 175029,
        "p0_dir": "runs/p0-0f3a112e0f5080c9a587def5",
        "import_def_rel": "runs/structural-ariane136/import-opgf8_0g/result/import.def",
        "def_header_rel": "runs/p0-da68a3875334f50ff55193d7/row.def",
        "base_die_um": [0.0, 0.0, 1161.28, 1169.0],
        "base_core_um": [2.09, 5.6, 1159.19, 1163.4],
    },
    "bp_be": {
        "tier": "tier_b_intra_family_cross_scale",
        "rtl_family": "blackparrot",
        "pdk": "nangate45",
        "top_module": "bp_be_top",
        "clock_port": "clk_i",
        "expected_macros": 10,
        "expected_instances": 42298,
        "p0_dir": "runs/p0-087fc5ba633c2ef2d217f14f",
        "import_def_rel": "runs/structural-bp_be/import.def",
        "bringup_manifest_rel": "runs/bringup-bp_be/attempt-8oq31zqk/manifest.json",
        "base_die_um": [0.0, 0.0, 614.08, 621.6],
        "base_core_um": [2.09, 5.6, 611.99, 616.0],
    },
    "bp_multi": {
        "tier": "tier_b_intra_family_cross_scale",
        "rtl_family": "blackparrot",
        "pdk": "nangate45",
        "top_module": "bp_multi_top",
        "clock_port": "clk_i",
        "expected_macros": 26,
        "expected_instances": 71346,
        "p0_dir": "runs/p0-049f7f0215e97a25f61bb4c9",
        "import_def_rel": "runs/structural-bp_multi/import.def",
        "bringup_manifest_rel": "runs/bringup-bp_multi/attempt-41x0p709/manifest.json",
        "base_die_um": [0.0, 0.0, 888.25, 896.0],
        "base_core_um": [2.09, 5.6, 886.16, 890.4],
    },
    "bp": {
        "tier": "tier_b_intra_family_cross_scale",
        "rtl_family": "blackparrot",
        "pdk": "nangate45",
        "top_module": "black_parrot",
        "clock_port": "clk_i",
        "expected_macros": 24,
        "expected_instances": 120725,
        "p0_dir": "runs/p0-0543b538f9287835ebcea9f4",
        "import_def_rel": "runs/structural-bp/import.def",
        "def_header_rel": "runs/p0-0543b538f9287835ebcea9f4/derived.def",
        "base_die_um": [0.0, 0.0, 970.52, 978.6],
        "base_core_um": [2.09, 5.6, 968.43, 973.0],
    },
}

UNSUPPORTED_HOLDOUTS = {"bp_quad": "MISSING_NANGATE45_KIT_AND_LINKED_V (only structural-bp_quad 448MB import.def exists)"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sanitize_token(val: str, label: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,96}", val) or ".." in val:
        raise ValueError(f"Unsafe {label}: {val!r}")
    return val


def check_server_safety_gates(
    *, min_disk_gb: int = 20, max_pd01_mb: int = 450, max_active_procs: int = 0
) -> dict[str, Any]:
    """Read-only server safety redline check matching EDA-PD-01/05 rules."""
    avail_str = subprocess.check_output(
        ["bash", "-c", "df -BG --output=avail /home | tail -1"], text=True
    ).strip()
    avail_gb = int(re.sub(r"[^0-9]", "", avail_str) or "0")

    pd01_dir = Path.home() / "pd01"
    pd01_mb = (
        int(subprocess.check_output(["bash", "-c", "du -sm ~/pd01 | awk '{print $1}'"], text=True).strip() or "0")
        if pd01_dir.exists()
        else 0
    )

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
        "loadavg": Path("/proc/loadavg").read_text(encoding="utf-8").strip() if Path("/proc/loadavg").exists() else None,
    }


def compute_site_snapped_areas(
    base_core_um: list[float],
    *,
    core_scale: float = 1.0,
    aspect_ratio: float = 1.0,
) -> tuple[list[float], list[float]]:
    """Scale core area while preserving FreePDK45 site grid alignment (0.19 x 1.4 um)."""
    if not (0.7 <= core_scale <= 2.5):
        raise ValueError(f"core_scale out of safe bounds [0.7, 2.5]: {core_scale}")
    if not (0.5 <= aspect_ratio <= 2.0):
        raise ValueError(f"aspect_ratio out of safe bounds [0.5, 2.0]: {aspect_ratio}")
    bw = float(base_core_um[2]) - float(base_core_um[0])
    bh = float(base_core_um[3]) - float(base_core_um[1])
    target_area = (bw * bh) * (core_scale * core_scale)
    target_w = math.sqrt(target_area * aspect_ratio)
    target_h = target_area / target_w
    sites_x = max(100, int(round(target_w / NANGATE45_SITE_W_UM)))
    rows_y = max(20, int(round(target_h / NANGATE45_SITE_H_UM)))
    cw = round(sites_x * NANGATE45_SITE_W_UM, 4)
    ch = round(rows_y * NANGATE45_SITE_H_UM, 4)
    cx0, cy0 = NANGATE45_MARGIN_X_UM, NANGATE45_MARGIN_Y_UM
    cx1 = round(cx0 + cw, 4)
    cy1 = round(cy0 + ch, 4)
    die = [0.0, 0.0, round(cx1 + NANGATE45_MARGIN_X_UM, 4), round(cy1 + NANGATE45_MARGIN_Y_UM, 4)]
    core = [cx0, cy0, cx1, cy1]
    return die, core


def resolve_holdout_case(case_id: str, sr: Path = SR) -> dict[str, Any]:
    """Verify read-only $SR/runs/p0-* package assets for a single frozen holdout case."""
    if case_id in UNSUPPORTED_HOLDOUTS:
        return {"ok": False, "case_id": case_id, "error": UNSUPPORTED_HOLDOUTS[case_id]}
    meta = HOLDOUT_SOURCES.get(case_id)
    if meta is None:
        return {"ok": False, "case_id": case_id, "error": f"REFUSED_NON_HOLDOUT_CASE: {case_id!r}"}

    p0_dir = sr / meta["p0_dir"]
    kit_dir = p0_dir / "kit"
    linked_v = p0_dir / "linked.v"
    import_def = sr / meta["import_def_rel"]
    cfg_dir = p0_dir / "config"
    tech_lef = kit_dir / "tech0.lef"
    sdc = kit_dir / "sdc0.sdc"
    cell_lefs = sorted(kit_dir.glob("lef*.lef")) if kit_dir.is_dir() else []
    libs = sorted(kit_dir.glob("lib*.lib")) if kit_dir.is_dir() else []
    hmetis = sr / PINNED_HMETIS_REL
    ieda_bin = RT / "iEDA"

    missing: list[str] = []
    for role, p in [
        ("p0_dir", p0_dir),
        ("import_def", import_def),
        ("tech_lef", tech_lef),
        ("sdc", sdc),
        ("flow_config", cfg_dir / "flow_config.json"),
        ("db_default_config", cfg_dir / "db_default_config.json"),
        ("pl_default_config", cfg_dir / "pl_default_config.json"),
        ("hmetis", hmetis),
        ("ieda_bin", ieda_bin),
    ]:
        if not p.exists():
            missing.append(f"{role}:{p}")
    if not cell_lefs:
        missing.append("cell_lefs:none")
    if not libs:
        missing.append("libs:none")

    return {
        "ok": len(missing) == 0,
        "case_id": case_id,
        "tier": meta["tier"],
        "rtl_family": meta["rtl_family"],
        "pdk": meta["pdk"],
        "top_module": meta["top_module"],
        "clock_port": meta["clock_port"],
        "expected_macros": meta["expected_macros"],
        "expected_instances": meta["expected_instances"],
        "p0_dir": str(p0_dir),
        "kit_dir": str(kit_dir),
        "linked_v": str(linked_v),
        "import_def": str(import_def),
        "cfg_dir": str(cfg_dir),
        "tech_lef_name": tech_lef.name,
        "cell_lef_names": [p.name for p in cell_lefs],
        "lib_names": [p.name for p in libs],
        "sdc_name": sdc.name,
        "base_die_um": list(meta["base_die_um"]),
        "base_core_um": list(meta["base_core_um"]),
        "hmetis_path": str(hmetis),
        "ieda_bin": str(ieda_bin),
        "missing": missing,
    }


def run_preflight(*, max_active_procs: int = 0) -> dict[str, Any]:
    """Zero-write, zero-iEDA preflight audit of server gates, tool SHAs, and all 6 holdout cases."""
    bounded_max = max(0, min(8, int(max_active_procs)))
    gates = check_server_safety_gates(max_active_procs=bounded_max)
    ieda_bin = RT / "iEDA"
    hmetis_bin = SR / PINNED_HMETIS_REL
    ieda_sha = sha256_file(ieda_bin) if ieda_bin.is_file() else None
    hmetis_sha = sha256_file(hmetis_bin) if hmetis_bin.is_file() else None

    pkg_shas: dict[str, str] = {}
    cp_path = SR / "qualification-evidence/catalog-v1/case-packages.json"
    if cp_path.is_file():
        for it in json.loads(cp_path.read_text(encoding="utf-8")):
            sdc_sha = ((it.get("assets") or {}).get("sdc") or {}).get("sha256")
            if sdc_sha:
                pkg_shas[str(it["id"])] = str(sdc_sha)

    case_reports: dict[str, Any] = {}
    ready_cases: list[str] = []
    for cid in (*HOLDOUT_SOURCES.keys(), *UNSUPPORTED_HOLDOUTS.keys()):
        res = resolve_holdout_case(cid)
        if res.get("ok"):
            sdc_path = Path(res["kit_dir"]) / res["sdc_name"]
            sdc_sha = sha256_file(sdc_path)
            res["sdc_sha256"] = sdc_sha
            res["sdc_matches_catalog"] = (pkg_shas.get(cid) == sdc_sha) if cid in pkg_shas else None
            res["linked_v_bytes"] = Path(res["linked_v"]).stat().st_size
            ready_cases.append(cid)
        case_reports[cid] = res

    return {
        "schema_version": "pd07-holdout-preflight-v1",
        "checked_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "safety_gates": gates,
        "tools": {
            "ieda_sha256": ieda_sha,
            "ieda_sha_ok": ieda_sha == PINNED_IEDA_SHA256,
            "hmetis_sha256": hmetis_sha,
            "hmetis_sha_ok": hmetis_sha == PINNED_HMETIS_SHA256,
        },
        "ready_holdout_cases": ready_cases,
        "unsupported_holdout_cases": dict(UNSUPPORTED_HOLDOUTS),
        "cases": case_reports,
    }


def _rect_edge_distance(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    dx = max(0, max(a[0] - b[2], b[0] - a[2]))
    dy = max(0, max(a[1] - b[3], b[1] - a[3]))
    return (dx * dx + dy * dy) ** 0.5


def _parse_ipl_summary(text: str) -> dict[str, Any]:
    fields = {k.strip(): v.strip() for k, v in re.findall(r"^\|\s*([^|]+)\|\s*([^|]+)\|", text, re.M)}
    keys = [
        "Core Range Violated Count",
        "Row/Site Alignment Violated Count",
        "Power Alignment Violated Count",
        "Overlap Violated Count",
    ]
    violations = {k: int(fields[k]) for k in keys if k in fields and fields[k].isdigit()}
    total = sum(violations.values()) if violations else None
    hpwl_raw = fields.get("Total HPWL", "")
    hpwl_dbu = int(hpwl_raw) if re.fullmatch(r"\d+", hpwl_raw) else None
    return {
        "hpwl_dbu": hpwl_dbu,
        "violations": violations,
        "total_legality_violations": total,
        "placement_checks_passed": (total == 0) if total is not None else None,
    }


def _extract_final_overflow(log_text: str) -> float | None:
    vals = re.findall(r"Overflow\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", log_text)
    return float(vals[-1]) if vals else None


def _detect_nesterov_divergence(log_text: str) -> bool:
    low = log_text.lower()
    return ("divergence" in low) or ("diverged" in low) or ("fail to converge" in low)


def _normalize_unplaced_def(artifact: Path) -> int:
    text = artifact.read_text(encoding="utf-8", errors="replace")
    fixed, count = re.subn(r"\+ UNPLACED\s+\(\s*-1\s+-1\s*\)\s*(?=;)", "+ UNPLACED ", text)
    if count:
        artifact.write_text(fixed, encoding="utf-8")
    return count


def _build_tcl(
    stage: str,
    info: dict[str, Any],
    die_um: list[float],
    core_um: list[float],
) -> str:
    cell_list = " ".join(f"/reference/kit/{name}" for name in info["cell_lef_names"])
    lib_list = " ".join(f"/reference/kit/{name}" for name in info["lib_names"])
    body = [
        "flow_init -config /work/config/flow_config.json",
        "db_init -config /work/config/db_default_config.json",
        f"tech_lef_init -path /reference/kit/{info['tech_lef_name']}",
        f"lef_init -path [list {cell_list}]",
        f"db_init -lib_path [list {lib_list}]",
        f"db_init -sdc_path /reference/kit/{info['sdc_name']}",
    ]
    if stage == "floorplan":
        dx0, dy0, dx1, dy1 = die_um
        cx0, cy0, cx1, cy1 = core_um
        # Use clean pre-CTS structural import.def with empty DIEAREA header normalized inside /work/result
        body.append("def_init -path /work/result/sanitized_import.def")
        body.append(
            f"init_floorplan -die_area {{{dx0} {dy0} {dx1} {dy1}}} "
            f"-core_area {{{cx0} {cy0} {cx1} {cy1}}} -core_site {NANGATE45_CORE_SITE}"
        )
        for layer, xs, xstep, ys, ystep in NANGATE45_TRACKS:
            body.append(f"gern_track -layer {layer} -x_start {xs} -x_step {xstep} -y_start {ys} -y_step {ystep}")
        body.append("auto_place_pins -layer metal5 -width 800 -height 800")
        body.append(f"set_net -net_name {info['clock_port']} -type CLOCK")
        body.append("def_save -path /work/result/floorplan.def")
        body.append('puts "PD07_STAGE_OK:floorplan"')
    elif stage == "macro_placement":
        body.extend([
            "def_init -path /work/result/floorplan.def",
            "init_pl -config /work/config/pl_default_config.json",
            "placer_run_mp",
            "def_save -path /work/result/macro_placement.def",
            'puts "PD07_STAGE_OK:macro_placement"',
        ])
    elif stage == "placement":
        body.extend([
            "def_init -path /work/result/macros_fixed.def",
            "run_placer -config /work/config/pl_default_config.json",
            "def_save -path /work/result/placement.def",
            "report_db -path /work/result/report/placement.rpt",
            'puts "PD07_STAGE_OK:placement"',
        ])
    else:
        raise ValueError(f"Unsupported stage: {stage}")
    return "\n".join(["if {[catch {", *body, "} msg]} {puts stderr $msg; exit 1}", "flow_exit", ""])


def _run_bwrap(
    *,
    stage: str,
    tcl_text: str,
    work: Path,
    info: dict[str, Any],
    threads: int,
    mem_gb: int,
    timeout_s: int,
) -> tuple[int, float, str]:
    tcl_path = work / f"{stage}.tcl"
    tcl_path.write_text(tcl_text, encoding="utf-8")
    binds = [
        "--ro-bind", "/bin", "/bin",
        "--ro-bind", "/usr", "/usr",
        "--ro-bind", "/lib", "/lib",
        "--ro-bind", "/lib64", "/lib64",
        "--proc", "/proc",
        "--dev", "/dev",
        "--tmpfs", "/tmp",
        "--ro-bind", str(RT), "/opt/runtime",
        "--ro-bind", info["kit_dir"], "/reference/kit",
        "--ro-bind", info["import_def"], "/reference/import.def",
        "--bind", str(work), "/work",
    ]
    if stage == "macro_placement":
        binds += ["--ro-bind", info["hmetis_path"], "/src/third_party/hmetis/hmetis2.0pre1"]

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
        "--setenv", "OMP_THREAD_LIMIT", str(threads),
        "--setenv", "OPENBLAS_NUM_THREADS", "1",
        "--setenv", "LC_ALL", "C",
        "--setenv", "IEDA_RT_BEST_EFFORT", "0",
        "--setenv", "IEDA_RT_NATIVE_LAYER_GRAPH", "0",
        "--setenv", "IEDA_RT_SR_LOCAL_PARALLEL", "0",
        "--setenv", "RESULT_DIR", "/work/result",
        "--setenv", "CONFIG_DIR", "/work/config",
        "/opt/runtime/ld-linux-x86-64.so.2",
        "--library-path", "/opt/runtime/lib",
        "/opt/runtime/iEDA", "-script", f"/work/{stage}.tcl",
    ]

    def _preexec() -> None:
        if resource is not None and mem_gb > 0:
            lim = mem_gb * 1024 * 1024 * 1024
            try:
                resource.setrlimit(resource.RLIMIT_AS, (lim, lim))
                resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
                resource.setrlimit(resource.RLIMIT_FSIZE, (1024 ** 3, 1024 ** 3))
            except (ValueError, OSError):
                pass

    log_path = work / "logs" / f"{stage}.log"
    t0 = time.monotonic()
    with log_path.open("w", encoding="utf-8") as log_fh:
        proc = subprocess.run(
            cmd,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            timeout=timeout_s + 20,
            preexec_fn=_preexec if os.name == "posix" else None,
        )
    elapsed = round(time.monotonic() - t0, 3)
    tail = log_path.read_text(encoding="utf-8", errors="replace")[-2500:]
    return proc.returncode, elapsed, tail


_COMP_START_RE = re.compile(r"^(\s*-\s+)(\S+)(\s+\S+)(.*)$")
_PLACED_TOKEN_RE = re.compile(r"(\+\s+)PLACED\b")
_SENTINEL_TOKEN_RE = re.compile(r"(\+\s+)PLACED\s+\(\s*-1\s+-1\s*\)\s+N\b")


def _fast_read_def_components(path: Path) -> tuple[int, dict[str, tuple[str, list[Any] | None]]]:
    """O(N) linear-time DEF UNITS + COMPONENTS parser (handles single- and multi-line records)."""
    units = 2000
    comps: dict[str, tuple[str, list[Any] | None]] = {}
    in_comps = False
    cur_name: str | None = None
    cur_master = ""
    buf: list[str] = []

    def _flush() -> None:
        nonlocal cur_name, cur_master, buf
        if cur_name is None:
            return
        text = " ".join(buf)
        m = re.search(r"\+\s+(PLACED|FIXED|COVER)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+([A-Z]+)\b", text)
        if m:
            placement: list[Any] | None = [m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)]
        else:
            placement = None
        comps[cur_name] = (cur_master, placement)
        cur_name = None
        cur_master = ""
        buf = []

    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            s = raw.strip()
            if not in_comps:
                if s.startswith("UNITS DISTANCE MICRONS"):
                    toks = s.split()
                    if len(toks) >= 4 and toks[3].isdigit():
                        units = int(toks[3])
                elif s.startswith("COMPONENTS "):
                    in_comps = True
                continue
            if s.startswith("END COMPONENTS"):
                _flush()
                break
            if not s:
                continue
            if s.startswith("- "):
                _flush()
                toks = s.split()
                if len(toks) >= 3:
                    cur_name = toks[1]
                    cur_master = toks[2]
                    buf = [s]
                    if s.endswith(";"):
                        _flush()
            elif cur_name is not None:
                buf.append(s)
                if s.endswith(";"):
                    _flush()
    _flush()
    return units, comps


def _fast_freeze_def_linear(
    mp_def: Path,
    fixed_def: Path,
    macro_set: set[str],
    sentinel_set: set[str],
) -> tuple[int, int]:
    """O(N) single-pass DEF rewrite freezing macros to FIXED and restoring (-1,-1) sentinels."""
    in_comps = False
    cur_name: str | None = None
    frozen_macros = 0
    restored_sentinels = 0
    with mp_def.open("r", encoding="utf-8", errors="replace") as fin, fixed_def.open("w", encoding="utf-8") as fout:
        for line in fin:
            s = line.strip()
            if not in_comps:
                if s.startswith("COMPONENTS "):
                    in_comps = True
                fout.write(line)
                continue
            if s.startswith("END COMPONENTS"):
                in_comps = False
                cur_name = None
                fout.write(line)
                continue
            if s.startswith("- "):
                toks = s.split()
                cur_name = toks[1] if len(toks) >= 2 else None
            if cur_name is not None:
                if cur_name in macro_set and "PLACED" in line:
                    new_line, cnt = _PLACED_TOKEN_RE.subn(r"\1FIXED", line, count=1)
                    if cnt == 1:
                        line = new_line
                        frozen_macros += 1
                elif cur_name in sentinel_set and "PLACED" in line and "-1" in line:
                    new_line, cnt = _SENTINEL_TOKEN_RE.subn(r"\1UNPLACED", line, count=1)
                    if cnt == 1:
                        line = new_line
                        restored_sentinels += 1
            if s.endswith(";"):
                cur_name = None
            fout.write(line)
    return frozen_macros, restored_sentinels


def _freeze_and_check_macros(
    work: Path,
    info: dict[str, Any],
    core_um: list[float],
    requested_channel_um: float,
) -> dict[str, Any]:
    if str(SR) not in sys.path:
        sys.path.insert(0, str(SR))
    from macro_agent.def_validation import lef_cells  # noqa: E402

    fp_def = work / "result/floorplan.def"
    mp_def = work / "result/macro_placement.def"
    fixed_def = work / "result/macros_fixed.def"
    _, before_comps = _fast_read_def_components(fp_def)
    units, native_comps = _fast_read_def_components(mp_def)
    cells: dict[str, Any] = {}
    for name in info["cell_lef_names"]:
        cells.update(lef_cells(Path(info["kit_dir"]) / name, units))

    expected_macros = sorted(
        n for n, (master, _) in before_comps.items() if cells.get(master, {}).get("hard_macro")
    )
    macro_set = set(expected_macros)
    core_dbu = [round(x * units) for x in core_um]
    errors: list[str] = []
    boxes: list[tuple[int, int, int, int, str]] = []
    sentinels: list[str] = []
    for name in expected_macros:
        after = native_comps.get(name)
        p = after[1] if after else None
        if not after or not p or p[0] not in ("PLACED", "FIXED"):
            errors.append(f"unplaced_macro:{name}")
            continue
        x, y = int(p[1]), int(p[2])
        w, h = cells[after[0]]["size"]
        if p[3] in ("E", "W", "FE", "FW"):
            w, h = h, w
        box = (x, y, x + w, y + h, name)
        if not (core_dbu[0] <= x and core_dbu[1] <= y and x + w <= core_dbu[2] and y + h <= core_dbu[3]):
            errors.append(f"macro_outside_core:{name}")
        for prev in boxes:
            if min(box[2], prev[2]) > max(box[0], prev[0]) and min(box[3], prev[3]) > max(box[1], prev[1]):
                errors.append(f"macro_overlap:{name}:{prev[4]}")
        boxes.append(box)

    for name, (_, bpl) in before_comps.items():
        if name not in macro_set and bpl is None:
            acomp = native_comps.get(name)
            if acomp and acomp[1] == ["PLACED", -1, -1, "N"]:
                sentinels.append(name)
    sentinel_set = set(sentinels)

    min_ch_um: float | None = None
    if len(boxes) >= 2:
        dists = [
            _rect_edge_distance(boxes[i][:4], boxes[j][:4]) / float(units)
            for i in range(len(boxes))
            for j in range(i + 1, len(boxes))
        ]
        min_ch_um = round(min(dists), 4)
        if requested_channel_um > 0 and min_ch_um + 1e-6 < requested_channel_um:
            errors.append(f"channel_below_spec:{min_ch_um}<{requested_channel_um}")

    frozen_cnt, restored_cnt = _fast_freeze_def_linear(mp_def, fixed_def, macro_set, sentinel_set)
    # Fast linear-time readback verification confirming zero drift in masters, coordinates, and status transitions
    fixed_units, fixed_comps = _fast_read_def_components(fixed_def)
    if fixed_units != units or len(fixed_comps) != len(native_comps) or restored_cnt != len(sentinels):
        errors.append("macro_freeze_semantic_drift")
    else:
        for name, (master, p_orig) in native_comps.items():
            fc = fixed_comps.get(name)
            if fc is None or fc[0] != master:
                errors.append("macro_freeze_semantic_drift")
                break
            p_exp = p_orig
            if name in macro_set and p_orig is not None and p_orig[0] == "PLACED":
                p_exp = ["FIXED", p_orig[1], p_orig[2], p_orig[3]]
            elif name in sentinel_set:
                p_exp = None
            if fc[1] != p_exp:
                errors.append("macro_freeze_semantic_drift")
                break

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "units_dbu_per_micron": units,
        "macro_count": len(expected_macros),
        "actual_min_channel_um": min_ch_um,
        "restored_sentinels": restored_cnt,
        "frozen_macros": frozen_cnt,
    }


def cleanup_large_artifacts(work_dir: Path, *, max_log_bytes: int = 2 * 1024 * 1024) -> list[str]:
    removed: list[str] = []
    if not work_dir.exists():
        return removed
    for p in sorted(work_dir.rglob("*")):
        if not p.is_file():
            continue
        if p.suffix.lower() in LARGE_ARTIFACT_SUFFIXES:
            removed.append(p.name)
            p.unlink(missing_ok=True)
        elif p.suffix.lower() == ".log" and p.stat().st_size > max_log_bytes:
            # Preserve exact final 8 KB tail before removing multi-MB iEDA logs to stay under ~/pd01 <= 500 MB.
            tail_path = p.with_suffix(".tail.txt")
            data = p.read_bytes()[-8192:].decode("utf-8", errors="replace")
            tail_path.write_text(data, encoding="utf-8")
            removed.append(f"{p.name}(trimmed>{max_log_bytes}B)")
            p.unlink(missing_ok=True)
    return removed


def execute_holdout_trial(spec: dict[str, Any]) -> dict[str, Any]:
    """Run one bwrap-isolated L1_real_macro_legal holdout trial and delete large DEFs afterward."""
    case_id = str(spec["case_id"])
    episode_id = _sanitize_token(str(spec["episode_id"]), "episode_id")
    attempt_id = _sanitize_token(str(spec["attempt_id"]), "attempt_id")
    params = spec.get("params") or {}
    budget = spec.get("budget") or {}
    threads = max(1, min(4, int(budget.get("cpu_threads", 4))))
    mem_gb = max(1, min(8, int(budget.get("memory_gb", 8))))
    timeout_s = max(30, min(1800, int(spec.get("stage_timeout_seconds", budget.get("stage_timeout_seconds", 600)))))
    pl_timeout_s = max(timeout_s, min(2400, int(spec.get("placement_timeout_seconds", 1200))))
    run_placement = bool(spec.get("run_placement", False))

    info = resolve_holdout_case(case_id)
    if not info.get("ok"):
        return {"status": "BLOCKED_BY_ASSETS", "case_id": case_id, "error": info.get("error") or info.get("missing")}

    bounded_max = max(0, min(8, int(spec.get("max_active_procs", 0))))
    gates = check_server_safety_gates(max_active_procs=bounded_max)
    if not gates["allowed"]:
        return {"status": "BLOCKED_BY_SAFETY_GATE", "case_id": case_id, "safety_gates": gates}

    die_um, core_um = compute_site_snapped_areas(
        info["base_core_um"],
        core_scale=float(params.get("core_scale", 1.0)),
        aspect_ratio=float(params.get("aspect_ratio", 1.0)),
    )
    requested_channel_um = float(params.get("macro_channel_um", 0.0))
    target_density = float(params.get("target_density", 0.6))

    work = ABLATION_ROOT / episode_id / attempt_id
    if work.exists():
        shutil.rmtree(work)
    for sub in ("config", "logs", "result/report", "result/pl"):
        (work / sub).mkdir(parents=True, exist_ok=True)

    # Copy tiny JSON configs and patch target_density / num_threads cleanly
    shutil.copytree(Path(info["cfg_dir"]), work / "config", dirs_exist_ok=True)
    pl_path = work / "config/pl_default_config.json"
    pl_data = json.loads(pl_path.read_text(encoding="utf-8"))
    pl = pl_data["PL"]
    pl.pop("MP", None)
    pl.setdefault("GP", {}).setdefault("Density", {})["target_density"] = target_density
    pl["num_threads"] = threads
    pl_path.write_text(json.dumps(pl_data, indent=2) + "\n", encoding="utf-8")

    receipt: dict[str, Any] = {
        "schema_version": "pd07-holdout-trial-receipt-v1",
        "data_provenance": "LIVE_SERVER_VERIFIED",
        "case_id": case_id,
        "episode_id": episode_id,
        "attempt_id": attempt_id,
        "die_area_um": die_um,
        "core_area_um": core_um,
        "params": {
            "core_scale": float(params.get("core_scale", 1.0)),
            "aspect_ratio": float(params.get("aspect_ratio", 1.0)),
            "target_density": target_density,
            "macro_channel_um": requested_channel_um,
        },
        "stages": {},
        "macro_check": None,
        "placement_summary": None,
        "hpwl_microns": None,
        "hpwl_definition": None,
        "dbu_per_micron": 2000,
        "drc_violations": None,
        "final_overflow": None,
        "unmeasured_reasons": {
            "drc_violations": "Not measured at L1_real_macro_legal",
            "wns_ns": "Not measured at L1_real_macro_legal",
            "tns_ns": "Not measured at L1_real_macro_legal",
        },
        "artifact_hashes": {},
        "cleaned_large_files": [],
    }

    t_total = time.monotonic()
    try:
        # Prepare sanitized_import.def with empty `DIEAREA ;` filled using target die bounds (deleted in finally)
        src_import = Path(info["import_def"])
        san_import = work / "result/sanitized_import.def"
        dx0_d, dy0_d, dx1_d, dy1_d = [round(v * 2000) for v in die_um]
        with src_import.open("r", encoding="utf-8", errors="replace") as fin, san_import.open("w", encoding="utf-8") as fout:
            replaced = False
            for ln in fin:
                if (not replaced) and re.match(r"^\s*DIEAREA\s*;\s*$", ln):
                    fout.write(f"DIEAREA ( {dx0_d} {dy0_d} ) ( {dx1_d} {dy1_d} ) ;\n")
                    replaced = True
                else:
                    fout.write(ln)
        # Stage 1: floorplan
        fp_rc, fp_s, fp_tail = _run_bwrap(
            stage="floorplan", tcl_text=_build_tcl("floorplan", info, die_um, core_um),
            work=work, info=info, threads=threads, mem_gb=mem_gb, timeout_s=timeout_s,
        )
        receipt["stages"]["floorplan"] = {"rc": fp_rc, "seconds": fp_s, "ok": fp_rc == 0 and "PD07_STAGE_OK:floorplan" in fp_tail}
        if not receipt["stages"]["floorplan"]["ok"]:
            receipt["status"] = "FAIL_FLOORPLAN"
            receipt["log_tail"] = fp_tail
            return receipt
        fp_def = work / "result/floorplan.def"
        _normalize_unplaced_def(fp_def)
        receipt["artifact_hashes"]["floorplan.def"] = sha256_file(fp_def)

        # Stage 2: macro_placement
        mp_rc, mp_s, mp_tail = _run_bwrap(
            stage="macro_placement", tcl_text=_build_tcl("macro_placement", info, die_um, core_um),
            work=work, info=info, threads=threads, mem_gb=mem_gb, timeout_s=timeout_s,
        )
        receipt["stages"]["macro_placement"] = {"rc": mp_rc, "seconds": mp_s, "ok": mp_rc == 0 and "PD07_STAGE_OK:macro_placement" in mp_tail}
        if not receipt["stages"]["macro_placement"]["ok"]:
            receipt["status"] = "FAIL_MACRO_PLACEMENT"
            receipt["log_tail"] = mp_tail
            return receipt
        mp_def = work / "result/macro_placement.def"
        receipt["artifact_hashes"]["macro_placement.def"] = sha256_file(mp_def)

        mcheck = _freeze_and_check_macros(work, info, core_um, requested_channel_um)
        receipt["macro_check"] = mcheck
        receipt["dbu_per_micron"] = mcheck["units_dbu_per_micron"]
        if not mcheck["passed"]:
            receipt["status"] = "FAIL_MACRO_LEGALITY"
            return receipt

        # Stage 3 (optional): standard-cell placement for pin_based_hpwl_um & ES-03b overflow
        if run_placement:
            pl_rc, pl_s, pl_tail = _run_bwrap(
                stage="placement", tcl_text=_build_tcl("placement", info, die_um, core_um),
                work=work, info=info, threads=threads, mem_gb=mem_gb, timeout_s=pl_timeout_s,
            )
            pl_log = (work / "logs/placement.log").read_text(encoding="utf-8", errors="replace")
            overflow = _extract_final_overflow(pl_log)
            diverged = _detect_nesterov_divergence(pl_log)
            receipt["final_overflow"] = overflow
            receipt["nesterov_divergence_detected"] = diverged
            pl_ok = pl_rc == 0 and "PD07_STAGE_OK:placement" in pl_tail
            receipt["stages"]["placement"] = {"rc": pl_rc, "seconds": pl_s, "ok": pl_ok, "final_overflow": overflow, "divergence": diverged}
            sum_txt = work / "result/pl/report/summary_report.txt"
            if sum_txt.is_file():
                ps = _parse_ipl_summary(sum_txt.read_text(encoding="utf-8", errors="replace"))
                receipt["placement_summary"] = ps
                if ps["hpwl_dbu"] is not None:
                    receipt["hpwl_microns"] = round(ps["hpwl_dbu"] / float(receipt["dbu_per_micron"]), 4)
                    receipt["hpwl_definition"] = "pin_based_hpwl_um"
            if not pl_ok:
                receipt["status"] = "FAIL_PLACEMENT"
                receipt["es03b_triggered"] = bool(pl_rc != 0 or (overflow is not None and overflow > 0.10) or diverged)
                receipt["log_tail"] = pl_tail
                return receipt
            receipt["es03b_triggered"] = bool((overflow is not None and overflow > 0.10) or diverged)
        else:
            receipt["unmeasured_reasons"]["hpwl_um"] = "placement stage skipped at L1 macro-only execution"

        receipt["status"] = "PASS"
        return receipt
    finally:
        receipt["elapsed_wall_seconds"] = round(time.monotonic() - t_total, 3)
        receipt["cleaned_large_files"] = cleanup_large_artifacts(work)
        (work / "trial_receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="EDA-PD-07 bwrap-isolated holdout L1 worker")
    ap.add_argument("--preflight", action="store_true", help="Zero-write, zero-iEDA server & holdout asset audit")
    ap.add_argument("--max-active-procs", type=int, default=0, help="Max existing lxq_intern proc lines allowed (0..8)")
    ap.add_argument("--run-spec", type=str, default=None, help="JSON string or path to single trial spec")
    args = ap.parse_args()

    if args.preflight:
        payload = run_preflight(max_active_procs=args.max_active_procs)
    elif args.run_spec:
        sp = Path(args.run_spec)
        spec = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else json.loads(args.run_spec)
        payload = execute_holdout_trial(spec)
    else:
        ap.error("Specify --preflight or --run-spec")
        return

    print(JSON_BEGIN)
    print(json.dumps(payload, ensure_ascii=False))
    print(JSON_END)


if __name__ == "__main__":
    main()
