"""Standalone, deterministic, fail-closed ModelSpec geometry checker for EDA-PD-04."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import math
from pathlib import Path
from typing import Any, Callable

from rule_registry import (
    CONFLICT_POLICY,
    ModelSpecValidationError,
    SUPPORTED_METRICS_BY_STAGE,
    load_rules_catalog,
    validate_spec_fail_closed,
)
from schema_validator import load_schema, validate_against_schema

ROOT = Path(__file__).resolve().parents[1]

VALID_DEF_ORIENTS = {"N", "S", "E", "W", "FN", "FS", "FE", "FW"}
PIN_SIDE_TRANSFORM: dict[str, dict[str, str]] = {
    "N": {"N": "N", "S": "S", "E": "E", "W": "W"},
    "S": {"N": "S", "S": "N", "E": "W", "W": "E"},
    "FN": {"N": "N", "S": "S", "E": "W", "W": "E"},
    "FS": {"N": "S", "S": "N", "E": "E", "W": "W"},
    "W": {"N": "W", "S": "E", "E": "N", "W": "S"},
    "E": {"N": "E", "S": "W", "E": "S", "W": "N"},
    "FW": {"N": "W", "S": "E", "E": "S", "W": "N"},
    "FE": {"N": "E", "S": "W", "E": "N", "W": "S"},
}
ROW_COMPAT_ORIENTS: dict[str, set[str]] = {
    "N": {"N", "FN"},
    "FN": {"N", "FN"},
    "S": {"S", "FS"},
    "FS": {"S", "FS"},
    "E": {"E", "FE"},
    "FE": {"E", "FE"},
    "W": {"W", "FW"},
    "FW": {"W", "FW"},
}


def _is_finite_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _norm_orient(orient: str | None, stage: str) -> str:
    o = orient or ("R0" if stage == "L0_toy_geometry" else "N")
    return "N" if (o == "R0" and stage == "L0_toy_geometry") else o


def _oriented_dims(w: int | float, h: int | float, orient: str) -> tuple[int | float, int | float]:
    return (h, w) if orient in {"E", "W", "FE", "FW"} else (w, h)


def _transform_pin(px: int | float, py: int | float, w: int | float, h: int | float, orient: str) -> tuple[int | float, int | float]:
    return {
        "N": (px, py),
        "S": (w - px, h - py),
        "FN": (w - px, py),
        "FS": (px, h - py),
        "W": (h - py, px),
        "E": (py, w - px),
        "FW": (h - py, w - px),
        "FE": (py, px),
    }[orient]


def _to_canon(val: int | float, from_unit: str | None, spec_units: dict[str, Any], stage: str) -> int | float:
    if not _is_finite_num(val):
        raise ValueError(f"non-finite numeric coordinate: {val!r}")
    if stage == "L0_toy_geometry":
        return float(val)
    dbu = spec_units["dbu_per_micron"]
    unit = from_unit or spec_units["distance_unit"]
    if unit == "dbu":
        d = Decimal(str(val))
        if d != d.to_integral_value():
            raise ValueError(f"DBU value must be exact integer, got {val!r}")
        return int(d)
    if unit == "um":
        return int((Decimal(str(val)) * dbu).to_integral_value(rounding=ROUND_HALF_UP))
    raise ValueError(f"cannot convert unit {unit!r} at stage {stage}")


def _to_um_or_grid(val_canon: int | float, spec_units: dict[str, Any], stage: str) -> float:
    return float(val_canon) if stage == "L0_toy_geometry" else float(val_canon) / float(spec_units["dbu_per_micron"])


def _area_to_canon(area_val: float, from_unit: str, spec_units: dict[str, Any], stage: str) -> float:
    if stage == "L0_toy_geometry" or from_unit == "dbu":
        return float(area_val)
    dbu = spec_units["dbu_per_micron"]
    return float(Decimal(str(area_val)) * dbu * dbu)


def _eps(stage: str) -> float:
    return 1e-9 if stage == "L0_toy_geometry" else 0.0


def _is_aligned(val: int | float, origin: int | float, step: int | float, stage: str) -> bool:
    if stage == "L0_toy_geometry":
        return abs((val - origin) / step - round((val - origin) / step)) <= 1e-7
    return (val - origin) % step == 0


def _gap_xy(a: tuple[Any, Any, Any, Any], b: tuple[Any, Any, Any, Any]) -> tuple[Any, Any]:
    return max(a[0], b[0]) - min(a[2], b[2]), max(a[1], b[1]) - min(a[3], b[3])


def _boxes_overlap_open(a: tuple[Any, Any, Any, Any], b: tuple[Any, Any, Any, Any], eps: float) -> bool:
    dx, dy = _gap_xy(a, b)
    return dx < -eps and dy < -eps


def _box_inside(inner: tuple[Any, Any, Any, Any], outer: tuple[Any, Any, Any, Any], eps: float) -> bool:
    return (
        inner[0] >= outer[0] - eps
        and inner[1] >= outer[1] - eps
        and inner[2] <= outer[2] + eps
        and inner[3] <= outer[3] + eps
    )


def _boundary_distance(box: tuple[Any, Any, Any, Any], core: tuple[Any, Any, Any, Any]) -> Any:
    return min(box[0] - core[0], box[1] - core[1], core[2] - box[2], core[3] - box[3])


def _oriented_pin_sides(macro: dict[str, Any]) -> list[str]:
    mapping = PIN_SIDE_TRANSFORM.get(macro["orient"], PIN_SIDE_TRANSFORM["N"])
    return sorted({mapping[s] for s in macro["local_pin_sides"] if s in mapping})


def _canonicalize_layout(layout: dict[str, Any], spec_units: dict[str, Any], stage: str) -> dict[str, Any]:
    layout_schema = load_schema(ROOT / "schemas/layout_state_v1.schema.json")
    errs = validate_against_schema(layout, layout_schema)
    if errs:
        raise ModelSpecValidationError("invalid_layout_state", "; ".join(errs[:6]))

    lu = layout["units"]
    l_unit = lu["distance_unit"]
    if stage == "L0_toy_geometry" and l_unit != "grid_unit":
        raise ModelSpecValidationError("unit_mismatch", f"L0 layout must use grid_unit, got {l_unit!r}")
    if stage != "L0_toy_geometry":
        if l_unit not in {"um", "dbu"}:
            raise ModelSpecValidationError("unit_mismatch", f"{stage} layout must use 'um' or 'dbu', got {l_unit!r}")
        if lu.get("dbu_per_micron") != spec_units.get("dbu_per_micron"):
            raise ModelSpecValidationError(
                "unit_mismatch",
                f"layout dbu_per_micron={lu.get('dbu_per_micron')} != spec dbu_per_micron={spec_units.get('dbu_per_micron')}",
            )

    conv = lambda v: _to_canon(v, l_unit, spec_units, stage)
    core_rect = tuple(conv(v) for v in layout["core_rect"])
    die_rect = tuple(conv(v) for v in layout["die_rect"]) if layout.get("die_rect") else None
    site = None
    if layout.get("site"):
        s = layout["site"]
        site = {"name": s["name"], "width": conv(s["width"]), "height": conv(s["height"])}

    rows = [
        {"name": r["name"], "site": r["site"], "x": conv(r["x"]), "y": conv(r["y"]), "orient": r["orient"], "count": r["count"], "step": conv(r["step"])}
        for r in layout.get("rows", [])
    ]

    macros: list[dict[str, Any]] = []
    for m in layout.get("macros", []):
        status = m.get("status") or ("FIXED" if m.get("fixed") else ("UNPLACED" if m.get("x") is None or m.get("y") is None else "PLACED"))
        raw_ori = m.get("orientation")
        norm_ori = _norm_orient(raw_ori, stage)
        w, h = conv(m["width"]), conv(m["height"])
        placed = status != "UNPLACED" and m.get("x") is not None and m.get("y") is not None
        x, y = (conv(m["x"]), conv(m["y"])) if placed else (None, None)
        ow, oh = _oriented_dims(w, h, norm_ori if norm_ori in VALID_DEF_ORIENTS else "N")
        pins_canon = {pn: (conv(px), conv(py)) for pn, (px, py) in m.get("pins", {}).items()}
        pin_sides = set(m.get("pin_sides", []))
        if not pin_sides and pins_canon:
            for px, py in pins_canon.values():
                pin_sides.add(min({"W": px, "E": w - px, "S": py, "N": h - py}, key=lambda k: {"W": px, "E": w - px, "S": py, "N": h - py}[k]))
        macros.append({
            "id": m["id"],
            "master": m.get("master", ""),
            "status": status,
            "fixed": bool(m.get("fixed", status == "FIXED")),
            "raw_orient": raw_ori or ("R0" if stage == "L0_toy_geometry" else "N"),
            "orient": norm_ori,
            "allowed_orientations": m.get("allowed_orientations"),
            "x": x,
            "y": y,
            "width": w,
            "height": h,
            "oriented_w": ow,
            "oriented_h": oh,
            "box": (x, y, x + ow, y + oh) if placed else None,
            "pins": pins_canon,
            "local_pin_sides": sorted(pin_sides),
        })

    stdcells: list[dict[str, Any]] = []
    for c in layout.get("stdcells", []):
        status = c.get("status") or ("UNPLACED" if c.get("x") is None or c.get("y") is None else "PLACED")
        ori = _norm_orient(c.get("orientation"), stage)
        w, h = conv(c["width"]), conv(c["height"])
        placed = status != "UNPLACED" and c.get("x") is not None and c.get("y") is not None
        x, y = (conv(c["x"]), conv(c["y"])) if placed else (None, None)
        ow, oh = _oriented_dims(w, h, ori if ori in VALID_DEF_ORIENTS else "N")
        stdcells.append({
            "id": c["id"],
            "master": c.get("master", ""),
            "status": status,
            "orient": ori,
            "x": x,
            "y": y,
            "width": w,
            "height": h,
            "oriented_w": ow,
            "oriented_h": oh,
            "box": (x, y, x + ow, y + oh) if placed else None,
            "site": c.get("site"),
            "is_filler": bool(c.get("is_filler", False)),
            "pins": {pn: (conv(px), conv(py)) for pn, (px, py) in c.get("pins", {}).items()},
        })

    blockages = [
        {"id": b.get("id", f"blk_{i}"), "type": b.get("type", "placement"), "rect": tuple(conv(v) for v in b["rect"])}
        for i, b in enumerate(layout.get("blockages", []))
    ]
    ports = {p["id"]: (conv(p["x"]), conv(p["y"])) for p in layout.get("ports", [])}
    std_area_canon = (
        _area_to_canon(layout["stdcell_total_area"], l_unit, spec_units, stage)
        if layout.get("stdcell_total_area") is not None
        else (sum(c["oriented_w"] * c["oriented_h"] for c in stdcells if not c["is_filler"]) if stdcells else None)
    )

    return {
        "case_id": layout["case_id"],
        "stage": stage,
        "units": spec_units,
        "layout_distance_unit": l_unit,
        "core_rect": core_rect,
        "die_rect": die_rect,
        "site": site,
        "rows": rows,
        "macros": macros,
        "macro_map": {m["id"]: m for m in macros},
        "stdcells": stdcells,
        "stdcell_map": {c["id"]: c for c in stdcells},
        "stdcell_total_area": std_area_canon,
        "blockages": blockages,
        "ports": ports,
        "nets": layout.get("nets", []),
        "baseline_snapshot": layout.get("baseline_snapshot"),
    }


def _make_conflict(cid: str, rule_ids: list[str], reason_code: str, message: str, details: dict[str, Any]) -> dict[str, Any]:
    return {
        "conflict_id": cid,
        "conflicting_rule_ids": sorted(set(rule_ids)),
        "reason_code": reason_code,
        "message": message,
        "details": details,
        "relaxed": False,
    }


def detect_spec_conflicts(spec: dict[str, Any], layout_canon: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Detect unsatisfiable or contradictory hard constraints and pinpoint exact MS-* rule IDs."""
    conflicts: list[dict[str, Any]] = []
    stage = spec["evaluation_stage"]
    spec_units = spec["units"]
    eps = _eps(stage)
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for hc in spec["hard_constraints"]:
        by_kind.setdefault(hc["kind"], []).append(hc)

    conv_rule = lambda val, rule: _to_canon(val, rule.get("unit"), spec_units, stage)

    for kind, items in by_kind.items():
        if len(items) > 1 and kind in {"core_boundary", "macro_area_ratio_cap", "core_utilization_range", "aspect_ratio_target"}:
            if any(i["params"] != items[0]["params"] for i in items[1:]):
                conflicts.append(_make_conflict(
                    f"CONF-DUP-{kind.upper()}",
                    [i["rule_id"] for i in items],
                    "contradictory_duplicate_rules",
                    f"Multiple '{kind}' hard constraints specify conflicting parameters",
                    {"rule_params": [{i["rule_id"]: i["params"]} for i in items]},
                ))

    mov = set(spec["variables"]["movable_macro_ids"])
    fix = set(spec["variables"]["fixed_macro_ids"])
    fixed_rules = by_kind.get("fixed_macros", [])
    scope_rules = by_kind.get("target_scope", [])
    all_fixed = fix | {mid for r in fixed_rules for mid in r["params"].get("ids", [])}
    fixed_rids = [r["rule_id"] for r in fixed_rules] or ["MS-FIXED_MACROS"]
    scope_rids = [r["rule_id"] for r in scope_rules] or ["MS-TARGET_SCOPE"]

    overlap_mf = sorted(mov & all_fixed)
    if overlap_mf:
        conflicts.append(_make_conflict(
            "CONF-MOVABLE-FIXED-OVERLAP",
            fixed_rids + scope_rids,
            "movable_fixed_disjointness_conflict",
            f"Macro IDs cannot be both movable and fixed: {overlap_mf}",
            {"overlapping_ids": overlap_mf},
        ))
    for sr in scope_rules:
        allowed = set(sr["params"]["allowed_ids"])
        not_mov = sorted(allowed - mov)
        if not_mov:
            conflicts.append(_make_conflict(
                "CONF-SCOPE-NOT-MOVABLE",
                [sr["rule_id"]] + (fixed_rids if allowed & all_fixed else []),
                "target_scope_outside_movable_variables",
                f"Target scope allowed_ids {not_mov} are not in movable_macro_ids",
                {"invalid_target_ids": not_mov},
            ))

    core_rule = by_kind.get("core_boundary", [None])[0]
    core_rect = tuple(conv_rule(v, core_rule) for v in core_rule["params"]["core_rect"]) if core_rule else (
        layout_canon["core_rect"] if layout_canon else None
    )
    allow_resize = spec["variables"]["allow_core_resize"]

    if core_rect is not None and not allow_resize:
        cw, ch = core_rect[2] - core_rect[0], core_rect[3] - core_rect[1]
        core_rid = core_rule["rule_id"] if core_rule else "MS-CORE_BOUNDARY"
        for ar_rule in by_kind.get("aspect_ratio_target", []):
            p = ar_rule["params"]
            ar = ch / cw
            bad_ar = ar < p["min_aspect_ratio"] - 1e-12 or ar > p["max_aspect_ratio"] + 1e-12
            if "target_ratio" in p and "tolerance" in p and abs(ar - p["target_ratio"]) > p["tolerance"] + 1e-12:
                bad_ar = True
            if bad_ar:
                conflicts.append(_make_conflict(
                    "CONF-CORE-ASPECT-RATIO",
                    [core_rid, ar_rule["rule_id"]],
                    "fixed_core_violates_aspect_ratio",
                    f"Fixed core aspect ratio H/W={ar:.4f} conflicts with {ar_rule['rule_id']} (allow_core_resize=false)",
                    {"actual_aspect_ratio": round(ar, 6), "params": p},
                ))
            if p.get("site_width") and p.get("site_height"):
                sw = _to_canon(p["site_width"], spec_units["distance_unit"], spec_units, stage)
                sh = _to_canon(p["site_height"], spec_units["distance_unit"], spec_units, stage)
                if not (_is_aligned(cw, 0, sw, stage) and _is_aligned(ch, 0, sh, stage)):
                    conflicts.append(_make_conflict(
                        "CONF-CORE-SITE-ALIGN",
                        [core_rid, ar_rule["rule_id"]],
                        "fixed_core_unaligned_to_site",
                        f"Fixed core ({cw}, {ch}) is not an integer multiple of site ({sw}, {sh})",
                        {"core_wh": [cw, ch], "site_wh": [sw, sh]},
                    ))
        for gr in by_kind.get("grid", []):
            gp = gr["params"]
            if gp.get("require_core_site_aligned"):
                sw = conv_rule(gp.get("site_width", gp["step_x"]), gr)
                sh = conv_rule(gp.get("site_height", gp["step_y"]), gr)
                if not (_is_aligned(cw, 0, sw, stage) and _is_aligned(ch, 0, sh, stage)):
                    conflicts.append(_make_conflict(
                        "CONF-CORE-GRID-ALIGN",
                        [core_rid, gr["rule_id"]],
                        "fixed_core_unaligned_to_grid_site",
                        f"Fixed core ({cw}, {ch}) unaligned to required site grid ({sw}, {sh})",
                        {"core_wh": [cw, ch], "site_wh": [sw, sh]},
                    ))

    if core_rule is not None and layout_canon is not None and not allow_resize:
        spec_cr = tuple(conv_rule(v, core_rule) for v in core_rule["params"]["core_rect"])
        if any(abs(a - b) > eps for a, b in zip(spec_cr, layout_canon["core_rect"])):
            conflicts.append(_make_conflict(
                "CONF-CORE-RECT-MISMATCH",
                [core_rule["rule_id"]],
                "spec_core_rect_differs_from_layout",
                f"{core_rule['rule_id']} core_rect differs from layout core_rect under allow_core_resize=false",
                {"spec_core_rect": list(spec_cr), "layout_core_rect": list(layout_canon["core_rect"])},
            ))

    if layout_canon is not None and core_rect is not None:
        cw, ch = core_rect[2] - core_rect[0], core_rect[3] - core_rect[1]
        core_area = float(cw) * float(ch)
        core_rid = core_rule["rule_id"] if core_rule else "MS-CORE_BOUNDARY"
        macros = layout_canon["macros"]
        macro_area = sum(float(m["oriented_w"]) * float(m["oriented_h"]) for m in macros)

        if not allow_resize:
            for cap_rule in by_kind.get("macro_area_ratio_cap", []):
                ratio = macro_area / core_area
                max_r = cap_rule["params"]["max_ratio"]
                if ratio > max_r + 1e-12:
                    conflicts.append(_make_conflict(
                        "CONF-CORE-MACRO-AREA-CAP",
                        [core_rid, cap_rule["rule_id"]],
                        "macro_area_exceeds_cap_under_fixed_core",
                        f"Macro area ratio {ratio:.4f} exceeds cap {max_r:.4f} with allow_core_resize=false",
                        {"actual_ratio": round(ratio, 6), "max_ratio": max_r, "deficit": round(ratio - max_r, 6)},
                    ))
            for util_rule in by_kind.get("core_utilization_range", []):
                if layout_canon["stdcell_total_area"] is not None:
                    std_a = float(layout_canon["stdcell_total_area"])
                    up = util_rule["params"]
                    u_nom = (std_a + macro_area) / core_area
                    free_a = core_area - macro_area
                    u_std = (std_a / free_a) if free_a > 0 else float("inf")
                    if u_nom < up["min_util"] - 1e-12 or u_nom > up["max_util"] + 1e-12 or ("stdcell_excl_max" in up and u_std > up["stdcell_excl_max"] + 1e-12):
                        conflicts.append(_make_conflict(
                            "CONF-CORE-UTIL-RANGE",
                            [core_rid, util_rule["rule_id"]],
                            "utilization_infeasible_under_fixed_core",
                            f"Utilization U_nom={u_nom:.4f}, U_std={u_std:.4f} violates {util_rule['rule_id']} under fixed core",
                            {"u_nom": round(u_nom, 6), "u_std_excl": round(u_std, 6) if math.isfinite(u_std) else None, "params": up},
                        ))

        halo_rules = by_kind.get("macro_halo", [])
        baff_rules = by_kind.get("boundary_affinity_ratio", [])
        for hr in halo_rules:
            hx, hy = conv_rule(hr["params"]["halo_x"], hr), conv_rule(hr["params"]["halo_y"], hr)
            if hr["params"].get("enforce_core_edge") and (hx > 0 or hy > 0):
                for br in baff_rules:
                    delta = conv_rule(br["params"]["max_dist_delta"], br)
                    if delta < min(hx, hy) - eps:
                        conflicts.append(_make_conflict(
                            "CONF-HALO-EDGE-VS-BOUNDARY",
                            [hr["rule_id"], br["rule_id"]],
                            "halo_core_edge_contradicts_boundary_delta",
                            f"{hr['rule_id']} requires core-edge halo ({hx}, {hy}), making {br['rule_id']} max_dist_delta={delta} impossible",
                            {"halo_min": min(hx, hy), "max_dist_delta": delta},
                        ))
                halo_area_sum = sum((float(m["oriented_w"]) + 2 * float(hx)) * (float(m["oriented_h"]) + 2 * float(hy)) for m in macros)
                if not allow_resize and halo_area_sum > core_area + 1e-6:
                    conflicts.append(_make_conflict(
                        "CONF-CORE-HALO-AREA",
                        [core_rid, hr["rule_id"]],
                        "halo_expanded_area_exceeds_core",
                        f"Total macro+halo footprint {halo_area_sum:.2f} exceeds fixed core area {core_area:.2f}",
                        {"halo_expanded_area": halo_area_sum, "core_area": core_area},
                    ))

        for chr_rule in by_kind.get("channel_width", []):
            cp = chr_rule["params"]
            if len(macros) >= 2 and not cp.get("allow_abutment", False) and not allow_resize:
                min_chan = conv_rule(cp["min_channel"], chr_rule)
                allow_rot = spec["variables"].get("allow_rotation", False)
                min_ws = sorted(min(m["width"], m["height"]) if allow_rot else m["oriented_w"] for m in macros)
                min_hs = sorted(min(m["width"], m["height"]) if allow_rot else m["oriented_h"] for m in macros)
                if min_ws[0] + min_ws[1] + min_chan > cw + eps and min_hs[0] + min_hs[1] + min_chan > ch + eps:
                    conflicts.append(_make_conflict(
                        "CONF-CORE-CHANNEL-FIT",
                        [core_rid, chr_rule["rule_id"]],
                        "two_macros_plus_channel_exceed_core",
                        f"Two smallest macros plus min_channel={cp['min_channel']} cannot fit horizontally or vertically in core",
                        {"min_x_needed": min_ws[0] + min_ws[1] + min_chan, "core_w": cw, "min_y_needed": min_hs[0] + min_hs[1] + min_chan, "core_h": ch},
                    ))

        fixed_placed = [m for m in macros if m["id"] in all_fixed and m["box"] is not None]
        for fm in fixed_placed:
            if core_rule and not _box_inside(fm["box"], core_rect, eps):
                conflicts.append(_make_conflict(
                    f"CONF-FIXED-OUT-OF-CORE-{fm['id']}",
                    fixed_rids + [core_rid],
                    "fixed_macro_outside_core",
                    f"Fixed macro '{fm['id']}' is outside core_rect",
                    {"macro_id": fm["id"], "box": list(fm["box"]), "core_rect": list(core_rect)},
                ))
            for br in by_kind.get("blockages", []):
                margin = conv_rule(br["params"].get("margin", 0), br)
                btypes = set(br["params"].get("blockage_types", ["placement", "macro"]))
                for blk in layout_canon["blockages"]:
                    if br["params"].get("respect_all_keepouts", True) or blk["type"] in btypes:
                        eb = (blk["rect"][0] - margin, blk["rect"][1] - margin, blk["rect"][2] + margin, blk["rect"][3] + margin)
                        if _boxes_overlap_open(fm["box"], eb, eps):
                            conflicts.append(_make_conflict(
                                f"CONF-FIXED-BLOCKAGE-{fm['id']}",
                                fixed_rids + [br["rule_id"]],
                                "fixed_macro_overlaps_blockage",
                                f"Fixed macro '{fm['id']}' overlaps blockage '{blk['id']}'",
                                {"macro_id": fm["id"], "blockage_id": blk["id"]},
                            ))
        for i, a in enumerate(fixed_placed):
            for b in fixed_placed[i + 1:]:
                if by_kind.get("non_overlap") and _boxes_overlap_open(a["box"], b["box"], eps):
                    conflicts.append(_make_conflict(
                        f"CONF-FIXED-OVERLAP-{a['id']}-{b['id']}",
                        fixed_rids + [by_kind["non_overlap"][0]["rule_id"]],
                        "fixed_macros_overlap",
                        f"Fixed macros '{a['id']}' and '{b['id']}' overlap",
                        {"macros": [a["id"], b["id"]]},
                    ))

        for br in baff_rules:
            bp = br["params"]
            targets = bp.get("target_macro_ids") or [m["id"] for m in macros]
            delta = conv_rule(bp["max_dist_delta"], br)
            fixed_outside = sum(
                1 for tid in targets
                if (m := layout_canon["macro_map"].get(tid)) and m["id"] in all_fixed and m["box"] is not None
                and _boundary_distance(m["box"], core_rect) > delta + eps
            )
            if targets and (len(targets) - fixed_outside) / len(targets) < bp["min_ratio_p"] - 1e-12:
                max_ach = (len(targets) - fixed_outside) / len(targets)
                conflicts.append(_make_conflict(
                    "CONF-FIXED-BOUNDARY-AFFINITY",
                    fixed_rids + [br["rule_id"]],
                    "fixed_macros_render_boundary_ratio_infeasible",
                    f"{fixed_outside}/{len(targets)} fixed macros have d_i > delta; max achievable ratio {max_ach:.3f} < {bp['min_ratio_p']:.3f}",
                    {"max_achievable_ratio": round(max_ach, 6), "min_ratio_p": bp["min_ratio_p"], "fixed_outside_count": fixed_outside},
                ))
            for blkr in by_kind.get("blockages", []):
                margin = conv_rule(blkr["params"].get("margin", 0), blkr)
                eb_list = [
                    (blk["rect"][0] - margin, blk["rect"][1] - margin, blk["rect"][2] + margin, blk["rect"][3] + margin)
                    for blk in layout_canon["blockages"]
                ] + [
                    (er_c[0] - margin, er_c[1] - margin, er_c[2] + margin, er_c[3] + margin)
                    for er in blkr["params"].get("explicit_blockages", [])
                    for er_c in [tuple(conv_rule(v, blkr) for v in er)]
                ]
                bands = [
                    (core_rect[0], core_rect[1], core_rect[0] + delta + eps, core_rect[3]),
                    (core_rect[2] - delta - eps, core_rect[1], core_rect[2], core_rect[3]),
                    (core_rect[0], core_rect[1], core_rect[2], core_rect[1] + delta + eps),
                    (core_rect[0], core_rect[3] - delta - eps, core_rect[2], core_rect[3]),
                ]
                if eb_list and all(any(_box_inside(band, eb, eps) for eb in eb_list) for band in bands):
                    conflicts.append(_make_conflict(
                        "CONF-BLOCKAGE-PERIMETER-VS-BOUNDARY",
                        [br["rule_id"], blkr["rule_id"]],
                        "perimeter_blockages_prevent_boundary_affinity",
                        f"Blockages cover entire perimeter band within delta={bp['max_dist_delta']}, preventing {br['rule_id']}",
                        {"max_dist_delta": bp["max_dist_delta"]},
                    ))
    return conflicts


