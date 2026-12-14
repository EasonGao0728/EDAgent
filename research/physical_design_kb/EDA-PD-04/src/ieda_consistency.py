"""Cross-checker consistency driver comparing PD04 standalone geometry checker against
real iEDA outputs, EDAgent def_validation / macro_stages / geometry.py, and PD-01 profiles.
"""
from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from def_adapter import def_to_layout_state, pd01_profile_to_layout_state, toy_case_to_layout_state  # noqa: E402
from geometry_checker import check_model_spec  # noqa: E402

def _resolve_edagent_root() -> Path:
    import os
    if os.environ.get("EDAGENT_ROOT"):
        return Path(os.environ["EDAGENT_ROOT"]).resolve()
    for p in Path(__file__).resolve().parents:
        if (p / "macro_agent/algorithm_agent.py").is_file():
            return p
    return Path("EDAgent")

EDAGENT_ROOT = _resolve_edagent_root()
TINYRAM_EVIDENCE_DIR = Path(
    os.environ.get("SRTP_TINYRAM_EVIDENCE_DIR") or r"C:\Users\YT\Desktop\SRTP\EDA\evidence\任务交付物-tinyram"
)
PD01_DATA_DIR = ROOT.parent / "EDA-PD-01/data"


def _base_tinyram_ieda_parity_spec(*, include_physical_extensions: bool = False) -> dict[str, Any]:
    hcs: list[dict[str, Any]] = [
        {
            "rule_id": "MS-CORE_BOUNDARY",
            "kind": "core_boundary",
            "params": {"core_rect": [2.09, 5.6, 96.14, 100.8], "include_stdcells": True, "check_die_bounds": True},
            "unit": "um",
        },
        {
            "rule_id": "MS-GRID",
            "kind": "grid",
            "params": {"step_x": 1, "step_y": 1, "allowed_orientations": ["N"], "apply_to_macros": True, "check_stdcell_rows": True},
            "unit": "dbu",
        },
        {
            "rule_id": "MS-FIXED_MACROS",
            "kind": "fixed_macros",
            "params": {"ids": ["gen_2946_", "gen_5929_"], "require_fixed_status": True},
            "unit": None,
        },
        {
            "rule_id": "MS-NON_OVERLAP",
            "kind": "non_overlap",
            "params": {"scope": "all_placed"},
            "unit": "um",
        },
        {
            "rule_id": "MS-BLOCKAGES",
            "kind": "blockages",
            "params": {"respect_all_keepouts": True, "fail_on_unmodeled_def_blockages": True},
            "unit": "um",
        },
    ]
    if include_physical_extensions:
        hcs.extend([
            {
                "rule_id": "MS-MACRO_HALO",
                "kind": "macro_halo",
                "params": {"halo_x": 4.0, "halo_y": 4.0, "check_stdcells": True, "enforce_core_edge": False},
                "unit": "um",
            },
            {
                "rule_id": "MS-CHANNEL_WIDTH",
                "kind": "channel_width",
                "params": {"min_channel": 8.0, "allow_abutment": False},
                "unit": "um",
            },
            {
                "rule_id": "MS-MACRO_AREA_RATIO_CAP",
                "kind": "macro_area_ratio_cap",
                "params": {"max_ratio": 0.40},
                "unit": "ratio",
            },
        ])
    return {
        "schema_version": "pd02-modelspec-v1",
        "model_spec_id": "MSPEC-TINYRAM-IEDA-PARITY",
        "request_id": "req_tinyram_ieda_parity_01",
        "base_state_id": "tinyram_final_def_v1",
        "evaluation_stage": "L3_full_backend",
        "units": {"distance_unit": "um", "dbu_per_micron": 2000, "area_unit": "um^2"},
        "variables": {
            "movable_macro_ids": ["placeholder_movable"],
            "fixed_macro_ids": ["gen_2946_", "gen_5929_"],
            "allow_rotation": False,
            "allowed_orientations": ["N"],
            "allow_core_resize": False,
        },
        "objective": {
            "template_id": "legal_then_min_pin_hpwl_proxy",
            "primary_metric": "mean_boundary_distance_um",
            "direction": "minimize",
            "combination_mode": "single",
            "secondary_terms": [],
        },
        "hard_constraints": hcs,
        "soft_preferences": [],
        "conflict_policy": "report_and_abort_never_relax_hard_constraints",
        "knowledge_refs": ["KB-DRC-001", "KB-HEU-001", "KB-HEU-002"],
        "assumptions": ["tinyram Nangate45 2000 DBU/um routed DEF baseline"],
        "limitations": ["Independent geometric check does not re-run iDRC or SPEF STA"],
        "host_status": "accepted_template",
    }


