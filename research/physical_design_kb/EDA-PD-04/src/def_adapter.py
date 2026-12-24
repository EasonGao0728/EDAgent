"""Adapters converting toy JSON, real DEF+size maps, and PD-01 profiles into pd04-layout-state-v1."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import re
from pathlib import Path
from typing import Any


def _extract_def_section(text: str, name: str) -> list[str]:
    found = re.search(rf"^{name}\s+(\d+)\s*;(.*?)^END {name}\s*$", text, re.M | re.S)
    if not found:
        optional = {"NETS", "PINS", "SPECIALNETS", "BLOCKAGES", "REGIONS", "GROUPS", "VIAS"}
        if name in optional and not re.search(rf"^{name}\b", text, re.M):
            return []
        raise ValueError(f"Missing DEF section: {name}")
    rows = re.findall(r"^\s*-\s+(.*?)\s*;", found[2], re.M | re.S)
    if len(rows) != int(found[1]):
        raise ValueError(f"DEF section count mismatch: {name} (declared={found[1]}, found={len(rows)})")
    return rows


def parse_def_basic(def_path: Path) -> dict[str, Any]:
    """Parse flat DEF sections needed for standalone geometry and iEDA-parity checks."""
    text = def_path.read_text(encoding="utf-8", errors="replace")
    if not re.search(r"END DESIGN\s*$", text):
        raise ValueError("Incomplete DEF: missing END DESIGN")
    design_m = re.search(r"^DESIGN\s+(\S+)\s*;", text, re.M)
    units_m = re.search(r"UNITS DISTANCE MICRONS (\d+)\s*;", text)
    if not design_m or not units_m:
        raise ValueError("Missing DESIGN or UNITS DISTANCE MICRONS in DEF")
    die_m = re.search(r"DIEAREA\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*;", text)

    components: dict[str, dict[str, Any]] = {}
    for row in _extract_def_section(text, "COMPONENTS"):
        toks = row.split()
        name, master = toks[0], toks[1]
        if name in components:
            raise ValueError(f"Duplicate DEF component: {name}")
        place_m = re.search(r"\+\s+(PLACED|FIXED|COVER)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+(\S+)", row)
        components[name] = {
            "master": master,
            "placement": [place_m[1], int(place_m[2]), int(place_m[3]), place_m[4]] if place_m else None,
        }

    rows_parsed = []
    for raw_row in re.findall(r"^ROW\s+([^;]+);", text, re.M):
        norm = " ".join(raw_row.split())
        m = re.fullmatch(r"(\S+) (\S+) (-?\d+) (-?\d+) (\S+) DO (\d+) BY (\d+) STEP (\d+) (\d+)", norm)
        if not m or int(m[7]) != 1 or int(m[9]) != 0:
            raise ValueError(f"Unsupported DEF ROW geometry: {norm}")
        rows_parsed.append({
            "name": m[1],
            "site": m[2],
            "x": int(m[3]),
            "y": int(m[4]),
            "orient": m[5],
            "count": int(m[6]),
            "step": int(m[8]),
        })

    blockages: list[dict[str, Any]] = []
    for idx, brow in enumerate(_extract_def_section(text, "BLOCKAGES")):
        btype = "placement" if brow.strip().startswith("PLACEMENT") else ("routing" if brow.strip().startswith("LAYER") else "macro")
        for ridx, rect in enumerate(re.findall(r"RECT\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)", brow)):
            blockages.append({"id": f"def_blk_{idx}_{ridx}", "type": btype, "rect": [int(v) for v in rect]})

    for sec_name, btype in (("REGIONS", "region"), ("GROUPS", "group")):
        for idx, srow in enumerate(_extract_def_section(text, sec_name)):
            rects = re.findall(r"\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)", srow)
            if rects:
                for ridx, rect in enumerate(rects):
                    blockages.append({"id": f"def_{btype}_{idx}_{ridx}", "type": btype, "rect": [int(v) for v in rect]})
            else:
                blockages.append({"id": f"def_{btype}_{idx}", "type": btype, "rect": [0, 0, 1, 1]})

    nets = []
    for row in _extract_def_section(text, "NETS"):
        name = row.split()[0]
        eps = [{"inst": inst, "pin": pin} for inst, pin in sorted(re.findall(r"\(\s*(\S+)\s+(\S+)\s*\)", row.split("+", 1)[0]))]
        nets.append({"id": name, "weight": 1.0, "endpoints": eps})

    ports = []
    for row in _extract_def_section(text, "PINS"):
        pname = row.split()[0]
        pm = re.search(r"\+\s+(?:FIXED|PLACED|COVER)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)", row)
        if pm:
            ports.append({"id": pname, "x": int(pm[1]), "y": int(pm[2])})

    return {
        "design": design_m[1],
        "units": int(units_m[1]),
        "die": [int(v) for v in die_m.groups()] if die_m else None,
        "components": components,
        "rows": rows_parsed,
        "blockages": blockages,
        "nets": nets,
        "ports": ports,
    }


def infer_stdcell_widths_from_def(parsed_def: dict[str, Any], macro_masters: set[str], fallback_widths: dict[str, int] | None = None) -> dict[str, int]:
    """Deterministically infer standard-cell master widths (in DBU) from packed DEF rows."""
    by_y: dict[int, list[tuple[int, str]]] = {}
    all_std_masters: set[str] = set()
    for c in parsed_def["components"].values():
        if c["master"] in macro_masters or not c["placement"]:
            continue
        all_std_masters.add(c["master"])
        _, x, y, _ = c["placement"]
        by_y.setdefault(y, []).append((x, c["master"]))

    widths: dict[str, int] = dict(fallback_widths or {})
    for y, items in sorted(by_y.items()):
        items.sort()
        for i in range(len(items) - 1):
            x1, m1 = items[i]
            x2, _ = items[i + 1]
            dx = x2 - x1
            if 0 < dx < 15000 and m1 not in widths:
                widths[m1] = dx
    return widths


def def_to_layout_state(
    def_path: Path,
    *,
    case_id: str,
    evaluation_stage: str,
    core_rect_um: list[float],
    macro_sizes_um: dict[str, tuple[float, float]],
    macro_pin_sides: dict[str, list[str]] | None = None,
    fallback_stdcell_widths_dbu: dict[str, int] | None = None,
    stdcell_height_dbu: int = 2800,
    site_name: str = "FreePDK45_38x28_10R_NP_162NW_34O",
    site_wh_dbu: tuple[int, int] = (380, 2800),
    include_nets: bool = False,
) -> dict[str, Any]:
    """Convert a parsed DEF + macro LEF sizes into canonical pd04-layout-state-v1 (in DBU)."""
    parsed = parse_def_basic(def_path)
    dbu = parsed["units"]
    conv_um = lambda v: int((Decimal(str(v)) * dbu).to_integral_value(rounding=ROUND_HALF_UP))
    core_dbu = [conv_um(v) for v in core_rect_um]
    macro_masters = set(macro_sizes_um.keys())
    std_widths = infer_stdcell_widths_from_def(parsed, macro_masters, fallback_stdcell_widths_dbu)

    macros = []
    stdcells = []
    inst_masters = {}
    fixed_pos = {}
    macro_pos = {}

    for name, comp in sorted(parsed["components"].items()):
        master = comp["master"]
        inst_masters[name] = master
        pl = comp["placement"]
        status = pl[0] if pl else "UNPLACED"
        x, y, ori = (pl[1], pl[2], pl[3]) if pl else (None, None, "N")
        if master in macro_masters:
            mw, mh = [conv_um(v) for v in macro_sizes_um[master]]
            entry: dict[str, Any] = {
                "id": name,
                "master": master,
                "x": x,
                "y": y,
                "width": mw,
                "height": mh,
                "orientation": ori,
                "status": status,
                "fixed": status == "FIXED",
            }
            if macro_pin_sides and name in macro_pin_sides:
                entry["pin_sides"] = macro_pin_sides[name]
            elif macro_pin_sides and master in macro_pin_sides:
                entry["pin_sides"] = macro_pin_sides[master]
            macros.append(entry)
            if pl:
                macro_pos[name] = {"x": x, "y": y, "orientation": ori}
                if status == "FIXED":
                    fixed_pos[name] = {"x": x, "y": y, "orientation": ori}
        else:
            sw = std_widths.get(master, site_wh_dbu[0] * 2)
            stdcells.append({
                "id": name,
                "master": master,
                "x": x,
                "y": y,
                "width": sw,
                "height": stdcell_height_dbu,
                "orientation": ori,
                "status": status,
                "site": site_name,
                "is_filler": "FILL" in master.upper(),
            })

    net_sig = hashlib.sha256(json.dumps(parsed["nets"], sort_keys=True).encode("utf-8")).hexdigest()
    return {
        "schema_version": "pd04-layout-state-v1",
        "case_id": case_id,
        "state_id": hashlib.sha256(def_path.read_bytes()).hexdigest()[:24],
        "evaluation_stage": evaluation_stage,
        "units": {"distance_unit": "dbu", "dbu_per_micron": dbu},
        "core_rect": core_dbu,
        "die_rect": parsed["die"],
        "site": {"name": site_name, "width": site_wh_dbu[0], "height": site_wh_dbu[1]},
        "rows": parsed["rows"],
        "macros": macros,
        "stdcells": stdcells,
        "blockages": parsed["blockages"],
        "ports": parsed["ports"],
        "nets": parsed["nets"] if include_nets else [],
        "baseline_snapshot": {
            "instance_masters": inst_masters,
            "fixed_positions": fixed_pos,
            "macro_positions": macro_pos,
            "net_signature": net_sig,
            "top_pin_names": sorted(p["id"] for p in parsed["ports"]),
        },
    }


def toy_case_to_layout_state(toy_case: dict[str, Any]) -> dict[str, Any]:
    """Convert an EDAgent L0 toy fixture (connected_groups / blocked_channel) into pd04-layout-state-v1."""
    core = toy_case["core"]
    core_rect = [core["x"], core["y"], core["x"] + core["width"], core["y"] + core["height"]]
    macros = []
    macro_pos = {}
    fixed_pos = {}
    inst_masters = {}
    for m in toy_case["macros"]:
        is_fixed = bool(m.get("fixed", False))
        ori = m.get("orientation", "R0")
        macros.append({
            "id": m["id"],
            "master": "TOY_MACRO",
            "x": m["x"],
            "y": m["y"],
            "width": m["width"],
            "height": m["height"],
            "orientation": ori,
            "status": "FIXED" if is_fixed else "PLACED",
            "fixed": is_fixed,
            "allowed_orientations": m.get("allowed_orientations", ["R0"]),
        })
        inst_masters[m["id"]] = "TOY_MACRO"
        macro_pos[m["id"]] = {"x": m["x"], "y": m["y"], "orientation": ori}
        if is_fixed:
            fixed_pos[m["id"]] = {"x": m["x"], "y": m["y"], "orientation": ori}

    blockages = [
        {"id": f"blk_{i}", "type": "placement", "rect": [b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"]]}
        for i, b in enumerate(toy_case.get("blockages", []))
    ]
    nets = [
        {
            "id": n.get("id", f"net_{i}"),
            "weight": n.get("weight", 1.0),
            "endpoints": [{"inst": node, "pin": None} for node in n["nodes"]],
        }
        for i, n in enumerate(toy_case.get("nets", []))
    ]
    return {
        "schema_version": "pd04-layout-state-v1",
        "case_id": toy_case["case_id"],
        "evaluation_stage": "L0_toy_geometry",
        "units": {"distance_unit": "grid_unit", "dbu_per_micron": None},
        "core_rect": core_rect,
        "die_rect": core_rect,
        "macros": macros,
        "stdcells": [],
        "blockages": blockages,
        "ports": [{"id": p["id"], "x": p["x"], "y": p["y"]} for p in toy_case.get("ports", [])],
        "nets": nets,
        "baseline_snapshot": {
            "instance_masters": inst_masters,
            "fixed_positions": fixed_pos,
            "macro_positions": macro_pos,
        },
    }


def pd01_profile_to_layout_state(
    profile: dict[str, Any],
    inputs: dict[str, Any],
    *,
    adapted_1p6x: bool = False,
) -> dict[str, Any]:
    """Convert an EDA-PD-01 static profile + inputs manifest into pd04-layout-state-v1 (pre-placement area/aspect check)."""
    cid = profile["case_id"]
    ms = inputs.get("manifest_summary", {})
    fa = ms.get("floorplan_adaptation")
    if fa and not adapted_1p6x:
        core = list(fa["original"]["core"])
        die = list(fa["original"]["die"])
    else:
        core = list(ms["core_area_microns"])
        die = list(ms["die_area_microns"])

    metrics = profile["metrics"]
    macro_masters = metrics["macro_masters"]["value"]
    macro_sizes = metrics["macro_sizes"]["value"]
    macros = []
    for mid, master in sorted(macro_masters.items()):
        sz = macro_sizes[master]
        macros.append({
            "id": mid,
            "master": master,
            "x": None,
            "y": None,
            "width": sz["width_um"],
            "height": sz["height_um"],
            "orientation": "N",
            "status": "UNPLACED",
            "fixed": False,
        })

    return {
        "schema_version": "pd04-layout-state-v1",
        "case_id": f"{cid}_1p6x" if adapted_1p6x else cid,
        "evaluation_stage": "L1_real_macro_legal",
        "units": {"distance_unit": "um", "dbu_per_micron": profile["units_dbu_per_micron"]},
        "core_rect": core,
        "die_rect": die,
        "macros": macros,
        "stdcells": [],
        "stdcell_total_area": metrics["stdcell_area"]["value"],
        "blockages": [],
        "ports": [],
        "nets": [],
    }


def parse_ieda_ipl_summary(text: str) -> dict[str, Any]:
    """Parse native iEDA iPL summary_report.txt table identically to ieda_runtime.py."""
    fields = {k.strip(): v.strip() for k, v in re.findall(r"^\|\s*([^|]+)\|\s*([^|]+)\|", text, re.M)}
    check_keys = [
        "Core Range Violated Count",
        "Row/Site Alignment Violated Count",
        "Power Alignment Violated Count",
        "Overlap Violated Count",
    ]
    violations = {k: int(fields[k]) for k in check_keys}
    return {
        "instances": int(fields["Instances Count"]),
        "nets": int(fields["Nets Count"]),
        "hard_macros": int(fields["- Macro Count"]),
        "hpwl_dbu": int(fields["Total HPWL"]),
        "violations": violations,
        "placement_checks_passed": all(v == 0 for v in violations.values()),
    }