def _violation(
    rule: dict[str, Any], severity: str, entities: list[str],
    expected: Any, actual: Any, gap: Any, unit: str | None, message: str,
) -> dict[str, Any]:
    return {
        "rule_id": rule["rule_id"], "kind": rule["kind"], "severity": severity,
        "entities": entities, "expected": expected, "actual": actual,
        "gap": gap, "unit": unit, "message": message,
    }


def _sweep_overlaps(boxes: list[tuple[Any, Any, Any, Any, str]], eps: float) -> list[tuple[str, str]]:
    """O(N log N) sweep-line open-interior rectangle overlap finder matching def_validation.py."""
    overlaps: list[tuple[str, str]] = []
    active: list[tuple[Any, Any, Any, Any, str]] = []
    for box in sorted(boxes, key=lambda b: (b[0], b[1], b[2], b[3], b[4])):
        active = [old for old in active if old[2] > box[0] + eps]
        for old in active:
            if min(box[3], old[3]) > max(box[1], old[1]) + eps:
                overlaps.append((old[4], box[4]))
        active.append(box)
    return overlaps


def _check_core_boundary(rule: dict, sev: str, spec: dict, layout: dict, conv: Callable) -> tuple[dict, list[dict]]:
    p, stage, su, eps = rule["params"], spec["evaluation_stage"], spec["units"], _eps(spec["evaluation_stage"])
    core_c = tuple(conv(v) for v in p["core_rect"])
    tol = conv(p["tolerance"]) if "tolerance" in p else eps
    die_c = tuple(conv(v) for v in p["die_rect"]) if p.get("die_rect") else layout["die_rect"]
    items = list(layout["macros"]) + (list(layout["stdcells"]) if p.get("include_stdcells", False) else [])
    viols: list[dict] = []
    checked = 0
    for it in items:
        if it["box"] is None:
            continue
        checked += 1
        if not _box_inside(it["box"], core_c, tol):
            deficit = max(core_c[0] - it["box"][0], core_c[1] - it["box"][1], it["box"][2] - core_c[2], it["box"][3] - core_c[3])
            viols.append(_violation(rule, sev, [it["id"]], list(core_c), list(it["box"]), _to_um_or_grid(deficit, su, stage), su["distance_unit"],
                                    f"{it['id']} exceeds core_rect by {_to_um_or_grid(deficit, su, stage):.4f} {su['distance_unit']}"))
        elif p.get("check_die_bounds") and die_c is not None and not _box_inside(it["box"], die_c, tol):
            viols.append(_violation(rule, sev, [it["id"]], list(die_c), list(it["box"]), None, su["distance_unit"], f"{it['id']} exceeds die_rect"))
    return {"checked_instances": checked, "core_rect_canon": list(core_c)}, viols


