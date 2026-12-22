#!/usr/bin/env python3
"""Server-side bwrap-isolated iEDA sweep worker for EDA-PD-05.

Designed to be streamed over SSH stdin (0 persistent scripts written to server):
  ssh -o BatchMode=yes office "python3 -" < wrapped_worker.py

Hard safety guarantees enforced on the server before EVERY run:
  1. Never modifies /home/lxq_intern/ibench-demo/main-agent-remote-v1 (read-only $SR)
  2. Writes strictly under ~/pd01/sweep/<run_id>/
  3. Refuses execution if /home avail < 20 GB, ~/pd01 > 450 MB, or active iEDA/innovus procs > 0
  4. Deletes large .def/.gds/.v/.spef artifacts immediately after hashing & metric extraction

Aligned 1:1 with EDAgent production iEDA execution protocol (swerv_backend.py / macro_stages.py):
  - Resolves both $SR/cases/ibench/<case> and $SR/cases/<case> (e.g. sky130_sram_pair)
  - Copies case config/ into /work/config/, patches target_density & num_threads in pl_default_config.json
  - Executes 3 discrete bwrap stages: floorplan -> macro_placement (+ hmetis mount + macro freeze) -> placement
  - Extracts real per-stage wall times, native iPL HPWL/violations, and independent channel/halo clearances
"""
from __future__ import annotations

import argparse
import copy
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

PINNED_IEDA_SHA256 = "d9ae28962bf622f1139e2b438c6f69deb646d93a48ece783da80a082d607694a"
LARGE_ARTIFACT_SUFFIXES = (".def", ".gds", ".gds2", ".spef", ".v", ".odb", ".idb")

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

