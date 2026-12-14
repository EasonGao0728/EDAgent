"""Build & pre-check the 36-run EDA-PD-05 development-set parameter sweep matrix."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PD01_DATA = ROOT.parent / "EDA-PD-01/data"
PD04_SRC = ROOT.parent / "EDA-PD-04/src"
if str(PD04_SRC) not in sys.path:
    sys.path.insert(0, str(PD04_SRC))

from def_adapter import pd01_profile_to_layout_state  # noqa: E402
from geometry_checker import check_model_spec  # noqa: E402
from schema_validator import assert_valid_schema, load_schema  # noqa: E402

DEV_CASES = ["tinyram", "sky130_sram_pair", "swerv_nangate45"]
HOLDOUT_CASES_EXCLUDED = ["ariane133_holdout", "ariane136_holdout", "bp_quad_holdout", "bp_be_holdout"]

SITE_GRID = {
    "nangate45": (0.19, 1.4),
    "sky130": (0.46, 2.72),
}


def _snap_core_rect(orig_core: list[float], scale: float, aspect_ratio: float, pdk: str) -> list[float]:
    """Compute site-grid-snapped core_rect preserving target area = orig_area * scale^2 and H/W ~= aspect_ratio."""
    x0, y0, x1, y1 = orig_core
    orig_area = (x1 - x0) * (y1 - y0)
    target_area = orig_area * (scale ** 2)
    raw_w = math.sqrt(target_area / aspect_ratio)
    raw_h = target_area / raw_w
    sw, sh = SITE_GRID[pdk]
    snapped_w = max(1, round(raw_w / sw)) * sw
    snapped_h = max(1, round(raw_h / sh)) * sh
    return [round(x0, 4), round(y0, 4), round(x0 + snapped_w, 4), round(y0 + snapped_h, 4)]


def _precheck_with_pd04(
    lstate: dict[str, Any],
    core_rect: list[float],
    params: dict[str, Any],
    pdk: str,
) -> tuple[str, float, list[str]]:
    """Run EDA-PD-04 static floorplan pre-check (MS-CORE_BOUNDARY, MS-MACRO_AREA_RATIO_CAP, MS-CORE_UTILIZATION_RANGE, MS-ASPECT_RATIO_TARGET)."""
    st = json.loads(json.dumps(lstate))
    st["core_rect"] = core_rect
    sw, sh = SITE_GRID[pdk]
    spec = {
        "schema_version": "pd02-modelspec-v1",
        "model_spec_id": f"MSPEC-SWP-{st['case_id'].upper()}",
        "request_id": f"req_swp_{st['case_id']}",
        "base_state_id": f"pd05_precheck_{st['case_id']}",
        "evaluation_stage": "L1_real_macro_legal",
        "units": {"distance_unit": "um", "dbu_per_micron": st["units"]["dbu_per_micron"], "area_unit": "um^2"},
        "variables": {
            "movable_macro_ids": [m["id"] for m in st["macros"]],
            "fixed_macro_ids": [],
            "allow_rotation": False,
            "allow_core_resize": False,
        },
        "objective": {
            "template_id": "legal_then_min_pin_hpwl_proxy",
            "primary_metric": "weighted_macro_center_hpwl",
            "direction": "minimize",
            "combination_mode": "single",
            "secondary_terms": [],
        },
        "hard_constraints": [
            {"rule_id": "MS-CORE_BOUNDARY", "kind": "core_boundary", "params": {"core_rect": core_rect}, "unit": "um"},
            {"rule_id": "MS-MACRO_AREA_RATIO_CAP", "kind": "macro_area_ratio_cap", "params": {"max_ratio": 0.45}, "unit": "ratio"},
            {"rule_id": "MS-CORE_UTILIZATION_RANGE", "kind": "core_utilization_range", "params": {"min_util": 0.03, "max_util": 0.80, "stdcell_excl_max": 0.75}, "unit": "ratio"},
            {"rule_id": "MS-ASPECT_RATIO_TARGET", "kind": "aspect_ratio_target", "params": {"min_aspect_ratio": 0.5, "max_aspect_ratio": 2.0, "site_width": sw, "site_height": sh}, "unit": "ratio"},
        ],
        "soft_preferences": [],
        "conflict_policy": "report_and_abort_never_relax_hard_constraints",
        "assumptions": ["EDA-PD-05 pre-execution ModelSpec geometry precheck"],
        "limitations": ["Pre-placement area and aspect-ratio feasibility only"],
        "host_status": "accepted_template",
    }
    res = check_model_spec(spec, st)
    ratio = next(
        (rr["metrics"].get("macro_area_ratio", 0.0) for rr in res["rule_results"] if rr["rule_id"] == "MS-MACRO_AREA_RATIO_CAP"),
        0.0,
    )
    return res["status"], float(ratio), list(res["violated_rule_ids"])


def build_sweep_matrix() -> dict[str, Any]:
    """Generate 36 deterministic development-set sweep runs (16 tinyram + 10 sky130_sram_pair + 10 swerv_nangate45)."""
    profiles = {}
    for cid in DEV_CASES:
        prof = json.loads((PD01_DATA / f"profile/{cid}.profile.json").read_text(encoding="utf-8"))
        inp = json.loads((PD01_DATA / f"inputs/{cid}.inputs.json").read_text(encoding="utf-8"))
        profiles[cid] = (prof, inp, pd01_profile_to_layout_state(prof, inp, adapted_1p6x=False))

    # (case_id, pdk, factor, core_scale, aspect_ratio, halo, channel, density, stages, budget)
    plan_specs: list[tuple[str, str, str, float, float, float, float, float, list[str], dict[str, int]]] = []

    full_stages = ["import_netlist", "floorplan", "macro_placement", "placement", "validate", "cts", "routing", "drc"]
    mp_pl_stages = ["import_netlist", "floorplan", "macro_placement", "placement", "validate", "export_def"]
    tiny_b = {"cpu_threads": 4, "memory_gb": 8, "timeout_s": 1200}
    sky_b = {"cpu_threads": 2, "memory_gb": 4, "timeout_s": 300}
    swerv_b = {"cpu_threads": 4, "memory_gb": 8, "timeout_s": 1800}

    # 1. tinyram (16 runs: baseline + scale + aspect_ratio + halo + channel + density + joint)
    plan_specs.extend([
        ("tinyram", "nangate45", "baseline", 1.0, 1.012, 0.0, 0.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "core_scale", 1.15, 1.0, 4.0, 8.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "core_scale", 1.30, 1.0, 4.0, 8.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "core_scale", 1.45, 1.0, 4.0, 8.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "aspect_ratio", 1.15, 0.75, 4.0, 8.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "aspect_ratio", 1.15, 1.25, 4.0, 8.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "aspect_ratio", 1.15, 1.50, 4.0, 8.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "macro_halo", 1.15, 1.0, 2.0, 8.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "macro_halo", 1.15, 1.0, 4.0, 8.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "macro_halo", 1.15, 1.0, 6.0, 12.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "channel_width", 1.15, 1.0, 2.0, 4.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "channel_width", 1.15, 1.0, 4.0, 10.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "channel_width", 1.15, 1.0, 4.0, 14.0, 0.60, full_stages, tiny_b),
        ("tinyram", "nangate45", "target_density", 1.15, 1.0, 4.0, 8.0, 0.45, full_stages, tiny_b),
        ("tinyram", "nangate45", "target_density", 1.15, 1.0, 4.0, 8.0, 0.75, full_stages, tiny_b),
        ("tinyram", "nangate45", "joint_recommended", 1.25, 1.0, 4.0, 10.0, 0.55, full_stages, tiny_b),
    ])

    # 2. sky130_sram_pair (10 runs: fast 6-stage MP+PL+validate+export_def sweep)
    plan_specs.extend([
        ("sky130_sram_pair", "sky130", "baseline", 1.0, 1.0, 0.0, 0.0, 0.12, mp_pl_stages, sky_b),
        ("sky130_sram_pair", "sky130", "core_scale", 0.85, 1.0, 10.0, 20.0, 0.15, mp_pl_stages, sky_b),
        ("sky130_sram_pair", "sky130", "core_scale", 0.75, 1.0, 10.0, 20.0, 0.20, mp_pl_stages, sky_b),
        ("sky130_sram_pair", "sky130", "aspect_ratio", 1.0, 0.75, 10.0, 20.0, 0.12, mp_pl_stages, sky_b),
        ("sky130_sram_pair", "sky130", "aspect_ratio", 1.0, 1.25, 10.0, 20.0, 0.12, mp_pl_stages, sky_b),
        ("sky130_sram_pair", "sky130", "macro_halo", 1.0, 1.0, 10.0, 20.0, 0.12, mp_pl_stages, sky_b),
        ("sky130_sram_pair", "sky130", "macro_halo", 1.0, 1.0, 25.0, 50.0, 0.12, mp_pl_stages, sky_b),
        ("sky130_sram_pair", "sky130", "channel_width", 1.0, 1.0, 10.0, 40.0, 0.12, mp_pl_stages, sky_b),
        ("sky130_sram_pair", "sky130", "target_density", 1.0, 1.0, 10.0, 20.0, 0.25, mp_pl_stages, sky_b),
        ("sky130_sram_pair", "sky130", "joint_recommended", 0.90, 1.0, 15.0, 30.0, 0.15, mp_pl_stages, sky_b),
    ])

    # 3. swerv_nangate45 (10 runs: tests high-macro-ratio 47.42% boundary -> controlled expansion)
    plan_specs.extend([
        ("swerv_nangate45", "nangate45", "baseline", 1.0, 1.003, 0.0, 0.0, 0.60, mp_pl_stages, swerv_b),
        ("swerv_nangate45", "nangate45", "core_scale", 1.15, 1.0, 4.0, 8.0, 0.55, mp_pl_stages, swerv_b),
        ("swerv_nangate45", "nangate45", "core_scale", 1.30, 1.0, 4.0, 8.0, 0.50, mp_pl_stages, swerv_b),
        ("swerv_nangate45", "nangate45", "core_scale", 1.45, 1.0, 4.0, 8.0, 0.45, mp_pl_stages, swerv_b),
        ("swerv_nangate45", "nangate45", "aspect_ratio", 1.30, 0.80, 4.0, 8.0, 0.50, mp_pl_stages, swerv_b),
        ("swerv_nangate45", "nangate45", "aspect_ratio", 1.30, 1.25, 4.0, 8.0, 0.50, mp_pl_stages, swerv_b),
        ("swerv_nangate45", "nangate45", "macro_halo", 1.30, 1.0, 2.0, 8.0, 0.50, mp_pl_stages, swerv_b),
        ("swerv_nangate45", "nangate45", "macro_halo", 1.30, 1.0, 6.0, 12.0, 0.50, mp_pl_stages, swerv_b),
        ("swerv_nangate45", "nangate45", "target_density", 1.30, 1.0, 4.0, 8.0, 0.40, mp_pl_stages, swerv_b),
        ("swerv_nangate45", "nangate45", "joint_recommended", 1.35, 1.0, 4.0, 10.0, 0.45, mp_pl_stages, swerv_b),
    ])

    runs = []
    for idx, (cid, pdk, factor, sc, ar, halo, chan, dens, stages, budget) in enumerate(plan_specs, 1):
        _, _, base_state = profiles[cid]
        core_rect = list(base_state["core_rect"]) if factor == "baseline" else _snap_core_rect(base_state["core_rect"], sc, ar, pdk)
        params = {
            "core_scale": sc,
            "aspect_ratio": ar,
            "macro_halo_um": halo,
            "min_channel_um": chan,
            "target_density": dens,
        }
        st_code, ratio, viols = _precheck_with_pd04(base_state, core_rect, params, pdk)
        runs.append({
            "run_id": f"SWP-{idx:03d}",
            "case_id": cid,
            "pdk": pdk,
            "sweep_factor": factor,
            "params": params,
            "derived_core_rect_um": core_rect,
            "pd04_precheck_status": st_code,
            "pd04_precheck_macro_area_ratio": round(ratio, 6),
            "pd04_precheck_violated_rules": viols,
            "target_stages": stages,
            "budget": budget,
            "execution_status": "PENDING_DISK_UNLOCK",
        })

    matrix = {
        "schema_version": "pd05-sweep-matrix-v1",
        "generated_at": "2026-12-13T01:18:00+08:00",
        "dev_cases": DEV_CASES,
        "holdout_cases_excluded": HOLDOUT_CASES_EXCLUDED,
        "safety_gates": {
            "min_disk_avail_gb": 20,
            "max_active_ieda_procs": 0,
            "max_pd01_mb": 450,
            "cleanup_large_artifacts": True,
        },
        "run_count": len(runs),
        "runs": runs,
    }
    assert_valid_schema(matrix, load_schema(ROOT / "schemas/sweep_matrix_v1.schema.json"), label="sweep_matrix_v1")
    out = ROOT / "data/sweep_matrix_v1.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(matrix, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Built & prechecked {out}: {len(runs)} runs across {len(DEV_CASES)} dev cases")
    return matrix


if __name__ == "__main__":
    build_sweep_matrix()