def _check_grid(rule: dict, sev: str, spec: dict, layout: dict, conv: Callable) -> tuple[dict, list[dict]]:
    p, stage, unit, eps = rule["params"], spec["evaluation_stage"], rule.get("unit"), _eps(spec["evaluation_stage"])
    sx, sy = conv(p["step_x"]), conv(p["step_y"])
    ox = conv(p["origin_x"]) if "origin_x" in p else layout["core_rect"][0]
    oy = conv(p["origin_y"]) if "origin_y" in p else layout["core_rect"][1]
    allowed_ori = set(p.get("allowed_orientations") or spec["variables"].get("allowed_orientations") or [])
    if stage == "L0_toy_geometry" and "R0" in allowed_ori:
        allowed_ori.add("N")
    viols: list[dict] = []

    if p.get("apply_to_macros", True):
        for m in layout["macros"]:
            if m["box"] is None:
                continue
            if not (_is_aligned(m["x"], ox, sx, stage) and _is_aligned(m["y"], oy, sy, stage)):
                viols.append(_violation(rule, sev, [m["id"]], {"step": [sx, sy], "origin": [ox, oy]}, [m["x"], m["y"]], None, unit, f"macro {m['id']} off grid at ({m['x']}, {m['y']})"))
            ori_pool = set(m["allowed_orientations"]) if m.get("allowed_orientations") else set(allowed_ori)
            if stage == "L0_toy_geometry" and "R0" in ori_pool:
                ori_pool.add("N")
            if ori_pool and m["orient"] not in ori_pool:
                viols.append(_violation(rule, sev, [m["id"]], sorted(ori_pool), m["raw_orient"], None, None, f"macro {m['id']} illegal orientation {m['raw_orient']}"))

    std_row_viols, std_ori_viols = 0, 0
    if p.get("check_stdcell_rows", False) and layout["rows"]:
        rows_by_y: dict[Any, list[dict]] = {}
        for r in layout["rows"]:
            rows_by_y.setdefault(r["y"], []).append(r)
        for c in layout["stdcells"]:
            if c["box"] is None:
                continue
            if c["orient"] not in VALID_DEF_ORIENTS:
                std_ori_viols += 1
                viols.append(_violation(rule, sev, [c["id"]], sorted(VALID_DEF_ORIENTS), c["orient"], None, None, f"stdcell {c['id']} invalid orientation {c['orient']}"))
                continue
            fits = [
                r for r in rows_by_y.get(c["y"], [])
                if (c["site"] is None or r["site"] == c["site"])
                and c["x"] >= r["x"] - eps and _is_aligned(c["x"], r["x"], r["step"], stage)
                and c["x"] + c["oriented_w"] <= r["x"] + r["count"] * r["step"] + eps
            ]
            if not fits:
                std_row_viols += 1
                viols.append(_violation(rule, sev, [c["id"]], "aligned_to_DEF_ROW", [c["x"], c["y"]], None, unit, f"stdcell {c['id']} violates row/site alignment at ({c['x']}, {c['y']})"))
            elif not any(c["orient"] in ROW_COMPAT_ORIENTS.get(r["orient"], {r["orient"]}) for r in fits):
                std_ori_viols += 1
                viols.append(_violation(rule, sev, [c["id"]], [r["orient"] for r in fits], c["orient"], None, None, f"stdcell {c['id']} orientation {c['orient']} mismatches row power-rail orientation"))
    return {"macros_checked": len(layout["macros"]), "stdcell_row_violations": std_row_viols, "stdcell_power_orient_violations": std_ori_viols}, viols


