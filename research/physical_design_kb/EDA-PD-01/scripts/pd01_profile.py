#!/usr/bin/env python3
"""Read-only server-side static physical feature extractor for EDA-PD-01 (E2).
Reuses $SR/macro_agent/{aes_netlist,def_validation,swerv_backend,netlist_check} without modifying them.
Writes ZERO bytes on the server; prints deterministic JSON to stdout.
"""
import hashlib
import json
import math
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path

SR = Path("/home/lxq_intern/ibench-demo/main-agent-remote-v1")
sys.path.insert(0, str(SR))

from macro_agent.aes_netlist import parse as parse_verilog  # noqa: E402
from macro_agent.def_validation import lef_cells, read_def  # noqa: E402
from macro_agent.netlist_check import liberty_bus_ports  # noqa: E402
from macro_agent.swerv_backend import cells_and_buses  # noqa: E402

TZ_CN = timezone(timedelta(hours=8))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def src_ref(path: Path) -> str:
    return f"{path} (sha256:{sha256_file(path)[:16]})"


def metric(value, unit, kind, source, reason=None):
    return {
        "value": value,
        "unit": unit,
        "kind": kind if value is not None else "unknown",
        "source": source,
        "reason": reason,
    }


def quantile_sorted(arr, q):
    if not arr:
        return 0
    idx = min(len(arr) - 1, max(0, math.ceil(q * len(arr)) - 1))
    return arr[idx]


def parse_sdc_clocks(sdc_path: Path):
    clocks = []
    for line in sdc_path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if s.startswith(("create_clock", "create_generated_clock")):
            clocks.append(s)
    return clocks