SKY130_TRACKS = (
    ("li1", 240, 480, 185, 370),
    ("met1", 185, 370, 185, 370),
    ("met2", 240, 480, 240, 480),
    ("met3", 370, 740, 370, 740),
    ("met4", 480, 960, 480, 960),
    ("met5", 185, 3330, 185, 3330),
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_case_dir(case_id: str, sr: Path = SR) -> Path | None:
    """Resolve case directory across $SR/cases/ibench/<case_id> and $SR/cases/<case_id>."""
    for candidate in (sr / "cases" / "ibench" / case_id, sr / "cases" / case_id):
        if (candidate / "manifest.json").is_file():
            return candidate
    return None


def resolve_case_inputs(case_id: str, sr: Path = SR) -> dict[str, Any]:
    """Resolve and verify all read-only input files from the case manifest (0 writes)."""
    case_dir = resolve_case_dir(case_id, sr=sr)
    if case_dir is None:
        return {"ok": False, "error": f"Manifest not found for case '{case_id}' under {sr / 'cases'}"}

    manifest_path = case_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = manifest.get("files", manifest)

    def _rel(key: str, fallback: str | None = None) -> str:
        val = files.get(key) or (files.get(fallback) if fallback else None)
        if not val:
            raise KeyError(f"Missing manifest field '{key}' in {manifest_path}")
        return str(val)

    netlist_rel = _rel("netlist", "verilog")
    tech_lef_rel = _rel("tech_lef")
    cell_lefs_rel = [str(x) for x in (files.get("cell_lefs") or files.get("lefs") or [])]
    libs_rel = [str(x) for x in (files.get("libs") or files.get("liberties") or [])]
    sdc_rel = _rel("sdc")
    config_dir_rel = str(manifest.get("config_dir", "config"))
    hmetis_rel = str((manifest.get("macro_placement") or {}).get("hmetis") or "")

    required_paths: list[tuple[str, Path]] = [
        ("manifest", manifest_path),
        ("netlist", case_dir / netlist_rel),
        ("tech_lef", case_dir / tech_lef_rel),
        ("sdc", case_dir / sdc_rel),
        ("flow_config", case_dir / config_dir_rel / "flow_config.json"),
        ("db_default_config", case_dir / config_dir_rel / "db_default_config.json"),
        ("pl_default_config", case_dir / config_dir_rel / "pl_default_config.json"),
    ]
    for i, r in enumerate(cell_lefs_rel):
        required_paths.append((f"cell_lef[{i}]", case_dir / r))
    for i, r in enumerate(libs_rel):
        required_paths.append((f"lib[{i}]", case_dir / r))
    if hmetis_rel:
        required_paths.append(("hmetis", case_dir / hmetis_rel))

    missing = [f"{role}:{p}" for role, p in required_paths if not p.is_file()]
    top_module = str(manifest.get("top") or manifest.get("top_module") or case_id)
    core_site = str(manifest.get("core_site") or ("unit" if "sky130" in case_id else "FreePDK45_38x28_10R_NP_162NW_34O"))
    clock_port = str(manifest.get("clock_port") or "clk")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", clock_port):
        clock_port = "clk"

    return {
        "ok": len(missing) == 0,
        "case_id": case_id,
        "case_dir": case_dir,
        "manifest": manifest,
        "top_module": top_module,
        "core_site": core_site,
        "clock_port": clock_port,
        "netlist_rel": netlist_rel,
        "tech_lef_rel": tech_lef_rel,
        "cell_lefs_rel": cell_lefs_rel,
        "libs_rel": libs_rel,
        "sdc_rel": sdc_rel,
        "config_dir_rel": config_dir_rel,
        "hmetis_rel": hmetis_rel,
        "missing": missing,
    }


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


def adapt_sweep_configs(
    case_config_dir: Path,
    work_config_dir: Path,
    *,
    run_spec: dict[str, Any],
    manifest: dict[str, Any],
) -> dict[str, Any]:
    """Copy case config/ into work/config/ and inject sweep target_density & thread budget cleanly."""
    if work_config_dir.exists():
        shutil.rmtree(work_config_dir)
    shutil.copytree(case_config_dir, work_config_dir)

    for cfg_path in sorted(work_config_dir.glob("*.json")):
        txt = cfg_path.read_text(encoding="utf-8")
        if txt:
            txt = (
                txt.replace("${RESULT_DIR}", "/work/result")
                .replace("${CONFIG_DIR}", "/work/config")
                .replace("$CONFIG_DIR", "/work/config")
            )
            cfg_path.write_text(txt, encoding="utf-8")

    pl_path = work_config_dir / "pl_default_config.json"
    pl_data = json.loads(pl_path.read_text(encoding="utf-8"))
    pl = pl_data["PL"]
    pl.pop("MP", None)  # Legacy MP block is invalid in pinned d9ae2896 iEDA build
    pl.setdefault("info_iter_num", 10)
    density_cfg = pl.setdefault("GP", {}).setdefault("Density", {})
    density_cfg.setdefault("is_adaptive_bin", 0)
    if isinstance(manifest.get("placement_profile"), dict):
        density_cfg.update(manifest["placement_profile"])

    params = run_spec.get("params") or {}
    budget = run_spec.get("budget") or {}
    density_cfg["target_density"] = float(params.get("target_density", density_cfg.get("target_density", 0.6)))
    pl["num_threads"] = int(budget.get("cpu_threads", pl.get("num_threads", 4)))
    pl_path.write_text(json.dumps(pl_data, indent=2) + "\n", encoding="utf-8")
    return {
        "target_density": density_cfg["target_density"],
        "bin_cnt_x": density_cfg.get("bin_cnt_x"),
        "bin_cnt_y": density_cfg.get("bin_cnt_y"),
        "num_threads": pl["num_threads"],
    }


def _tcl_db_preamble(
    *,
    tech_lef_mount: str,
    lef_mounts: list[str],
    lib_mounts: list[str],
    sdc_mount: str,
) -> list[str]:
    return [
        "flow_init -config /work/config/flow_config.json",
        "db_init -config /work/config/db_default_config.json",
        f"tech_lef_init -path {tech_lef_mount}",
        f"lef_init -path [list {' '.join(lef_mounts)}]",
        f"db_init -lib_path [list {' '.join(lib_mounts)}]",
        f"db_init -sdc_path {sdc_mount}",
    ]


def build_stage_tcl(
    stage: str,
    run_spec: dict[str, Any],
    *,
    tech_lef_mount: str,
    lef_mounts: list[str],
    lib_mounts: list[str],
    sdc_mount: str,
    netlist_mount: str,
    die_rect_um: list[float],
    core_rect_um: list[float],
    top_module: str,
    core_site: str,
    clock_port: str = "clk",
    io_rule: dict[str, Any] | None = None,
) -> str:
    """Build exact server-compatible iEDA Tcl for 'floorplan', 'macro_placement', or 'placement'."""
    pdk = str(run_spec.get("pdk", "nangate45")).lower()
    body = _tcl_db_preamble(
        tech_lef_mount=tech_lef_mount,
        lef_mounts=lef_mounts,
        lib_mounts=lib_mounts,
        sdc_mount=sdc_mount,
    )

    if stage == "floorplan":
        dx0, dy0, dx1, dy1 = die_rect_um
        cx0, cy0, cx1, cy1 = core_rect_um
        body.append(f"verilog_init -path {netlist_mount} -top {{{top_module}}}")
        if pdk == "sky130":
            body.append(
                f"init_floorplan -die_area {{{dx0} {dy0} {dx1} {dy1}}} "
                f"-core_area {{{cx0} {cy0} {cx1} {cy1}}} "
                f"-core_site {core_site} -io_site {core_site} -corner_site {core_site}"
            )
            for layer, xs, xstep, ys, ystep in SKY130_TRACKS:
                body.append(
                    f"gern_track -layer {layer} -x_start {xs} -x_step {xstep} -y_start {ys} -y_step {ystep}"
                )
            pin_layer = (io_rule or {}).get("layer", "met5")
            pin_w = int((io_rule or {}).get("width_dbu", 2000))
            pin_h = int((io_rule or {}).get("height_dbu", 2000))
        else:
            body.append(
                f"init_floorplan -die_area {{{dx0} {dy0} {dx1} {dy1}}} "
                f"-core_area {{{cx0} {cy0} {cx1} {cy1}}} -core_site {core_site}"
            )
            for layer, xs, xstep, ys, ystep in NANGATE45_TRACKS:
                body.append(
                    f"gern_track -layer {layer} -x_start {xs} -x_step {xstep} -y_start {ys} -y_step {ystep}"
                )
            pin_layer = (io_rule or {}).get("layer", "metal5")
            pin_w = int((io_rule or {}).get("width_dbu", 800))
            pin_h = int((io_rule or {}).get("height_dbu", 800))
        body.append(f"auto_place_pins -layer {pin_layer} -width {pin_w} -height {pin_h}")
        body.append(f"set_net -net_name {clock_port} -type CLOCK")
        body.append("def_save -path /work/result/floorplan.def")
        body.append('puts "SWEEP_STAGE_OK:floorplan"')
    elif stage == "macro_placement":
        body.extend([
            "def_init -path /work/result/floorplan.def",
            "init_pl -config /work/config/pl_default_config.json",
            "placer_run_mp",
            "def_save -path /work/result/macro_placement.def",
            'puts "SWEEP_STAGE_OK:macro_placement"',
        ])
    elif stage == "placement":
        body.extend([
            "def_init -path /work/result/macros_fixed.def",
            "run_placer -config /work/config/pl_default_config.json",
            "def_save -path /work/result/placement.def",
            "report_db -path /work/result/report/placement.rpt",
            'puts "SWEEP_STAGE_OK:placement"',
        ])
    else:
        raise ValueError(f"Unsupported sweep stage: {stage!r}")

    lines = ["if {[catch {", *body, "} msg]} {puts stderr $msg; exit 1}", "flow_exit", ""]
    return "\n".join(lines)


def build_sweep_tcl(
    run_spec: dict[str, Any],
    *,
    lef_mounts: list[str],
    lib_mounts: list[str],
    die_rect_um: list[float],
    core_rect_um: list[float],
    top_module: str,
    run_placement: bool = True,
    tech_lef_mount: str = "/reference/tech.lef",
    sdc_mount: str = "/reference/design.sdc",
    netlist_mount: str = "/reference/netlist.v",
    core_site: str | None = None,
    clock_port: str = "clk",
    io_rule: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Generate the per-stage Tcl script bundle for floorplan -> macro_placement -> placement."""
    pdk = str(run_spec.get("pdk", "nangate45")).lower()
    site = core_site or ("unit" if pdk == "sky130" else "FreePDK45_38x28_10R_NP_162NW_34O")
    stages = ["floorplan", "macro_placement"] + (["placement"] if run_placement else [])
    return {
        st: build_stage_tcl(
            st,
            run_spec,
            tech_lef_mount=tech_lef_mount,
            lef_mounts=lef_mounts,
            lib_mounts=lib_mounts,
            sdc_mount=sdc_mount,
            netlist_mount=netlist_mount,
            die_rect_um=die_rect_um,
            core_rect_um=core_rect_um,
            top_module=top_module,
            core_site=site,
            clock_port=clock_port,
            io_rule=io_rule,
        )
        for st in stages
    }


def _normalize_unplaced_def(artifact: Path) -> int:
    """Repair iDB orientation-less `+ UNPLACED ( -1 -1 ) ;` records before subsequent def_init."""
    text = artifact.read_text(encoding="utf-8", errors="replace")
    fixed, count = re.subn(r"\+ UNPLACED\s+\(\s*-1\s+-1\s*\)\s*(?=;)", "+ UNPLACED ", text)
    if count:
        artifact.write_text(fixed, encoding="utf-8")
    return count


def _rect_edge_distance(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    dx = max(0, max(a[0] - b[2], b[0] - a[2]))
    dy = max(0, max(a[1] - b[3], b[1] - a[3]))
    return (dx * dx + dy * dy) ** 0.5


def _freeze_macros_and_check_geometry(
    work: Path,
    case_dir: Path,
    manifest: dict[str, Any],
    core_rect_um: list[float],
) -> dict[str, Any]:
    """Freeze native MP macros to FIXED, restore (-1,-1) stdcell sentinels, and verify core/overlap/channel."""
    if str(SR) not in sys.path:
        sys.path.insert(0, str(SR))
    from macro_agent.def_validation import lef_cells, read_def  # noqa: E402

    fp_def = work / "result" / "floorplan.def"
    mp_def = work / "result" / "macro_placement.def"
    fixed_def = work / "result" / "macros_fixed.def"

    before = read_def(fp_def)
    native = read_def(mp_def)
    units = int(native["units"])
    cells: dict[str, Any] = {}
    for rel in manifest.get("cell_lefs", []):
        cells.update(lef_cells(case_dir / rel, units))

    expected_macros = sorted(
        (manifest.get("macro_placement") or {}).get("macros")
        or [n for n, c in before["components"].items() if cells.get(c["master"], {}).get("hard_macro")]
    )
    core_dbu = [round(x * units) for x in core_rect_um]

    errors: list[str] = []
    boxes: list[tuple[int, int, int, int, str]] = []
    sentinels: list[str] = []

    for name in expected_macros:
        after = native["components"].get(name)
        p = after["placement"] if after else None
        if not after or not p or p[0] not in ("PLACED", "FIXED"):
            errors.append(f"unplaced_macro:{name}")
            continue
        x, y = int(p[1]), int(p[2])
        w, h = cells[after["master"]]["size"]
        if p[3] in ("E", "W", "FE", "FW"):
            w, h = h, w
        box = (x, y, x + w, y + h, name)
        if not (core_dbu[0] <= x and core_dbu[1] <= y and x + w <= core_dbu[2] and y + h <= core_dbu[3]):
            errors.append(f"macro_outside_core:{name}")
        for prev in boxes:
            if min(box[2], prev[2]) > max(box[0], prev[0]) and min(box[3], prev[3]) > max(box[1], prev[1]):
                errors.append(f"macro_overlap:{name}:{prev[4]}")
        boxes.append(box)

    for name, bcomp in before["components"].items():
        if name not in expected_macros and bcomp["placement"] is None:
            acomp = native["components"].get(name)
            if acomp and acomp["placement"] == ["PLACED", -1, -1, "N"]:
                sentinels.append(name)

    min_channel_um: float | None = None
    if len(boxes) >= 2:
        dists = [
            _rect_edge_distance(boxes[i][:4], boxes[j][:4]) / float(units)
            for i in range(len(boxes))
            for j in range(i + 1, len(boxes))
        ]
        min_channel_um = round(min(dists), 4)

    text = mp_def.read_text(encoding="utf-8", errors="replace")
    expected_after = copy.deepcopy(native)
    for name in expected_macros:
        text, cnt = re.subn(
            r"(^\s*-\s+" + re.escape(name) + r"\s+[^\n]*?\+)\s+PLACED\b",
            r"\1 FIXED",
            text,
            count=1,
            flags=re.M,
        )
        if cnt == 1 and expected_after["components"][name]["placement"]:
            expected_after["components"][name]["placement"][0] = "FIXED"
    for name in sentinels:
        text, cnt = re.subn(
            r"(^\s*-\s+" + re.escape(name) + r"\s+[^\n]*?\+)\s+PLACED\s+\(\s*-1\s+-1\s*\)\s+N\b",
            r"\1 UNPLACED",
            text,
            count=1,
            flags=re.M,
        )
        if cnt == 1:
            expected_after["components"][name]["placement"] = None

    fixed_def.write_text(text, encoding="utf-8")
    if read_def(fixed_def) != expected_after:
        errors.append("macro_freeze_semantic_drift")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "units_dbu_per_micron": units,
        "macro_count": len(expected_macros),
        "macro_boxes_dbu": [list(b) for b in boxes],
        "actual_min_channel_um": min_channel_um,
        "restored_sentinels": len(sentinels),
    }


def _measure_post_placement_halo(
    pl_def: Path,
    case_dir: Path,
    manifest: dict[str, Any],
    macro_boxes_dbu: list[list[Any]],
    requested_halo_um: float,
) -> dict[str, Any]:
    """Measure actual minimum macro-to-stdcell clearance and halo intrusion count on placement.def."""
    if not pl_def.is_file() or not macro_boxes_dbu:
        return {"actual_min_halo_um": None, "halo_intrusion_count": None}
    if str(SR) not in sys.path:
        sys.path.insert(0, str(SR))
    from macro_agent.def_validation import lef_cells, read_def  # noqa: E402

    placed = read_def(pl_def)
    units = int(placed["units"])
    cells: dict[str, Any] = {}
    for rel in manifest.get("cell_lefs", []):
        cells.update(lef_cells(case_dir / rel, units))

    macro_names = {str(b[4]) for b in macro_boxes_dbu}
    m_rects = [(int(b[0]), int(b[1]), int(b[2]), int(b[3])) for b in macro_boxes_dbu]
    halo_dbu = round(requested_halo_um * units)

    min_dist_dbu: float | None = None
    intrusions = 0
    for name, comp in placed["components"].items():
        if name in macro_names:
            continue
        p = comp.get("placement")
        if not p or p[0] not in ("PLACED", "FIXED"):
            continue
        master_info = cells.get(comp["master"])
        if not master_info:
            continue
        x, y = int(p[1]), int(p[2])
        w, h = master_info["size"]
        c_rect = (x, y, x + w, y + h)
        d = min(_rect_edge_distance(c_rect, mr) for mr in m_rects)
        if min_dist_dbu is None or d < min_dist_dbu:
            min_dist_dbu = d
        if halo_dbu > 0 and d < halo_dbu - 1e-6:
            intrusions += 1

    return {
        "actual_min_halo_um": round(min_dist_dbu / float(units), 4) if min_dist_dbu is not None else None,
        "halo_intrusion_count": intrusions,
    }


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


def _run_bwrap_stage(
    *,
    stage: str,
    tcl_text: str,
    work: Path,
    case_dir: Path,
    hmetis_path: Path | None,
    threads: int,
    mem_gb: int,
    timeout_s: int,
) -> tuple[int, float, str, str]:
    """Run one isolated bwrap iEDA stage with strict CPU/RAM/timeout caps."""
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
        "--ro-bind", str(case_dir), "/reference",
        "--bind", str(work), "/work",
    ]
    if stage == "macro_placement" and hmetis_path is not None:
        binds += ["--ro-bind", str(hmetis_path), "/src/third_party/hmetis/hmetis2.0pre1"]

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

    def _set_limits() -> None:
        if resource is not None:
            limit = mem_gb * 1024 * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            resource.setrlimit(resource.RLIMIT_FSIZE, (1024 ** 3, 1024 ** 3))

    t0 = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, preexec_fn=_set_limits)
    dt = round(time.monotonic() - t0, 3)
    return proc.returncode, dt, (proc.stdout or ""), (proc.stderr or "")


def preflight_verify_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Pure read-only server preflight audit across all planned runs (0 bytes written)."""
    ieda_bin = RT / "iEDA"
    ieda_ok = ieda_bin.is_file()
    ieda_sha = sha256_file(ieda_bin) if ieda_ok else None
    bwrap_path = shutil.which("bwrap")
    timeout_path = shutil.which("timeout")

    cases_checked: dict[str, dict[str, Any]] = {}
    tcl_errors: list[str] = []

    for run_spec in runs:
        cid = str(run_spec["case_id"])
        if cid not in cases_checked:
            info = resolve_case_inputs(cid)
            cases_checked[cid] = {
                "ok": info["ok"],
                "case_dir": str(info.get("case_dir", "")),
                "top_module": info.get("top_module"),
                "core_site": info.get("core_site"),
                "clock_port": info.get("clock_port"),
                "hmetis_rel": info.get("hmetis_rel"),
                "missing": info.get("missing", [info.get("error", "unknown")]),
            }
            if info["ok"]:
                cases_checked[cid]["_info"] = info

        info_obj = cases_checked[cid].get("_info")
        if info_obj:
            core_rect = list(run_spec["derived_core_rect_um"])
            pad_x = max(2.0, core_rect[0])
            pad_y = max(2.0, core_rect[1])
            die_rect = [0.0, 0.0, round(core_rect[2] + pad_x, 4), round(core_rect[3] + pad_y, 4)]
            try:
                tcls = build_sweep_tcl(
                    run_spec,
                    tech_lef_mount="/reference/" + info_obj["tech_lef_rel"],
                    lef_mounts=["/reference/" + r for r in info_obj["cell_lefs_rel"]],
                    lib_mounts=["/reference/" + r for r in info_obj["libs_rel"]],
                    sdc_mount="/reference/" + info_obj["sdc_rel"],
                    netlist_mount="/reference/" + info_obj["netlist_rel"],
                    die_rect_um=die_rect,
                    core_rect_um=core_rect,
                    top_module=info_obj["top_module"],
                    core_site=info_obj["core_site"],
                    clock_port=info_obj["clock_port"],
                    io_rule=info_obj["manifest"].get("io_rule"),
                    run_placement=("placement" in run_spec.get("target_stages", [])),
                )
                if "placer_run_mp" not in tcls["macro_placement"] or "init_pl" not in tcls["macro_placement"]:
                    tcl_errors.append(f"{run_spec['run_id']}:missing_mp_commands")
            except Exception as exc:
                tcl_errors.append(f"{run_spec['run_id']}:{exc}")

    for v in cases_checked.values():
        v.pop("_info", None)

    all_cases_ok = bool(cases_checked) and all(v["ok"] for v in cases_checked.values())
    runtime_ok = bool(ieda_ok and ieda_sha == PINNED_IEDA_SHA256 and bwrap_path and timeout_path)
    return {
        "schema_version": "pd05-remote-preflight-v1",
        "zero_server_writes": True,
        "runtime": {
            "ieda_exists": ieda_ok,
            "ieda_sha256": ieda_sha,
            "ieda_sha256_match": (ieda_sha == PINNED_IEDA_SHA256),
            "bwrap_path": bwrap_path,
            "timeout_path": timeout_path,
        },
        "total_runs_checked": len(runs),
        "cases": cases_checked,
        "tcl_errors": tcl_errors,
        "safety_gates": check_server_safety_gates(),
        "all_preflight_checks_passed": bool(runtime_ok and all_cases_ok and not tcl_errors),
    }


def execute_single_run(run_spec: dict[str, Any], *, cleanup: bool = True) -> dict[str, Any]:
    """Execute one bwrap-isolated 3-stage sweep run under ~/pd01/sweep/<run_id>/."""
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
    info = resolve_case_inputs(case_id)
    if not info["ok"]:
        return {
            "schema_version": "pd05-sweep-run-receipt-v1",
            "run_id": run_id,
            "case_id": case_id,
            "is_live_server_result": True,
            "status": "INPUT_MANIFEST_MISSING",
            "error": info.get("error") or "; ".join(info.get("missing", [])),
            "executed_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        }

    case_dir: Path = info["case_dir"]
    manifest: dict[str, Any] = info["manifest"]
    work = SWEEP_ROOT / run_id
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    for sub in ("logs", "result/report", "result/pl", "result/cts", "result/no", "result/to", "result/rt", "result/drc", "result/timing"):
        (work / sub).mkdir(parents=True, exist_ok=True)

    cfg_applied = adapt_sweep_configs(
        case_dir / info["config_dir_rel"],
        work / "config",
        run_spec=run_spec,
        manifest=manifest,
    )

    core_rect = list(run_spec["derived_core_rect_um"])
    pad_x = max(2.0, core_rect[0])
    pad_y = max(2.0, core_rect[1])
    die_rect = [0.0, 0.0, round(core_rect[2] + pad_x, 4), round(core_rect[3] + pad_y, 4)]

    run_placement = "placement" in run_spec.get("target_stages", [])
    tcl_map = build_sweep_tcl(
        run_spec,
        tech_lef_mount="/reference/" + info["tech_lef_rel"],
        lef_mounts=["/reference/" + r for r in info["cell_lefs_rel"]],
        lib_mounts=["/reference/" + r for r in info["libs_rel"]],
        sdc_mount="/reference/" + info["sdc_rel"],
        netlist_mount="/reference/" + info["netlist_rel"],
        die_rect_um=die_rect,
        core_rect_um=core_rect,
        top_module=info["top_module"],
        core_site=info["core_site"],
        clock_port=info["clock_port"],
        io_rule=manifest.get("io_rule"),
        run_placement=run_placement,
    )

    budget = run_spec.get("budget", {})
    threads = int(budget.get("cpu_threads", 4))
    mem_gb = int(budget.get("memory_gb", 8))
    timeout_s = int(budget.get("timeout_s", 1200))
    hmetis_path = (case_dir / info["hmetis_rel"]) if info["hmetis_rel"] else None

    stage_seconds: dict[str, float] = {}
    log_chunks: list[str] = []
    last_rc = 0
    fp_ok = False
    mp_ok = False
    pl_ok = False
    macro_geom: dict[str, Any] = {}
    halo_geom: dict[str, Any] = {}
    failed_stage: str | None = None

    # Stage 1: floorplan
    rc, dt, out, err = _run_bwrap_stage(
        stage="floorplan",
        tcl_text=tcl_map["floorplan"],
        work=work,
        case_dir=case_dir,
        hmetis_path=None,
        threads=threads,
        mem_gb=mem_gb,
        timeout_s=min(300, timeout_s),
    )
    stage_seconds["floorplan"] = dt
    last_rc = rc
    log_chunks.append(f"=== STAGE floorplan (rc={rc}, {dt}s) ===\n{out}\n--- STDERR ---\n{err}")
    fp_def = work / "result" / "floorplan.def"
    fp_ok = rc == 0 and fp_def.is_file() and "SWEEP_STAGE_OK:floorplan" in out
    if fp_ok:
        _normalize_unplaced_def(fp_def)
    else:
        failed_stage = "floorplan"

    # Stage 2: macro_placement + independent geometry check + macro freeze
    if fp_ok:
        rc, dt, out, err = _run_bwrap_stage(
            stage="macro_placement",
            tcl_text=tcl_map["macro_placement"],
            work=work,
            case_dir=case_dir,
            hmetis_path=hmetis_path,
            threads=threads,
            mem_gb=mem_gb,
            timeout_s=timeout_s,
        )
        stage_seconds["macro_placement"] = dt
        last_rc = rc
        log_chunks.append(f"=== STAGE macro_placement (rc={rc}, {dt}s) ===\n{out}\n--- STDERR ---\n{err}")
        mp_def = work / "result" / "macro_placement.def"
        mp_raw_ok = rc == 0 and mp_def.is_file() and "SWEEP_STAGE_OK:macro_placement" in out
        if mp_raw_ok:
            macro_geom = _freeze_macros_and_check_geometry(work, case_dir, manifest, core_rect)
            mp_ok = bool(macro_geom.get("passed"))
            if not mp_ok:
                failed_stage = "macro_placement_legality"
        else:
            failed_stage = "macro_placement"

    # Stage 3: standard-cell placement
    if mp_ok and run_placement:
        rc, dt, out, err = _run_bwrap_stage(
            stage="placement",
            tcl_text=tcl_map["placement"],
            work=work,
            case_dir=case_dir,
            hmetis_path=None,
            threads=threads,
            mem_gb=mem_gb,
            timeout_s=timeout_s,
        )
        stage_seconds["placement"] = dt
        last_rc = rc
        log_chunks.append(f"=== STAGE placement (rc={rc}, {dt}s) ===\n{out}\n--- STDERR ---\n{err}")
        pl_def = work / "result" / "placement.def"
        pl_ok = rc == 0 and pl_def.is_file() and "SWEEP_STAGE_OK:placement" in out
        if pl_ok:
            halo_geom = _measure_post_placement_halo(
                pl_def,
                case_dir,
                manifest,
                macro_geom.get("macro_boxes_dbu", []),
                float((run_spec.get("params") or {}).get("macro_halo_um", 0.0)),
            )
        else:
            failed_stage = "placement"

    log_path = work / "run.log"
    log_path.write_text("\n".join(log_chunks) + "\n", encoding="utf-8")
    log_sha = sha256_file(log_path)

    pl_def = work / "result" / "placement.def"
    mp_def = work / "result" / "macro_placement.def"
    final_def = pl_def if pl_def.is_file() else (mp_def if mp_def.is_file() else None)
    def_sha = sha256_file(final_def) if final_def else None

    ipl_summary: dict[str, Any] = {}
    for rp in work.rglob("summary_report.txt"):
        ipl_summary = parse_ipl_summary_report(rp.read_text(encoding="utf-8", errors="replace"))
        break

    cleaned = cleanup_large_artifacts(work) if cleanup else []
    ok = fp_ok and mp_ok and (pl_ok if run_placement else True) and (ipl_summary.get("placement_checks_passed", True) is not False)
    dbu_per_um = int(macro_geom.get("units_dbu_per_micron") or (2000 if run_spec.get("pdk") == "nangate45" else 1000))
    hpwl_um = round(ipl_summary["hpwl_dbu"] / dbu_per_um, 4) if ipl_summary.get("hpwl_dbu") is not None else None
    wall_s = round(sum(stage_seconds.values()), 3)

    return {
        "schema_version": "pd05-sweep-run-receipt-v1",
        "run_id": run_id,
        "case_id": case_id,
        "pdk": run_spec.get("pdk"),
        "sweep_factor": run_spec.get("sweep_factor"),
        "params": run_spec.get("params"),
        "applied_pl_config": cfg_applied,
        "derived_core_rect_um": core_rect,
        "derived_die_rect_um": die_rect,
        "is_live_server_result": True,
        "evaluation_stage": "L2_std_placement_proxy" if pl_ok else "L1_real_macro_legal",
        "status": "PASS" if ok else ("TIMEOUT" if last_rc == 124 else "FAIL"),
        "failed_stage": failed_stage,
        "returncode": last_rc,
        "mp_failed": not mp_ok,
        "macro_geometry_audit": {
            "passed": macro_geom.get("passed"),
            "errors": macro_geom.get("errors", []),
            "actual_min_channel_um": macro_geom.get("actual_min_channel_um"),
            "actual_min_halo_um": halo_geom.get("actual_min_halo_um"),
            "halo_intrusion_count": halo_geom.get("halo_intrusion_count"),
        },
        "ipl_legality_violations": ipl_summary.get("total_legality_violations"),
        "hpwl_um": hpwl_um,
        "drc_violations": None,
        "wns_ns": None,
        "tns_ns": None,
        "stage_seconds": stage_seconds,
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
    ap.add_argument("--preflight-json", type=str, default=None)
    ap.add_argument("--run-json", type=str, default=None)
    ap.add_argument("--no-cleanup", action="store_true")
    args = ap.parse_args()

    if args.check_gates:
        print(json.dumps(check_server_safety_gates(), ensure_ascii=False))
        return

    if args.preflight_json is not None:
        runs = json.loads(args.preflight_json)
        print(json.dumps(preflight_verify_runs(runs), ensure_ascii=False))
        return

    raw = args.run_json if args.run_json else sys.stdin.read()
    run_spec = json.loads(raw)
    receipt = execute_single_run(run_spec, cleanup=not args.no_cleanup)
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == "__main__":
    main()