def _check_fixed_macros(rule: dict, sev: str, spec: dict, layout: dict, _conv: Callable) -> tuple[dict, list[dict]]:
    p, stage, su = rule["params"], spec["evaluation_stage"], spec["units"]
    fixed_ids = set(p.get("ids", [])) | set(spec["variables"]["fixed_macro_ids"])
    ref_pos = p.get("reference_positions") or (layout.get("baseline_snapshot") or {}).get("fixed_positions", {})
    viols: list[dict] = []
    for fid in sorted(fixed_ids):
        m = layout["macro_map"].get(fid)
        if m is None:
            viols.append(_violation(rule, sev, [fid], "present_fixed_macro", "missing", None, None, f"fixed macro {fid} missing from layout"))
            continue
        if p.get("require_fixed_status", True) and not m["fixed"]:
            viols.append(_violation(rule, sev, [fid], "FIXED", m["status"], None, None, f"macro {fid} must have FIXED status, got {m['status']}"))
        if fid in ref_pos:
            rp = ref_pos[fid]
            rx, ry = _to_canon(rp["x"], layout["layout_distance_unit"], su, stage), _to_canon(rp["y"], layout["layout_distance_unit"], su, stage)
            ro = _norm_orient(rp.get("orientation"), stage)
            if m["x"] != rx or m["y"] != ry or m["orient"] != ro:
                viols.append(_violation(rule, sev, [fid], [rx, ry, ro], [m["x"], m["y"], m["orient"]], None, su["distance_unit"], f"fixed macro {fid} moved from baseline ({rx},{ry},{ro}) to ({m['x']},{m['y']},{m['orient']})"))
    return {"fixed_count": len(fixed_ids)}, viols


def _check_non_overlap(rule: dict, sev: str, spec: dict, layout: dict, conv: Callable) -> tuple[dict, list[dict]]:
    p, su, eps = rule["params"], spec["units"], _eps(spec["evaluation_stage"])
    scope_mode = p.get("scope", "macros_and_placed_stdcells")
    tol = conv(p["tolerance"]) if "tolerance" in p else eps
    boxes = [(*m["box"], m["id"]) for m in layout["macros"] if m["box"] is not None]
    if scope_mode in {"macros_and_placed_stdcells", "all_placed"}:
        boxes.extend((*c["box"], c["id"]) for c in layout["stdcells"] if c["box"] is not None)
    pairs = _sweep_overlaps(boxes, tol)
    viols = [_violation(rule, sev, [a, b], "zero_overlap", "overlapping", None, su["distance_unit"], f"overlapping instances: {a} and {b}") for a, b in pairs]
    return {"checked_boxes": len(boxes), "overlap_pairs": len(pairs)}, viols