def compute_metrics_from_components_and_nets(
    case_id: str,
    components: dict,
    net_endpoint_lists,  # iterable of (multiplicity, list_of_(inst, pin))
    cells: dict,
    units: int,
    core_rect: list,
    sdc_path: Path,
    net_source: str,
    lef_sources: list,
    manifest_source: str,
    extra_core_rect: list = None,
):
    masters = Counter(components.values())
    missing_masters = sorted(set(masters) - set(cells))
    if missing_masters:
        raise ValueError(f"{case_id}: unresolved masters in LEF: {missing_masters[:10]}")

    macro_instances = {inst: m for inst, m in sorted(components.items()) if cells[m]["hard_macro"]}
    macro_master_counts = Counter(macro_instances.values())

    macro_sizes_by_master = {}
    for m in sorted(macro_master_counts):
        w_dbu, h_dbu = cells[m]["size"]
        w_um = round(w_dbu / units, 6)
        h_um = round(h_dbu / units, 6)
        macro_sizes_by_master[m] = {
            "count": macro_master_counts[m],
            "width_um": w_um,
            "height_um": h_um,
            "area_um2": round(w_um * h_um, 6),
        }

    stdcell_area = 0.0
    macro_area = 0.0
    for m, cnt in masters.items():
        w_um = cells[m]["size"][0] / units
        h_um = cells[m]["size"][1] / units
        a = w_um * h_um * cnt
        if cells[m]["hard_macro"]:
            macro_area += a
        else:
            stdcell_area += a

    stdcell_area = round(stdcell_area, 6)
    macro_area = round(macro_area, 6)
    core_w = round(core_rect[2] - core_rect[0], 6)
    core_h = round(core_rect[3] - core_rect[1], 6)
    core_area = round(core_w * core_h, 6)

    macro_area_ratio = round(macro_area / core_area, 6) if core_area > 0 else None
    nominal_util = round((stdcell_area + macro_area) / core_area, 6) if core_area > 0 else None
    free_for_std = core_area - macro_area
    stdcell_util_excl = round(stdcell_area / free_for_std, 6) if free_for_std > 0 else None
    stdcell_util_reason = None if free_for_std > 0 else "core_area <= macro_area"

    macro_set = set(macro_instances.keys())
    degrees = []
    total_nets = 0
    macro_pin_nets_total = 0
    per_macro_nets = {inst: 0 for inst in sorted(macro_set)}
    macro_macro_shared_nets = 0

    for mult, endpoints in net_endpoint_lists:
        deg = len(endpoints)
        total_nets += mult
        degrees.extend([deg] * mult)
        touched_macros = {inst for inst, _pin in endpoints if inst in macro_set}
        if touched_macros:
            macro_pin_nets_total += mult
            for m_inst in touched_macros:
                per_macro_nets[m_inst] += mult
            if len(touched_macros) >= 2:
                macro_macro_shared_nets += mult

    degrees.sort()
    lef_src_str = "; ".join(lef_sources)
    sdc_src_str = src_ref(sdc_path)
    clocks = parse_sdc_clocks(sdc_path)

    metrics = {
        "instances": metric(len(components), "count", "measured", net_source),
        "stdcells": metric(len(components) - len(macro_instances), "count", "measured", f"{net_source}; {lef_src_str}"),
        "hard_macros": metric(len(macro_instances), "count", "measured", f"{net_source}; {lef_src_str}"),
        "macro_masters": metric(macro_instances, "instance->master", "measured", f"{net_source}; {lef_src_str}"),
        "macro_sizes": metric(macro_sizes_by_master, "um / um^2", "measured", lef_src_str),
        "stdcell_area": metric(stdcell_area, "um^2", "measured", f"{net_source}; {lef_src_str}"),
        "macro_area": metric(macro_area, "um^2", "measured", f"{net_source}; {lef_src_str}"),
        "core_area": metric(core_area, "um^2", "declared", manifest_source,
                            reason=f"core_area_microns={core_rect} ({core_w} x {core_h} um)"),
        "macro_area_ratio": metric(macro_area_ratio, "ratio", "estimated", f"{net_source}; {lef_src_str}; {manifest_source}",
                                   reason="macro_area / core_area; ignores routing halo/blockages"),
        "nominal_utilization": metric(nominal_util, "ratio", "estimated", f"{net_source}; {lef_src_str}; {manifest_source}",
                                      reason="(stdcell_area + macro_area) / core_area; ignores row/site/blockage availability"),
        "stdcell_util_excl_macro": metric(stdcell_util_excl, "ratio", "estimated", f"{net_source}; {lef_src_str}; {manifest_source}",
                                          reason=stdcell_util_reason or "stdcell_area / (core_area - macro_area); ignores halo/blockages"),
        "nets": metric(total_nets, "count", "measured", net_source),
        "net_degree_p50": metric(quantile_sorted(degrees, 0.50), "endpoints/net", "measured", net_source),
        "net_degree_p95": metric(quantile_sorted(degrees, 0.95), "endpoints/net", "measured", net_source),
        "net_degree_max": metric(max(degrees, default=0), "endpoints/net", "measured", net_source),
        "macro_pin_nets": metric({"total": macro_pin_nets_total, "per_macro": per_macro_nets}, "count", "measured", net_source),
        "macro_macro_shared_nets": metric(macro_macro_shared_nets, "count", "measured", net_source),
        "clock_statements": metric(clocks, "sdc_commands", "declared", sdc_src_str),
        "timing": metric(None, None, "unknown", None, reason="static input profile; no physical implementation evaluated"),
        "congestion": metric(None, None, "unknown", None, reason="static input profile; no physical implementation evaluated"),
        "power": metric(None, None, "unknown", None, reason="static input profile; no physical implementation evaluated"),
    }

    if extra_core_rect is not None:
        ew = round(extra_core_rect[2] - extra_core_rect[0], 6)
        eh = round(extra_core_rect[3] - extra_core_rect[1], 6)
        e_area = round(ew * eh, 6)
        metrics["adapted_1p6x_core_area"] = metric(
            e_area, "um^2", "declared", manifest_source,
            reason=f"1.6x scaled bringup core_area_microns={extra_core_rect} ({ew} x {eh} um)",
        )
        metrics["adapted_1p6x_macro_area_ratio"] = metric(
            round(macro_area / e_area, 6), "ratio", "estimated", f"{net_source}; {manifest_source}",
            reason="macro_area / adapted_1p6x_core_area",
        )
        metrics["adapted_1p6x_nominal_utilization"] = metric(
            round((stdcell_area + macro_area) / e_area, 6), "ratio", "estimated", f"{net_source}; {manifest_source}",
            reason="(stdcell_area + macro_area) / adapted_1p6x_core_area; ignores rows/blockages",
        )
        metrics["adapted_1p6x_stdcell_util_excl_macro"] = metric(
            round(stdcell_area / (e_area - macro_area), 6), "ratio", "estimated", f"{net_source}; {manifest_source}",
            reason="stdcell_area / (adapted_1p6x_core_area - macro_area)",
        )

    return metrics, macro_instances


def profile_registered_case(case_id: str, root: Path, units: int):
    mp = root / "manifest.json"
    m = json.loads(mp.read_text(encoding="utf-8"))
    net_path = root / m["netlist"]
    sdc_path = root / m["sdc"]
    lef_paths = [root / p for p in m["cell_lefs"]]

    if "expected_macro_masters" in m:
        cells, buses = cells_and_buses(root, m)
        # cells_and_buses uses 2000 dbu/um; reload with target units for consistency
        if units != 2000:
            cells = {}
            for lp in lef_paths:
                cells.update(lef_cells(lp, units))
    else:
        cells = {}
        for lp in lef_paths:
            cells.update(lef_cells(lp, units))
        buses = liberty_bus_ports(root / m["sram_bus_lib"]) if "sram_bus_lib" in m else None

    parsed = parse_verilog(net_path, buses)
    net_items = ((mult, part) for part, mult in parsed["partitions"].items())

    metrics, macro_instances = compute_metrics_from_components_and_nets(
        case_id=case_id,
        components=parsed["components"],
        net_endpoint_lists=net_items,
        cells=cells,
        units=units,
        core_rect=m["core_area_microns"],
        sdc_path=sdc_path,
        net_source=src_ref(net_path),
        lef_sources=[src_ref(p) for p in lef_paths],
        manifest_source=src_ref(mp),
    )

    # Manifest consistency checks
    checks = []
    if "expected_instances" in m:
        ok = len(parsed["components"]) == m["expected_instances"]
        checks.append({"check": "instances_vs_expected_instances", "expected": m["expected_instances"], "actual": len(parsed["components"]), "passed": ok})
    if "expected_macro_masters" in m:
        ok = macro_instances == m["expected_macro_masters"]
        checks.append({"check": "macro_masters_vs_expected", "expected": m["expected_macro_masters"], "actual": macro_instances, "passed": ok})
    if "macro_placement" in m and "macros" in m["macro_placement"]:
        ok = sorted(macro_instances.keys()) == sorted(m["macro_placement"]["macros"])
        checks.append({"check": "macro_names_vs_manifest", "expected": sorted(m["macro_placement"]["macros"]), "actual": sorted(macro_instances.keys()), "passed": ok})

    if any(not c["passed"] for c in checks):
        raise ValueError(f"{case_id} manifest consistency check failed: {checks}")

    return {
        "schema_version": "pd01-profile-v1",
        "case_id": case_id,
        "status": "observed",
        "source_mode": "verilog_netlist_and_lef_sdc",
        "collected_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "top": parsed["design"],
        "units_dbu_per_micron": units,
        "manifest_consistency_checks": checks,
        "metrics": metrics,
    }