def _toy_spec(toy_case: dict[str, Any]) -> dict[str, Any]:
    core = toy_case["core"]
    mov = [m["id"] for m in toy_case["macros"] if not m.get("fixed", False)]
    fix = [m["id"] for m in toy_case["macros"] if m.get("fixed", False)]
    return {
        "schema_version": "pd02-modelspec-v1",
        "model_spec_id": f"MSPEC-TOY-{toy_case['case_id'].upper()}",
        "request_id": f"req_toy_{toy_case['case_id']}",
        "base_state_id": f"toy_{toy_case['case_id']}_base",
        "evaluation_stage": "L0_toy_geometry",
        "units": {"distance_unit": "grid_unit", "dbu_per_micron": None, "area_unit": "grid_unit^2"},
        "variables": {
            "movable_macro_ids": mov,
            "fixed_macro_ids": fix,
            "allow_rotation": False,
            "allowed_orientations": ["R0"],
            "allow_core_resize": False,
        },
        "objective": {
            "template_id": "legal_then_min_weighted_hpwl",
            "primary_metric": "weighted_macro_center_hpwl",
            "direction": "minimize",
            "combination_mode": "single",
            "secondary_terms": [],
        },
        "hard_constraints": [
            {"rule_id": "MS-CORE_BOUNDARY", "kind": "core_boundary", "params": {"core_rect": [core["x"], core["y"], core["x"] + core["width"], core["y"] + core["height"]]}, "unit": "grid_unit"},
            {"rule_id": "MS-GRID", "kind": "grid", "params": {"step_x": toy_case["grid"], "step_y": toy_case["grid"], "origin_x": core["x"], "origin_y": core["y"], "allowed_orientations": ["R0"]}, "unit": "grid_unit"},
            {"rule_id": "MS-FIXED_MACROS", "kind": "fixed_macros", "params": {"ids": fix}, "unit": None},
            {"rule_id": "MS-NON_OVERLAP", "kind": "non_overlap", "params": {"scope": "macros_only"}, "unit": "grid_unit"},
            {"rule_id": "MS-MIN_SPACING", "kind": "min_spacing", "params": {"min_gap": toy_case["min_spacing"]}, "unit": "grid_unit"},
            {"rule_id": "MS-BLOCKAGES", "kind": "blockages", "params": {"respect_all_keepouts": True}, "unit": "grid_unit"},
            {"rule_id": "MS-TARGET_SCOPE", "kind": "target_scope", "params": {"allowed_ids": mov}, "unit": None},
        ],
        "soft_preferences": [],
        "conflict_policy": "report_and_abort_never_relax_hard_constraints",
        "assumptions": ["L0 toy geometry parity verification against EDAgent macro_agent/geometry.py"],
        "limitations": ["Macro-center proxy only"],
        "host_status": "accepted_template",
    }