def _check_min_spacing(rule: dict, sev: str, spec: dict, layout: dict, conv: Callable) -> tuple[dict, list[dict]]:
    p, stage, su, unit = rule["params"], spec["evaluation_stage"], spec["units"], rule.get("unit")
    min_gap = conv(p["min_gap"])
    tol = conv(p["tolerance"]) if "tolerance" in p else _eps(stage)
    macros = [m for m in layout["macros"] if m["box"] is not None]
    viols: list[dict] = []
    for i, a in enumerate(macros):
        for b in macros[i + 1:]:
            sep = max(_gap_xy(a["box"], b["box"]))
            if sep < min_gap - tol:
                viols.append(_violation(rule, sev, [a["id"], b["id"]], p["min_gap"], round(_to_um_or_grid(sep, su, stage), 6), round(_to_um_or_grid(min_gap - sep, su, stage), 6), unit, f"spacing between {a['id']} and {b['id']} is {_to_um_or_grid(sep, su, stage):.4f} < {p['min_gap']}"))
        if p.get("apply_to_blockages", True):
            for blk in layout["blockages"]:
                if blk["type"] not in {"placement", "macro"}:
                    continue
                sep = max(_gap_xy(a["box"], blk["rect"]))
                if sep < min_gap - tol:
                    viols.append(_violation(rule, sev, [a["id"], blk["id"]], p["min_gap"], round(_to_um_or_grid(sep, su, stage), 6), round(_to_um_or_grid(min_gap - sep, su, stage), 6), unit, f"spacing between {a['id']} and blockage {blk['id']} is {_to_um_or_grid(sep, su, stage):.4f} < {p['min_gap']}"))
    return {"min_gap_canon": min_gap}, viols


def _check_blockages(rule: dict, sev: str, spec: dict, layout: dict, conv: Callable) -> tuple[dict, list[dict]]:
    p, unit, eps = rule["params"], rule.get("unit"), _eps(spec["evaluation_stage"])
    margin = conv(p.get("margin", 0))
    btypes = set(p.get("blockage_types", ["placement", "macro"]))
    viols: list[dict] = []
    if p.get("fail_on_unmodeled_def_blockages") and any(b["type"] in {"region", "group", "placement", "macro"} for b in layout["blockages"]):
        viols.append(_violation(rule, sev, [b["id"] for b in layout["blockages"]], "empty_def_blockages", [b["type"] for b in layout["blockages"]], None, None, "strict_def_subset mode rejects non-empty DEF BLOCKAGES/REGIONS/GROUPS"))
    blk_boxes = [
        (b["id"], (b["rect"][0] - margin, b["rect"][1] - margin, b["rect"][2] + margin, b["rect"][3] + margin))
        for b in layout["blockages"] if p.get("respect_all_keepouts", True) or b["type"] in btypes
    ] + [
        (f"spec_blk_{i}", (r[0] - margin, r[1] - margin, r[2] + margin, r[3] + margin))
        for i, er in enumerate(p.get("explicit_blockages", [])) for r in [tuple(conv(v) for v in er)]
    ]
    items = list(layout["macros"]) + (list(layout["stdcells"]) if p.get("include_stdcells") else [])
    for it in items:
        if it["box"] is None:
            continue
        for bid, b_box in blk_boxes:
            if _boxes_overlap_open(it["box"], b_box, eps):
                viols.append(_violation(rule, sev, [it["id"], bid], "no_blockage_intrusion", list(it["box"]), None, unit, f"{it['id']} intrudes into blockage {bid}"))
    return {"blockage_count": len(blk_boxes)}, viols


def _check_target_scope(rule: dict, sev: str, spec: dict, layout: dict, _conv: Callable) -> tuple[dict, list[dict]]:
    p, stage, su = rule["params"], spec["evaluation_stage"], spec["units"]
    allowed = set(p["allowed_ids"])
    viols: list[dict] = []
    if p.get("require_all_targets_placed", True):
        for tid in sorted(allowed):
            m = layout["macro_map"].get(tid)
            if m is None or m["box"] is None:
                viols.append(_violation(rule, sev, [tid], "PLACED", "UNPLACED_OR_MISSING", None, None, f"target macro {tid} is unplaced or missing"))
    snap = layout.get("baseline_snapshot")
    if snap:
        if p.get("forbid_out_of_scope_moves", True):
            for mid, bp in snap.get("macro_positions", {}).items():
                if mid in allowed:
                    continue
                cur = layout["macro_map"].get(mid)
                bx, by, bo = _to_canon(bp["x"], layout["layout_distance_unit"], su, stage), _to_canon(bp["y"], layout["layout_distance_unit"], su, stage), _norm_orient(bp.get("orientation"), stage)
                if cur is None or cur["x"] != bx or cur["y"] != by or cur["orient"] != bo:
                    viols.append(_violation(rule, sev, [mid], [bx, by, bo], None if cur is None else [cur["x"], cur["y"], cur["orient"]], None, su["distance_unit"], f"out-of-scope macro {mid} modified"))
        if p.get("require_netlist_conservation", True) and snap.get("instance_masters"):
            cur_insts = {**{m["id"]: m["master"] for m in layout["macros"]}, **{c["id"]: c["master"] for c in layout["stdcells"]}}
            for iid, master in snap["instance_masters"].items():
                if cur_insts.get(iid) != master:
                    viols.append(_violation(rule, sev, [iid], master, cur_insts.get(iid), None, None, f"netlist instance conservation violated for {iid}"))
    return {"allowed_ids_count": len(allowed)}, viols


def _check_macro_halo(rule: dict, sev: str, spec: dict, layout: dict, conv: Callable) -> tuple[dict, list[dict]]:
    p, unit, eps = rule["params"], rule.get("unit"), _eps(spec["evaluation_stage"])
    hx, hy = conv(p["halo_x"]), conv(p["halo_y"])
    pair_mode, per_macro = p.get("halo_pair_mode", "expanded_non_overlap"), p.get("per_macro", {})
    macros = [m for m in layout["macros"] if m["box"] is not None]
    halos = {}
    for m in macros:
        mhx = conv(per_macro[m["id"]].get("halo_x", p["halo_x"])) if m["id"] in per_macro else hx
        mhy = conv(per_macro[m["id"]].get("halo_y", p["halo_y"])) if m["id"] in per_macro else hy
        bx0, by0, bx1, by1 = m["box"]
        halos[m["id"]] = (bx0 - mhx, by0 - mhy, bx1 + mhx, by1 + mhy)
    viols: list[dict] = []
    if p.get("enforce_core_edge", False):
        for m in macros:
            if not _box_inside(halos[m["id"]], layout["core_rect"], eps):
                viols.append(_violation(rule, sev, [m["id"]], list(layout["core_rect"]), list(halos[m["id"]]), None, unit, f"halo of {m['id']} exceeds core_rect"))
    for i, a in enumerate(macros):
        for b in macros[i + 1:]:
            if pair_mode == "expanded_non_overlap" and _boxes_overlap_open(halos[a["id"]], halos[b["id"]], eps):
                viols.append(_violation(rule, sev, [a["id"], b["id"]], "disjoint_halos", [list(halos[a["id"]]), list(halos[b["id"]])], None, unit, f"expanded halos of {a['id']} and {b['id']} overlap"))
            elif pair_mode != "expanded_non_overlap" and (_boxes_overlap_open(a["box"], halos[b["id"]], eps) or _boxes_overlap_open(b["box"], halos[a["id"]], eps)):
                viols.append(_violation(rule, sev, [a["id"], b["id"]], "macro_outside_neighbor_halo", [list(a["box"]), list(b["box"])], None, unit, f"macro {a['id']} or {b['id']} intrudes into neighbor halo"))
    std_intrusions = 0
    if p.get("check_stdcells", True):
        for m in macros:
            hb = halos[m["id"]]
            for c in layout["stdcells"]:
                if c["box"] is not None and not c["is_filler"] and _boxes_overlap_open(c["box"], hb, eps):
                    std_intrusions += 1
                    if std_intrusions <= 20:
                        viols.append(_violation(rule, sev, [m["id"], c["id"]], list(hb), list(c["box"]), None, unit, f"stdcell {c['id']} intrudes into macro {m['id']} halo"))
    if p.get("check_blockages", False):
        for m in macros:
            for blk in layout["blockages"]:
                if _boxes_overlap_open(blk["rect"], halos[m["id"]], eps):
                    viols.append(_violation(rule, sev, [m["id"], blk["id"]], "halo_free_of_blockages", list(blk["rect"]), None, unit, f"macro {m['id']} halo overlaps blockage {blk['id']}"))
    return {"halo_x_canon": hx, "halo_y_canon": hy, "stdcell_halo_intrusions": std_intrusions}, viols