def profile_bp_fe():
    """bp_fe Verilog netlist is missing under /home/lxq_intern; compute verified profile from
    frozen native import DEF (runs/structural-bp_fe/import.def) + SHA-256-matched Nangate45 LEFs & SDC.
    Explicitly flags source_mode and input_netlist_missing.
    """
    mp = SR / "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/manifest.json"
    m = json.loads(mp.read_text(encoding="utf-8"))
    import_def = SR / "runs/structural-bp_fe/import.def"
    sdc_path = SR / "runs/hold-calibration-20261115-v1/references/bp_fe/sdc/design.sdc"
    lef_paths = [
        SR / "runs/hold-calibration-20261115-v1/references/bp_fe/pdk/lef/NangateOpenCellLibrary.macro.mod.lef",
        SR / "qualification-evidence/catalog-v1/pdks/nangate45/lef/fakeram45_512x64.lef",
        SR / "qualification-evidence/catalog-v1/pdks/nangate45/lef/fakeram45_64x7.lef",
        SR / "qualification-evidence/catalog-v1/pdks/nangate45/lef/fakeram45_64x96.lef",
    ]
    d = read_def(import_def)
    units = d["units"]
    cells = {}
    for lp in lef_paths:
        cells.update(lef_cells(lp, units))

    components = {inst: c["master"] for inst, c in d["components"].items()}
    net_items = ((1, terms) for terms in d["nets"].values())

    orig_core = m["floorplan_adaptation"]["original"]["core"]
    adapted_core = m["core_area_microns"]

    metrics, macro_instances = compute_metrics_from_components_and_nets(
        case_id="bp_fe",
        components=components,
        net_endpoint_lists=net_items,
        cells=cells,
        units=units,
        core_rect=orig_core,
        sdc_path=sdc_path,
        net_source=src_ref(import_def),
        lef_sources=[src_ref(p) for p in lef_paths],
        manifest_source=src_ref(mp),
        extra_core_rect=adapted_core,
    )

    checks = [
        {"check": "instances_vs_expected_instances", "expected": m["expected_instances"], "actual": len(components), "passed": len(components) == m["expected_instances"]},
        {"check": "macro_masters_vs_expected", "expected": m["expected_macro_masters"], "actual": macro_instances, "passed": macro_instances == m["expected_macro_masters"]},
    ]
    if any(not c["passed"] for c in checks):
        raise ValueError(f"bp_fe manifest consistency check failed: {checks}")

    return {
        "schema_version": "pd01-profile-v1",
        "case_id": "bp_fe",
        "status": "observed_from_import_def",
        "source_mode": "imported_def_fallback_verilog_missing",
        "source_caveat": "bp_fe Verilog netlist is not retained under /home/lxq_intern; metrics computed from hash-verified runs/structural-bp_fe/import.def (source-proof passed) + SHA-256-matched Nangate45 LEFs and SDC.",
        "collected_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "top": d["design"],
        "units_dbu_per_micron": units,
        "manifest_consistency_checks": checks,
        "metrics": metrics,
    }


def main():
    avail = subprocess.check_output(["bash", "-c", "df -BG --output=avail /home | tail -1"], text=True).strip()
    pd01_du = subprocess.check_output(["bash", "-c", "du -sh ~/pd01"], text=True).strip()

    profiles = [
        profile_registered_case("sky130_sram_pair", SR / "cases/sky130_sram_pair", units=1000),
        profile_registered_case("tinyram", SR / "cases/ibench/tinyram", units=2000),
        profile_registered_case("swerv_nangate45", SR / "cases/ibench/swerv_nangate45", units=2000),
        profile_bp_fe(),
    ]
    print(json.dumps({
        "server_disk_avail": avail,
        "server_pd01_du": pd01_du,
        "profiles": profiles,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