def run_consistency_suite() -> dict[str, Any]:
    """Run all 4 consistency tracks and return structured pass/fail report."""
    report: dict[str, Any] = {"tracks": {}, "all_passed": True}

    # Track A & B: Real iEDA tinyram DEF + controlled fault injection
    def_path = TINYRAM_EVIDENCE_DIR / "final.def"
    acc_path = TINYRAM_EVIDENCE_DIR / "acceptance.json"
    if def_path.is_file() and acc_path.is_file():
        acc = json.loads(acc_path.read_text(encoding="utf-8"))
        tiny_state = def_to_layout_state(
            def_path,
            case_id="tinyram",
            evaluation_stage="L3_full_backend",
            core_rect_um=[2.09, 5.6, 96.14, 100.8],
            macro_sizes_um={"fakeram45_32x32": (19.57, 40.6)},
            fallback_stdcell_widths_dbu={"LOGIC0_X1": 760, "LOGIC1_X1": 760},
        )
        # Clean iEDA parity check (5 native-equivalent rules)
        res_native = check_model_spec(_base_tinyram_ieda_parity_spec(include_physical_extensions=False), tiny_state)
        native_ok = res_native["passed_hard_constraints"] and res_native["ieda_equivalent_flags"]["ieda_native_subset_passed"] is True
        expected_native_ok = bool(acc["independent"]["passed"] and acc["macro_placement"]["passed"])

        # Extended physical check (exposes tinyram's 3.9425 um narrow channel & stdcell halo intrusion)
        res_ext = check_model_spec(_base_tinyram_ieda_parity_spec(include_physical_extensions=True), tiny_state)
        ext_expected_fail = (
            not res_ext["passed_hard_constraints"]
            and "MS-CHANNEL_WIDTH" in res_ext["violated_rule_ids"]
            and "MS-MACRO_HALO" in res_ext["violated_rule_ids"]
        )

        report["tracks"]["track_a_tinyram_ieda_def"] = {
            "passed": native_ok == expected_native_ok and native_ok and ext_expected_fail,
            "native_parity_status": res_native["status"],
            "ieda_equivalent_flags": res_native["ieda_equivalent_flags"],
            "expected_acceptance_passed": expected_native_ok,
            "physical_extension_status": res_ext["status"],
            "physical_extension_violated_rules": res_ext["violated_rule_ids"],
            "tinyram_observed_channel_um": next(
                (r["metrics"].get("min_observed_channel") for r in res_ext["rule_results"] if r["rule_id"] == "MS-CHANNEL_WIDTH"),
                None,
            ),
            "tinyram_halo_stdcell_intrusions": next(
                (r["metrics"].get("stdcell_halo_intrusions") for r in res_ext["rule_results"] if r["rule_id"] == "MS-MACRO_HALO"),
                None,
            ),
        }

        # Track B: 6 Controlled Fault-Injection Mutations on real tinyram DEF state (surgical single-rule faults)
        parity_spec = _base_tinyram_ieda_parity_spec(include_physical_extensions=False)
        mov_spec = _base_tinyram_ieda_parity_spec(include_physical_extensions=False)
        mov_spec["variables"]["movable_macro_ids"] = ["gen_2946_", "gen_5929_"]
        mov_spec["variables"]["fixed_macro_ids"] = []
        mov_spec["hard_constraints"] = [hc for hc in mov_spec["hard_constraints"] if hc["kind"] != "fixed_macros"]
        mutations = []

        # B1: Out of core macro (mirrors iPL Core Range Violated Count > 0)
        s_core = copy.deepcopy(tiny_state)
        s_core["macros"][0]["x"] = -100
        s_core["macros"][0]["fixed"] = False
        s_core["macros"][0]["status"] = "PLACED"
        s_core["stdcells"] = []
        mutations.append(("out_of_core", mov_spec, s_core, "MS-CORE_BOUNDARY", "core_range_ok", False))

        # B2: Overlapping macros (mirrors iPL Overlap Violated Count > 0)
        s_ov = copy.deepcopy(tiny_state)
        s_ov["macros"][1]["x"] = s_ov["macros"][0]["x"] + 2000
        for m in s_ov["macros"]:
            m["fixed"] = False
            m["status"] = "PLACED"
        s_ov["stdcells"] = []
        mutations.append(("macro_overlap", mov_spec, s_ov, "MS-NON_OVERLAP", "overlap_ok", False))

        # B3: Off-site stdcell (mirrors iPL Row/Site Alignment Violated Count > 0)
        s_row = copy.deepcopy(tiny_state)
        s_row["stdcells"] = [c for c in s_row["stdcells"] if not c["is_filler"]][:1]
        s_row["stdcells"][0]["x"] += 1
        mutations.append(("stdcell_off_site", parity_spec, s_row, "MS-GRID", "row_site_alignment_ok", False))

        # B4: Power-rail row orientation mismatch (mirrors iPL Power Alignment Violated Count > 0)
        s_pwr = copy.deepcopy(tiny_state)
        s_pwr["stdcells"][0]["orientation"] = "FS" if s_pwr["stdcells"][0]["orientation"] == "N" else "N"
        mutations.append(("stdcell_power_orient_mismatch", parity_spec, s_pwr, "MS-GRID", "power_alignment_ok", False))

        # B5: Fixed macro moved vs baseline_snapshot (mirrors def_validation fixed_instance_changed)
        s_fix = copy.deepcopy(tiny_state)
        s_fix["macros"][0]["x"] += 380
        s_fix["stdcells"] = []
        mutations.append(("fixed_macro_moved", parity_spec, s_fix, "MS-FIXED_MACROS", None, None))

        # B6: Unmodeled DEF blockage present (mirrors def_validation unsupported_mandatory_constraint:BLOCKAGES)
        s_blk = copy.deepcopy(tiny_state)
        s_blk["blockages"].append({"id": "def_blk_injected", "type": "placement", "rect": [140000, 140000, 160000, 160000]})
        mutations.append(("def_blockage_intrusion", parity_spec, s_blk, "MS-BLOCKAGES", None, None))

        b_cases = []
        b_all_ok = True
        for name, used_spec, m_state, exp_rule, flag_key, exp_flag in mutations:
            r = check_model_spec(used_spec, m_state)
            ok = (not r["passed_hard_constraints"]) and (r["violated_rule_ids"] == [exp_rule])
            if flag_key is not None:
                ok = ok and (r["ieda_equivalent_flags"][flag_key] is exp_flag)
            b_all_ok = b_all_ok and ok
            b_cases.append({"case": name, "passed": ok, "expected_rule": exp_rule, "actual_rules": r["violated_rule_ids"]})
        report["tracks"]["track_b_tinyram_fault_mutations"] = {"passed": b_all_ok, "cases": b_cases}
    else:
        report["tracks"]["track_a_tinyram_ieda_def"] = {"passed": False, "reason": "tinyram evidence files missing"}
        report["tracks"]["track_b_tinyram_fault_mutations"] = {"passed": False, "reason": "tinyram evidence files missing"}

    # Track C: 4 PD-01 real benchmark profiles vs server MP / backend results
    pd01_cases_cfg = [
        ("sky130_sram_pair", False, True),
        ("tinyram", False, True),
        ("swerv_nangate45", False, False),
        ("bp_fe", False, False),
        ("bp_fe", True, True),
    ]
    c_results = []
    c_all_ok = True
    for cid, is_1p6x, exp_pass in pd01_cases_cfg:
        prof = json.loads((PD01_DATA_DIR / f"profile/{cid}.profile.json").read_text(encoding="utf-8"))
        inp = json.loads((PD01_DATA_DIR / f"inputs/{cid}.inputs.json").read_text(encoding="utf-8"))
        lstate = pd01_profile_to_layout_state(prof, inp, adapted_1p6x=is_1p6x)
        spec = {
            "schema_version": "pd02-modelspec-v1",
            "model_spec_id": f"MSPEC-PD01-{lstate['case_id'].upper()}",
            "request_id": f"req_pd01_{lstate['case_id']}",
            "base_state_id": f"pd01_{lstate['case_id']}",
            "evaluation_stage": "L1_real_macro_legal",
            "units": {"distance_unit": "um", "dbu_per_micron": lstate["units"]["dbu_per_micron"], "area_unit": "um^2"},
            "variables": {
                "movable_macro_ids": [m["id"] for m in lstate["macros"]],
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
                {"rule_id": "MS-CORE_BOUNDARY", "kind": "core_boundary", "params": {"core_rect": lstate["core_rect"]}, "unit": "um"},
                {"rule_id": "MS-MACRO_AREA_RATIO_CAP", "kind": "macro_area_ratio_cap", "params": {"max_ratio": 0.45}, "unit": "ratio"},
                {"rule_id": "MS-CORE_UTILIZATION_RANGE", "kind": "core_utilization_range", "params": {"min_util": 0.05, "max_util": 0.70, "stdcell_excl_max": 0.60}, "unit": "ratio"},
                {"rule_id": "MS-ASPECT_RATIO_TARGET", "kind": "aspect_ratio_target", "params": {"min_aspect_ratio": 0.8, "max_aspect_ratio": 1.25}, "unit": "ratio"},
            ],
            "soft_preferences": [],
            "conflict_policy": "report_and_abort_never_relax_hard_constraints",
            "assumptions": ["PD-01 static profile verification"],
            "limitations": ["Pre-placement area & aspect checks only"],
            "host_status": "accepted_template",
        }
        r = check_model_spec(spec, lstate)
        ok = r["passed_hard_constraints"] is exp_pass
        c_all_ok = c_all_ok and ok
        cap_m = next((rr["metrics"] for rr in r["rule_results"] if rr["rule_id"] == "MS-MACRO_AREA_RATIO_CAP"), {})
        c_results.append({
            "case": lstate["case_id"],
            "expected_pass": exp_pass,
            "actual_pass": r["passed_hard_constraints"],
            "status": r["status"],
            "macro_area_ratio": cap_m.get("macro_area_ratio"),
            "violated_rule_ids": r["violated_rule_ids"],
            "passed": ok,
        })
    report["tracks"]["track_c_pd01_benchmarks"] = {"passed": c_all_ok, "cases": c_results}

    # Track D: L0 Toy Geometry 1:1 Parity vs EDAgent/macro_agent/geometry.py
    if (EDAGENT_ROOT / "macro_agent/geometry.py").is_file():
        if str(EDAGENT_ROOT) not in sys.path:
            sys.path.insert(0, str(EDAGENT_ROOT))
        from macro_agent.geometry import hpwl as legacy_hpwl, legality as legacy_legality  # noqa: E402

        d_cases = []
        d_all_ok = True
        for name in ("connected_groups", "blocked_channel"):
            raw = json.loads((EDAGENT_ROOT / f"cases/toy/{name}.json").read_text(encoding="utf-8"))
            for m in raw["macros"]:
                m.setdefault("fixed", False)
                m.setdefault("allowed_orientations", ["R0"])
                m.setdefault("orientation", "R0")
            variants = [("baseline", raw)]
            # Illegal out-of-core
            v_core = copy.deepcopy(raw)
            v_core["macros"][1]["x"] = -1
            variants.append(("outside_core", v_core))
            # Illegal overlap/spacing
            v_ov = copy.deepcopy(raw)
            v_ov["macros"][1]["x"] = v_ov["macros"][0]["x"] + 1
            v_ov["macros"][1]["y"] = v_ov["macros"][0]["y"] + 1
            variants.append(("overlap_spacing", v_ov))
            # Illegal off-grid
            v_grid = copy.deepcopy(raw)
            v_grid["macros"][1]["x"] = v_grid["macros"][1]["x"] + 0.5
            variants.append(("off_grid", v_grid))

            for vname, case_obj in variants:
                leg_errs = legacy_legality(case_obj)
                leg_ok = len(leg_errs) == 0
                lstate = toy_case_to_layout_state(case_obj)
                res = check_model_spec(_toy_spec(case_obj), lstate)
                hpwl_match = True
                if leg_ok and res["objectives"]:
                    hpwl_match = abs(res["objectives"]["primary"]["value"] - legacy_hpwl(case_obj)) < 1e-9
                ok = (res["passed_hard_constraints"] == leg_ok) and hpwl_match
                d_all_ok = d_all_ok and ok
                d_cases.append({
                    "case": f"{name}:{vname}",
                    "legacy_passed": leg_ok,
                    "pd04_passed": res["passed_hard_constraints"],
                    "hpwl_match": hpwl_match,
                    "passed": ok,
                })
        report["tracks"]["track_d_l0_toy_geometry_parity"] = {"passed": d_all_ok, "cases": d_cases}
    else:
        report["tracks"]["track_d_l0_toy_geometry_parity"] = {"passed": False, "reason": "EDAgent geometry.py missing"}

    report["all_passed"] = all(t["passed"] for t in report["tracks"].values())
    return report


def main() -> None:
    rep = run_consistency_suite()
    out = ROOT / "reports/ieda_consistency_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"iEDA Consistency Suite: all_passed={rep['all_passed']}")
    for k, v in rep["tracks"].items():
        print(f"  {k}: passed={v['passed']}")
    if not rep["all_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