def _check_channel_axis(
    rule: dict, sev: str, a: dict, b: dict, axis: str, gap_val: Any, min_chan: Any,
    allow_abut: bool, pin_only: bool, su: dict, stage: str, eps: float,
) -> tuple[float | None, dict | None]:
    lo_idx = 0 if axis == "x" else 1
    first, second = (a, b) if a["box"][lo_idx] <= b["box"][lo_idx] else (b, a)
    f_edge, s_edge = ("E", "W") if axis == "x" else ("N", "S")
    facing_pins = (f_edge in _oriented_pin_sides(first)) or (s_edge in _oriented_pin_sides(second))
    if pin_only and not facing_pins:
        return None, None
    obs = _to_um_or_grid(max(0, gap_val), su, stage) if gap_val >= -eps else None
    abut_ok = allow_abut and abs(gap_val) <= eps and not facing_pins
    if gap_val < min_chan - eps and not abut_ok:
        deficit = min_chan - max(0, gap_val)
        dir_label = "horizontal" if axis == "x" else "vertical"
        viol = _violation(
            rule, sev, [a["id"], b["id"]], rule["params"]["min_channel"],
            round(_to_um_or_grid(gap_val, su, stage), 6), round(_to_um_or_grid(deficit, su, stage), 6),
            rule.get("unit"), f"{dir_label} channel between {a['id']} and {b['id']} is {_to_um_or_grid(gap_val, su, stage):.4f} < {rule['params']['min_channel']}",
        )
        return obs, viol
    return obs, None


def _check_channel_width(rule: dict, sev: str, spec: dict, layout: dict, conv: Callable) -> tuple[dict, list[dict]]:
    p, stage, su, unit, eps = rule["params"], spec["evaluation_stage"], spec["units"], rule.get("unit"), _eps(spec["evaluation_stage"])
    min_chan = conv(p["min_channel"])
    allow_abut, pin_only = p.get("allow_abutment", False), p.get("pin_facing_only", False)
    macros = [m for m in layout["macros"] if m["box"] is not None]
    viols: list[dict] = []
    min_obs: float | None = None
    for i, a in enumerate(macros):
        ax0, ay0, ax1, ay1 = a["box"]
        for b in macros[i + 1:]:
            bx0, by0, bx1, by1 = b["box"]
            dx, dy = _gap_xy(a["box"], b["box"])
            if min(ay1, by1) > max(ay0, by0) + eps:
                obs, v = _check_channel_axis(rule, sev, a, b, "x", dx, min_chan, allow_abut, pin_only, su, stage, eps)
                if obs is not None:
                    min_obs = obs if min_obs is None else min(min_obs, obs)
                if v:
                    viols.append(v)
            if min(ax1, bx1) > max(ax0, bx0) + eps:
                obs, v = _check_channel_axis(rule, sev, a, b, "y", dy, min_chan, allow_abut, pin_only, su, stage, eps)
                if obs is not None:
                    min_obs = obs if min_obs is None else min(min_obs, obs)
                if v:
                    viols.append(v)
    if p.get("check_core_channel", False):
        min_cc = conv(p.get("min_core_channel", p["min_channel"]))
        cr = layout["core_rect"]
        for m in macros:
            for edge, gap in [("W", m["box"][0] - cr[0]), ("S", m["box"][1] - cr[1]), ("E", cr[2] - m["box"][2]), ("N", cr[3] - m["box"][3])]:
                if eps < gap < min_cc - eps:
                    viols.append(_violation(rule, sev, [m["id"]], _to_um_or_grid(min_cc, su, stage), round(_to_um_or_grid(gap, su, stage), 6), round(_to_um_or_grid(min_cc - gap, su, stage), 6), unit, f"macro {m['id']} {edge}-edge core clearance {_to_um_or_grid(gap, su, stage):.4f} leaves dead sliver"))
    return {"min_channel_canon": min_chan, "min_observed_channel": min_obs}, viols


def _check_boundary_affinity(rule: dict, sev: str, spec: dict, layout: dict, conv: Callable) -> tuple[dict, list[dict]]:
    p, stage, su, unit, eps = rule["params"], spec["evaluation_stage"], spec["units"], rule.get("unit"), _eps(spec["evaluation_stage"])
    delta, min_p = conv(p["max_dist_delta"]), p["min_ratio_p"]
    targets = p.get("target_macro_ids") or [m["id"] for m in layout["macros"]]
    dists: dict[str, float] = {}
    near = 0
    for tid in targets:
        m = layout["macro_map"].get(tid)
        if m and m["box"] is not None:
            d_i = _boundary_distance(m["box"], layout["core_rect"])
            dists[tid] = _to_um_or_grid(d_i, su, stage)
            if d_i <= delta + eps:
                near += 1
    actual_p = near / len(targets) if targets else 0.0
    viols = []
    if actual_p < min_p - 1e-12:
        far_ids = [tid for tid, dv in dists.items() if dv > p["max_dist_delta"] + 1e-9]
        viols.append(_violation(rule, sev, far_ids or targets, min_p, round(actual_p, 6), round(min_p - actual_p, 6), "ratio", f"boundary affinity ratio {actual_p:.4f} ({near}/{len(targets)}) < required {min_p:.4f} at delta={p['max_dist_delta']} {unit}"))
    return {"actual_ratio": round(actual_p, 6), "near_count": near, "target_count": len(targets), "distances": dists}, viols


def _check_macro_area_ratio_cap(rule: dict, sev: str, _spec: dict, layout: dict, _conv: Callable) -> tuple[dict, list[dict]]:
    cr = layout["core_rect"]
    core_area = float(cr[2] - cr[0]) * float(cr[3] - cr[1])
    macro_area = sum(float(m["oriented_w"]) * float(m["oriented_h"]) for m in layout["macros"])
    ratio, max_r = macro_area / core_area, rule["params"]["max_ratio"]
    viols = []
    if ratio > max_r + 1e-12:
        viols.append(_violation(rule, sev, [m["id"] for m in layout["macros"]], max_r, round(ratio, 6), round(ratio - max_r, 6), "ratio", f"macro_area_ratio={ratio:.6f} exceeds cap {max_r:.4f}"))
    return {"macro_area_ratio": round(ratio, 6), "max_ratio": max_r}, viols


def _check_core_utilization_range(rule: dict, sev: str, _spec: dict, layout: dict, _conv: Callable) -> tuple[dict, list[dict]]:
    p, cr = rule["params"], layout["core_rect"]
    core_area = float(cr[2] - cr[0]) * float(cr[3] - cr[1])
    macro_area = sum(float(m["oriented_w"]) * float(m["oriented_h"]) for m in layout["macros"])
    std_a = layout["stdcell_total_area"]
    if std_a is None:
        return {"nominal_utilization": None, "stdcell_util_excl_macro": None}, [
            _violation(rule, sev, [layout["case_id"]], "stdcell_total_area_required", None, None, "ratio", "core_utilization_range failed closed: missing stdcell_total_area or stdcells")
        ]
    viols: list[dict] = []
    if p.get("require_positive_stdcell_area") and std_a <= 0:
        viols.append(_violation(rule, sev, [layout["case_id"]], "> 0", std_a, None, None, "stdcell area must be > 0"))
    u_nom = (float(std_a) + macro_area) / core_area
    free_a = core_area - macro_area
    u_std = float(std_a) / free_a if free_a > 0 else float("inf")
    if u_nom < p["min_util"] - 1e-12 or u_nom > p["max_util"] + 1e-12:
        viols.append(_violation(rule, sev, [layout["case_id"]], [p["min_util"], p["max_util"]], round(u_nom, 6), round(max(p["min_util"] - u_nom, u_nom - p["max_util"], 0.0), 6), "ratio", f"nominal_utilization={u_nom:.6f} outside [{p['min_util']}, {p['max_util']}]"))
    if "stdcell_excl_max" in p and u_std > p["stdcell_excl_max"] + 1e-12:
        viols.append(_violation(rule, sev, [layout["case_id"]], p["stdcell_excl_max"], round(u_std, 6) if math.isfinite(u_std) else None, None, "ratio", f"stdcell_util_excl_macro={u_std:.6f} > cap {p['stdcell_excl_max']}"))
    return {"nominal_utilization": round(u_nom, 6), "stdcell_util_excl_macro": round(u_std, 6) if math.isfinite(u_std) else None}, viols


def _check_aspect_ratio_target(rule: dict, sev: str, spec: dict, layout: dict, _conv: Callable) -> tuple[dict, list[dict]]:
    p, stage, su = rule["params"], spec["evaluation_stage"], spec["units"]
    cr = layout["core_rect"]
    cw, ch = cr[2] - cr[0], cr[3] - cr[1]
    ar = float(ch) / float(cw)
    viols: list[dict] = []
    if ar < p["min_aspect_ratio"] - 1e-12 or ar > p["max_aspect_ratio"] + 1e-12:
        viols.append(_violation(rule, sev, [layout["case_id"]], [p["min_aspect_ratio"], p["max_aspect_ratio"]], round(ar, 6), round(max(p["min_aspect_ratio"] - ar, ar - p["max_aspect_ratio"], 0.0), 6), "ratio", f"core aspect ratio H/W={ar:.6f} outside [{p['min_aspect_ratio']}, {p['max_aspect_ratio']}]"))
    if "target_ratio" in p and "tolerance" in p and abs(ar - p["target_ratio"]) > p["tolerance"] + 1e-12:
        diff = abs(ar - p["target_ratio"])
        viols.append(_violation(rule, sev, [layout["case_id"]], f"{p['target_ratio']} +/- {p['tolerance']}", round(ar, 6), round(diff - p["tolerance"], 6), "ratio", f"core aspect ratio {ar:.6f} deviates from target {p['target_ratio']} by {diff:.6f}"))
    if p.get("site_width") and p.get("site_height"):
        sw, sh = _to_canon(p["site_width"], su["distance_unit"], su, stage), _to_canon(p["site_height"], su["distance_unit"], su, stage)
        if not (_is_aligned(cw, 0, sw, stage) and _is_aligned(ch, 0, sh, stage)):
            viols.append(_violation(rule, sev, [layout["case_id"]], [sw, sh], [cw, ch], None, su["distance_unit"], f"core width/height ({cw}, {ch}) unaligned to site ({sw}, {sh})"))
    return {"aspect_ratio": round(ar, 6)}, viols


def _check_pin_access_keepout(rule: dict, sev: str, spec: dict, layout: dict, conv: Callable) -> tuple[dict, list[dict]]:
    p, unit, eps = rule["params"], rule.get("unit"), _eps(spec["evaluation_stage"])
    depth = conv(p["keepout_depth"])
    cr = layout["core_rect"]
    cx, cy = (cr[0] + cr[2]) / 2.0, (cr[1] + cr[3]) / 2.0
    corridors_checked, std_intrusions = 0, 0
    viols: list[dict] = []
    for m in layout["macros"]:
        if m["box"] is None:
            continue
        x0, y0, x1, y1 = m["box"]
        for s in _oriented_pin_sides(m):
            corridors_checked += 1
            kbox = {"W": (x0 - depth, y0, x0, y1), "E": (x1, y0, x1 + depth, y1), "S": (x0, y0 - depth, x1, y0), "N": (x0, y1, x1, y1 + depth)}[s]
            if p.get("check_core_clearance", True) and not _box_inside(kbox, cr, eps):
                viols.append(_violation(rule, sev, [m["id"]], list(cr), list(kbox), None, unit, f"macro {m['id']} {s}-side pin corridor exits core_rect"))
            if p.get("check_macro_blockage_overlap", True):
                for other in layout["macros"]:
                    if other["id"] != m["id"] and other["box"] is not None and _boxes_overlap_open(kbox, other["box"], eps):
                        viols.append(_violation(rule, sev, [m["id"], other["id"]], "clear_pin_corridor", list(kbox), None, unit, f"macro {other['id']} blocks {m['id']} {s}-side pin corridor"))
                for blk in layout["blockages"]:
                    if _boxes_overlap_open(kbox, blk["rect"], eps):
                        viols.append(_violation(rule, sev, [m["id"], blk["id"]], "clear_pin_corridor", list(blk["rect"]), None, unit, f"blockage {blk['id']} blocks {m['id']} {s}-side pin corridor"))
            if p.get("check_stdcells", True):
                for c in layout["stdcells"]:
                    if c["box"] is not None and not c["is_filler"] and _boxes_overlap_open(kbox, c["box"], eps):
                        std_intrusions += 1
                        if std_intrusions <= 20:
                            viols.append(_violation(rule, sev, [m["id"], c["id"]], "clear_pin_corridor", list(c["box"]), None, unit, f"stdcell {c['id']} intrudes into {m['id']} {s}-side pin corridor"))
            if p.get("prefer_pins_facing_core_center", False):
                inward = (s == "E" and x1 <= cx + eps) or (s == "W" and x0 >= cx - eps) or (s == "N" and y1 <= cy + eps) or (s == "S" and y0 >= cy - eps)
                if not inward:
                    viols.append(_violation(rule, sev, [m["id"]], "pin_side_facing_core_center", s, None, None, f"macro {m['id']} pin side '{s}' faces away from core center"))
    return {"corridors_checked": corridors_checked, "keepout_depth_canon": depth, "stdcell_pin_corridor_intrusions": std_intrusions}, viols


def _check_high_interconnect_cluster(rule: dict, sev: str, spec: dict, layout: dict, conv: Callable) -> tuple[dict, list[dict]]:
    p, stage, su, unit, eps = rule["params"], spec["evaluation_stage"], spec["units"], rule.get("unit"), _eps(spec["evaluation_stage"])
    min_shared, max_dist, dist_mode = p["min_shared_nets"], conv(p["max_manhattan_dist"]), p.get("distance_mode", "center_manhattan")
    pair_counts: dict[tuple[str, str], int] = {}
    macro_ids = set(layout["macro_map"].keys())
    for net in layout["nets"]:
        m_in_net = sorted({ep["inst"] for ep in net["endpoints"] if ep["inst"] in macro_ids})
        for i in range(len(m_in_net)):
            for j in range(i + 1, len(m_in_net)):
                pair = (m_in_net[i], m_in_net[j])
                pair_counts[pair] = pair_counts.get(pair, 0) + 1
    target_pairs = [pair for pair, cnt in sorted(pair_counts.items()) if cnt >= min_shared]
    for grp in p.get("explicit_clusters", []):
        sg = sorted(grp)
        for i in range(len(sg)):
            for j in range(i + 1, len(sg)):
                if (sg[i], sg[j]) not in target_pairs:
                    target_pairs.append((sg[i], sg[j]))
    viols: list[dict] = []
    for a_id, b_id in target_pairs:
        a, b = layout["macro_map"].get(a_id), layout["macro_map"].get(b_id)
        if not a or not b or a["box"] is None or b["box"] is None:
            continue
        if dist_mode == "edge_manhattan":
            dx, dy = _gap_xy(a["box"], b["box"])
            dist = max(0, dx) + max(0, dy)
        else:
            dist = abs((a["box"][0] + a["box"][2]) / 2.0 - (b["box"][0] + b["box"][2]) / 2.0) + abs((a["box"][1] + a["box"][3]) / 2.0 - (b["box"][1] + b["box"][3]) / 2.0)
        if dist > max_dist + eps:
            viols.append(_violation(rule, sev, [a_id, b_id], p["max_manhattan_dist"], round(_to_um_or_grid(dist, su, stage), 6), round(_to_um_or_grid(dist - max_dist, su, stage), 6), unit, f"high-interconnect pair ({a_id}, {b_id}) distance {_to_um_or_grid(dist, su, stage):.4f} > {p['max_manhattan_dist']}"))
    return {"checked_pairs": len(target_pairs), "shared_net_pairs": {f"{a}:{b}": c for (a, b), c in sorted(pair_counts.items())}}, viols


RULE_CHECKERS: dict[str, Callable] = {
    "core_boundary": _check_core_boundary,
    "grid": _check_grid,
    "fixed_macros": _check_fixed_macros,
    "non_overlap": _check_non_overlap,
    "min_spacing": _check_min_spacing,
    "blockages": _check_blockages,
    "target_scope": _check_target_scope,
    "macro_halo": _check_macro_halo,
    "channel_width": _check_channel_width,
    "boundary_affinity_ratio": _check_boundary_affinity,
    "macro_area_ratio_cap": _check_macro_area_ratio_cap,
    "core_utilization_range": _check_core_utilization_range,
    "aspect_ratio_target": _check_aspect_ratio_target,
    "pin_access_keepout": _check_pin_access_keepout,
    "high_interconnect_macro_cluster": _check_high_interconnect_cluster,
}


def _evaluate_rule(rule: dict[str, Any], category: str, spec: dict[str, Any], layout: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    sev = "hard_error" if category == "hard_constraint" else "soft_warning"
    conv = lambda val: _to_canon(val, rule.get("unit"), spec["units"], spec["evaluation_stage"])
    metrics, viols = RULE_CHECKERS[rule["kind"]](rule, sev, spec, layout, conv)
    return {
        "rule_id": rule["rule_id"],
        "kind": rule["kind"],
        "category": category,
        "passed": len(viols) == 0,
        "checked": True,
        "violation_count": len(viols),
        "metrics": metrics,
    }, viols


def evaluate_metric(metric: str, layout: dict[str, Any], params: dict[str, Any] | None = None) -> tuple[float, str]:
    """Evaluate one of the 4 formalized ModelSpec metrics in exact stage units."""
    stage, su = layout["stage"], layout["units"]
    if metric not in SUPPORTED_METRICS_BY_STAGE[stage]:
        raise ModelSpecValidationError("unsupported_metric", f"metric '{metric}' unsupported at stage '{stage}'")
    params = params or {}

    if metric == "weighted_macro_center_hpwl":
        points: dict[str, tuple[float, float]] = {}
        for m in layout["macros"]:
            if m["box"] is None:
                raise ModelSpecValidationError("unplaced_macro", f"cannot compute HPWL for unplaced macro {m['id']}")
            points[m["id"]] = ((m["box"][0] + m["box"][2]) / 2.0, (m["box"][1] + m["box"][3]) / 2.0)
        points.update({pid: (float(px), float(py)) for pid, (px, py) in layout["ports"].items()})
        total = 0.0
        for net in layout["nets"]:
            coords = [points[ep["inst"]] for ep in net["endpoints"] if ep["inst"] in points]
            if len(coords) >= 2:
                xs, ys = [c[0] for c in coords], [c[1] for c in coords]
                total += float(net.get("weight", 1.0)) * ((max(xs) - min(xs)) + (max(ys) - min(ys)))
        return _to_um_or_grid(total, su, stage), su["distance_unit"]

    if metric == "pin_based_hpwl_um":
        dbu = su["dbu_per_micron"]
        total_dbu = 0
        for net in layout["nets"]:
            pts: list[tuple[int, int]] = []
            for ep in net["endpoints"]:
                inst, pin = ep["inst"], ep.get("pin")
                if inst == "PIN":
                    if pin not in layout["ports"]:
                        raise ModelSpecValidationError("unresolved_pin", f"missing IO port {pin}")
                    pts.append((int(layout["ports"][pin][0]), int(layout["ports"][pin][1])))
                elif inst in layout["macro_map"] or inst in layout["stdcell_map"]:
                    obj = layout["macro_map"].get(inst) or layout["stdcell_map"][inst]
                    if obj["box"] is None:
                        raise ModelSpecValidationError("unplaced_macro", f"unplaced instance {inst}")
                    if pin not in obj["pins"]:
                        raise ModelSpecValidationError("unresolved_pin", f"missing pin {inst}/{pin}")
                    tx, ty = _transform_pin(*obj["pins"][pin], obj["width"], obj["height"], obj["orient"])
                    pts.append((int(obj["x"] + tx), int(obj["y"] + ty)))
                else:
                    raise ModelSpecValidationError("unresolved_endpoint", f"unknown net endpoint {inst}/{pin}")
            if pts:
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                total_dbu += (max(xs) - min(xs)) + (max(ys) - min(ys))
        return total_dbu / float(dbu), "um"

    targets = params.get("target_macro_ids") or [m["id"] for m in layout["macros"]]
    dists = []
    for tid in targets:
        m = layout["macro_map"].get(tid)
        if m is None or m["box"] is None:
            raise ModelSpecValidationError("unplaced_macro", f"cannot compute boundary distance for {tid}")
        dists.append(_to_um_or_grid(_boundary_distance(m["box"], layout["core_rect"]), su, stage))
    if metric == "mean_boundary_distance_um":
        return (sum(dists) / len(dists)) if dists else 0.0, ("um" if stage != "L0_toy_geometry" else "grid_unit")
    delta = float(params.get("delta", 0.0))
    return (sum(1 for d in dists if d <= delta + _eps(stage)) / len(dists)) if dists else 0.0, "ratio"


def _compute_ieda_equivalent_flags(rule_results: list[dict[str, Any]]) -> dict[str, Any]:
    by_kind = {r["kind"]: r for r in rule_results}
    core_ok = by_kind["core_boundary"]["passed"] if "core_boundary" in by_kind else None
    ov_ok = by_kind["non_overlap"]["passed"] if "non_overlap" in by_kind else None
    gr = by_kind.get("grid")
    row_ok = (gr["passed"] and gr["metrics"].get("stdcell_row_violations", 0) == 0) if gr else None
    pwr_ok = (gr["metrics"].get("stdcell_power_orient_violations", 0) == 0) if gr else None
    checks = [v for v in (core_ok, ov_ok, row_ok, pwr_ok) if v is not None]
    return {"core_range_ok": core_ok, "overlap_ok": ov_ok, "row_site_alignment_ok": row_ok, "power_alignment_ok": pwr_ok, "ieda_native_subset_passed": all(checks) if checks else None}


def check_model_spec(spec: dict[str, Any], layout: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run full fail-closed ModelSpec validation, conflict detection, geometry checks, and objective evaluation."""
    catalog = load_rules_catalog()
    model_spec_id = spec.get("model_spec_id", "UNKNOWN") if isinstance(spec, dict) else "UNKNOWN"
    stage = spec.get("evaluation_stage", "UNKNOWN") if isinstance(spec, dict) else "UNKNOWN"
    case_id = layout.get("case_id", "STATIC_SPEC_ONLY") if isinstance(layout, dict) else "STATIC_SPEC_ONLY"

    def _reject_result(status: str, reason: str, rule_ids: list[str] | None = None) -> dict[str, Any]:
        return {
            "schema_version": "pd04-check-result-v1", "model_spec_id": str(model_spec_id), "case_id": str(case_id),
            "evaluation_stage": str(stage), "status": status, "passed_hard_constraints": False, "passed_soft_preferences": False,
            "conflict_detected": False, "conflict_policy": CONFLICT_POLICY, "conflict_policy_enforced": True,
            "spec_conflicts": [], "hard_violations": [], "soft_violations": [], "violated_rule_ids": sorted(set(rule_ids or [])),
            "rule_results": [], "objectives": None, "ieda_equivalent_flags": {},
            "unsupported_reasons": [reason] if status == "REJECTED_UNSUPPORTED_METRIC" else [], "summary": reason,
        }

    try:
        validate_spec_fail_closed(spec, catalog=catalog)
    except ModelSpecValidationError as exc:
        st = "REJECTED_UNSUPPORTED_METRIC" if exc.code == "unsupported_metric" else "REJECTED_INVALID_SPEC"
        return _reject_result(st, str(exc), exc.rule_ids)

    layout_canon: dict[str, Any] | None = None
    if layout is not None:
        if layout.get("evaluation_stage") != stage:
            return _reject_result("REJECTED_INVALID_SPEC", f"stage mismatch: spec={stage}, layout={layout.get('evaluation_stage')}")
        try:
            layout_canon = _canonicalize_layout(layout, spec["units"], stage)
        except (ModelSpecValidationError, ValueError) as exc:
            return _reject_result("REJECTED_INVALID_SPEC", str(exc))

    conflicts = detect_spec_conflicts(spec, layout_canon)
    rule_results, hard_violations, soft_violations = [], [], []
    if layout_canon is not None:
        known_kinds = {r["kind"] for r in catalog["rules"]}
        for hc in spec["hard_constraints"]:
            res, viols = _evaluate_rule(hc, "hard_constraint", spec, layout_canon)
            rule_results.append(res)
            hard_violations.extend(viols)
        for sp in spec.get("soft_preferences", []):
            if sp["kind"] in known_kinds:
                res, viols = _evaluate_rule(sp, "soft_preference", spec, layout_canon)
                rule_results.append(res)
                soft_violations.extend(viols)

    objectives = None
    unsupported_reasons: list[str] = []
    if layout_canon is not None and not conflicts:
        obj = spec["objective"]
        try:
            pm_val, pm_unit = evaluate_metric(obj["primary_metric"], layout_canon, obj.get("metric_params"))
            sec_out = []
            for term in obj.get("secondary_terms", []):
                tv, tu = evaluate_metric(term["metric"], layout_canon, {"delta": term["delta"]} if term.get("delta") is not None else None)
                sec_out.append({
                    "metric": term["metric"], "direction": term["direction"], "value": round(tv, 6), "unit": tu,
                    "priority": term.get("priority"), "weight": term.get("weight"),
                    "normalization_ref": term.get("normalization_ref"), "epsilon_bound": term.get("epsilon_bound"),
                })
            objectives = {
                "template_id": obj["template_id"], "combination_mode": obj["combination_mode"],
                "primary": {"metric": obj["primary_metric"], "direction": obj["direction"], "value": round(pm_val, 6), "unit": pm_unit},
                "secondary_terms": sec_out,
            }
        except ModelSpecValidationError as exc:
            unsupported_reasons.append(f"objective_skipped_preplacement: {exc}")

    viol_rids = sorted({rid for c in conflicts for rid in c["conflicting_rule_ids"]} | {v["rule_id"] for v in hard_violations})
    passed_hard = (not conflicts) and (len(hard_violations) == 0)
    passed_soft = len(soft_violations) == 0

    if conflicts:
        status, summary = "ABORT_SPEC_CONFLICT", f"ABORTED on {len(conflicts)} spec conflict(s) involving {viol_rids}; no hard constraints relaxed."
    elif hard_violations:
        status, summary = "FAIL_HARD_CONSTRAINT", f"FAILED {len(hard_violations)} hard violation(s) across rules {viol_rids}."
    elif soft_violations:
        status, summary = "PASS_WITH_SOFT_WARNINGS", f"PASSED all hard constraints; {len(soft_violations)} soft preference warning(s)."
    else:
        status, summary = "PASS", f"PASSED all {len(spec['hard_constraints'])} hard constraints cleanly."

    result = {
        "schema_version": "pd04-check-result-v1", "model_spec_id": spec["model_spec_id"], "case_id": case_id,
        "evaluation_stage": stage, "status": status, "passed_hard_constraints": passed_hard,
        "passed_soft_preferences": passed_soft, "conflict_detected": bool(conflicts),
        "conflict_policy": CONFLICT_POLICY, "conflict_policy_enforced": True,
        "spec_conflicts": conflicts, "hard_violations": hard_violations, "soft_violations": soft_violations,
        "violated_rule_ids": viol_rids, "rule_results": rule_results, "objectives": objectives,
        "ieda_equivalent_flags": _compute_ieda_equivalent_flags(rule_results),
        "unsupported_reasons": unsupported_reasons, "summary": summary,
    }
    errs = validate_against_schema(result, load_schema(ROOT / "schemas/modelspec_check_result.schema.json"))
    if errs:
        raise RuntimeError("Internal check_result schema violation: " + "; ".join(errs[:5]))
    return result
