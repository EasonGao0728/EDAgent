"""Comprehensive unit tests for EDA-PD-04 ModelSpec Rule Library v1 & Geometry Checker."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PD02_SRC = ROOT.parent / "EDA-PD-02/src"
PD03_KB = ROOT.parent / "EDA-PD-03/data/knowledge_base_v1.json"
def _resolve_edagent_root() -> Path:
    import os
    if os.environ.get("EDAGENT_ROOT"):
        return Path(os.environ["EDAGENT_ROOT"]).resolve()
    for p in Path(__file__).resolve().parents:
        if (p / "macro_agent/algorithm_agent.py").is_file():
            return p
    return Path("EDAgent")

EDAGENT_ROOT = _resolve_edagent_root()

sys.path.insert(0, str(ROOT / "src"))

from def_adapter import parse_ieda_ipl_summary, toy_case_to_layout_state  # noqa: E402
from geometry_checker import check_model_spec, evaluate_metric, _canonicalize_layout  # noqa: E402
from ieda_consistency import run_consistency_suite  # noqa: E402
from rule_registry import ModelSpecValidationError, load_rules_catalog, validate_spec_fail_closed  # noqa: E402
from schema_validator import load_schema, validate_against_schema  # noqa: E402


def _update_rule_params(spec: dict, rule_id: str, params: dict) -> None:
    for item in spec["hard_constraints"] + spec.get("soft_preferences", []):
        if item["rule_id"] == rule_id:
            item["params"] = params
            return
    raise KeyError(rule_id)


def _apply_patch(base_spec: dict, base_state: dict, patch: dict) -> tuple[dict, dict]:
    spec = copy.deepcopy(base_spec)
    state = copy.deepcopy(base_state)
    sp = patch.get("spec_patch", {})
    if "variables" in sp:
        spec["variables"] = copy.deepcopy(sp["variables"])
    for rid, params in sp.get("hard_constraint_updates", {}).items():
        _update_rule_params(spec, rid, copy.deepcopy(params))
    lp = patch.get("layout_patch", {})
    if "core_rect" in lp:
        state["core_rect"] = list(lp["core_rect"])
    if "blockages" in lp:
        state["blockages"] = copy.deepcopy(lp["blockages"])
    for mid, mupd in lp.get("macro_updates", {}).items():
        for m in state["macros"]:
            if m["id"] == mid:
                m.update(copy.deepcopy(mupd))
    return spec, state


class TestPD04ModelSpecAndChecker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_rules_catalog()
        cls.tiny_spec = json.loads((ROOT / "examples/tinyram_modelspec_valid.json").read_text(encoding="utf-8"))
        cls.tiny_state = json.loads((ROOT / "examples/tinyram_layout_state.json").read_text(encoding="utf-8"))
        cls.l0_spec = json.loads((ROOT / "examples/l0_toy_modelspec_valid.json").read_text(encoding="utf-8"))
        cls.conflict_cases = json.loads((ROOT / "examples/conflict_cases.json").read_text(encoding="utf-8"))

    def test_01_catalog_schemas_and_kb_links(self):
        self.assertGreaterEqual(self.catalog["rule_count"], 12)
        self.assertEqual(self.catalog["rule_count"], 19)
        cats = {}
        for r in self.catalog["rules"]:
            cats[r["category"]] = cats.get(r["category"], 0) + 1
            self.assertTrue(r["math_definition"])
            self.assertTrue(r["limitations"])
        self.assertEqual(cats, {"hard_constraint": 14, "soft_preference": 1, "objective": 4})

        for schema_name in (
            "modelspec_rules_catalog.schema.json",
            "modelspec_instance_v1.schema.json",
            "layout_state_v1.schema.json",
            "modelspec_check_result.schema.json",
        ):
            sc = load_schema(ROOT / "schemas" / schema_name)
            self.assertEqual(sc["$schema"], "https://json-schema.org/draft/2020-12/schema")

        if PD03_KB.is_file():
            kb = json.loads(PD03_KB.read_text(encoding="utf-8"))
            entries = kb if isinstance(kb, list) else kb.get("entries", kb.get("items", []))
            valid_kb = {e["entry_id"] for e in entries}
            for r in self.catalog["rules"]:
                for kb_id in r["kb_refs"]:
                    self.assertIn(kb_id, valid_kb)

    def test_02_pd02_contract_backward_compatibility(self):
        if not PD02_SRC.is_dir():
            self.skipTest("EDA-PD-02 src not present")
        sys.path.insert(0, str(PD02_SRC))
        from pd02_contracts import to_legacy_algorithm_agent_spec, validate_model_spec  # noqa: E402

        validate_model_spec(self.tiny_spec)
        validate_model_spec(self.l0_spec)
        legacy = to_legacy_algorithm_agent_spec(self.l0_spec, method="simulated annealing")
        self.assertEqual(legacy["metric"], "weighted_macro_center_hpwl")
        self.assertEqual(len(legacy["hard_constraints"]), 7)

    def test_03_all_15_constraint_rules_positive_and_negative(self):
        # Baseline clean check verifies all 14 hard constraints + 1 soft constraint pass together
        base_res = check_model_spec(self.tiny_spec, self.tiny_state)
        self.assertEqual(base_res["status"], "PASS")
        self.assertTrue(base_res["passed_hard_constraints"])
        self.assertTrue(base_res["passed_soft_preferences"])
        self.assertEqual(len(base_res["rule_results"]), 15)

        def _mut_spec_state():
            return copy.deepcopy(self.tiny_spec), copy.deepcopy(self.tiny_state)

        # 1. MS-CORE_BOUNDARY (positive via base_res, negative via rotated/shifted macro exiting core)
        sp, st = _mut_spec_state()
        st["macros"][0]["x"] = 1.0
        st["baseline_snapshot"]["macro_positions"]["gen_2946_"]["x"] = 1.0
        r = check_model_spec(sp, st)
        self.assertEqual(r["status"], "FAIL_HARD_CONSTRAINT")
        self.assertIn("MS-CORE_BOUNDARY", r["violated_rule_ids"])

        # 2. MS-GRID (stdcell off-site + power orientation mismatch)
        sp, st = _mut_spec_state()
        st["stdcells"][0]["x"] = 40.10  # not aligned to 0.19 um site
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-GRID"])
        self.assertFalse(r["ieda_equivalent_flags"]["row_site_alignment_ok"])

        sp, st = _mut_spec_state()
        st["stdcells"][0]["orientation"] = "N"  # ROW_10 is FS
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-GRID"])
        self.assertFalse(r["ieda_equivalent_flags"]["power_alignment_ok"])

        # 3. MS-FIXED_MACROS (positive with fixed macro untouched, negative when fixed macro moved)
        sp, st = _mut_spec_state()
        sp["variables"]["movable_macro_ids"] = ["gen_2946_"]
        sp["variables"]["fixed_macro_ids"] = ["gen_5929_"]
        _update_rule_params(sp, "MS-FIXED_MACROS", {"ids": ["gen_5929_"], "require_fixed_status": True})
        _update_rule_params(sp, "MS-TARGET_SCOPE", {"allowed_ids": ["gen_2946_"], "forbid_out_of_scope_moves": True, "require_all_targets_placed": True, "require_netlist_conservation": False})
        st["macros"][1]["status"] = "FIXED"
        st["macros"][1]["fixed"] = True
        st["baseline_snapshot"]["fixed_positions"]["gen_5929_"] = {"x": 76.57, "y": 10.0, "orientation": "FN"}
        self.assertEqual(check_model_spec(sp, st)["status"], "PASS")
        st["macros"][1]["status"] = "PLACED"
        st["macros"][1]["fixed"] = False
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-FIXED_MACROS"])

        # 4. MS-NON_OVERLAP (macros overlap + stdcell inside macro)
        sp, st = _mut_spec_state()
        st["macros"][1]["x"] = 10.0  # overlaps gen_2946_ [2.09..21.66]
        r = check_model_spec(sp, st)
        self.assertIn("MS-NON_OVERLAP", r["violated_rule_ids"])
        self.assertFalse(r["ieda_equivalent_flags"]["overlap_ok"])

        # 5. MS-MIN_SPACING (positive at 4.0 um; negative when gap=2.0 < 4.0)
        sp, st = _mut_spec_state()
        st["macros"][1]["x"] = 23.66  # gap = 2.0 um < 4.0 um
        st["macros"][1]["orientation"] = "N"
        st["stdcells"] = []  # isolate spacing/channel/halo from stdcell
        st["baseline_snapshot"] = None
        _update_rule_params(sp, "MS-MACRO_HALO", {"halo_x": 0.5, "halo_y": 0.5, "check_stdcells": False, "enforce_core_edge": False})
        _update_rule_params(sp, "MS-CHANNEL_WIDTH", {"min_channel": 1.0, "allow_abutment": False})
        _update_rule_params(sp, "MS-PIN_ACCESS_KEEPOUT", {"keepout_depth": 0.5, "check_stdcells": False, "prefer_pins_facing_core_center": False})
        _update_rule_params(sp, "MS-BOUNDARY_AFFINITY_RATIO", {"min_ratio_p": 0.5, "max_dist_delta": 10.0})
        _update_rule_params(sp, "MS-CORE_UTILIZATION_RANGE", {"min_util": 0.05, "max_util": 0.75, "require_positive_stdcell_area": False})
        st["stdcell_total_area"] = 3742.62
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-MIN_SPACING"])

        # 6. MS-BLOCKAGES (negative when blockage overlaps macro)
        sp, st = _mut_spec_state()
        st["blockages"] = [{"id": "blk_center", "type": "placement", "rect": [10.0, 20.0, 15.0, 25.0]}]
        r = check_model_spec(sp, st)
        self.assertIn("MS-BLOCKAGES", r["violated_rule_ids"])

        # 7. MS-TARGET_SCOPE (negative when out-of-scope macro moved OR netlist instance master tampered)
        sp, st = _mut_spec_state()
        _update_rule_params(sp, "MS-TARGET_SCOPE", {"allowed_ids": ["gen_2946_"], "forbid_out_of_scope_moves": True, "require_all_targets_placed": True, "require_netlist_conservation": True})
        st["macros"][1]["y"] = 11.4
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-TARGET_SCOPE"])

        sp, st = _mut_spec_state()
        st["stdcells"][0]["master"] = "BUF_X4"  # netlist instance master tampered
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-TARGET_SCOPE"])

        # 8. MS-MACRO_HALO (negative when stdcell intrudes into 4.0 um halo)
        sp, st = _mut_spec_state()
        st["stdcells"][0]["x"] = 23.75  # 23.75 - 21.66 = 2.09 um < 4.0 um halo
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-MACRO_HALO"])

        # 9. MS-CHANNEL_WIDTH (negative when gap=5.0 < 8.0 um; positive when gap=0 and allow_abutment=true without facing pins)
        sp, st = _mut_spec_state()
        st["macros"][1]["x"] = 26.66  # gap = 5.0 um < 8.0 um
        st["stdcells"] = []
        st["baseline_snapshot"] = None
        st["stdcell_total_area"] = 3742.62
        _update_rule_params(sp, "MS-BOUNDARY_AFFINITY_RATIO", {"min_ratio_p": 0.5, "max_dist_delta": 10.0})
        _update_rule_params(sp, "MS-MACRO_HALO", {"halo_x": 1.0, "halo_y": 1.0, "check_stdcells": False})
        _update_rule_params(sp, "MS-PIN_ACCESS_KEEPOUT", {"keepout_depth": 1.0, "check_stdcells": False, "prefer_pins_facing_core_center": False})
        _update_rule_params(sp, "MS-CORE_UTILIZATION_RANGE", {"min_util": 0.05, "max_util": 0.75, "require_positive_stdcell_area": False})
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-CHANNEL_WIDTH"])

        sp_ab, st_ab = _mut_spec_state()
        st_ab["stdcells"] = []
        st_ab["baseline_snapshot"] = None
        st_ab["stdcell_total_area"] = 3742.62
        st_ab["macros"][0]["x"] = 20.0
        st_ab["macros"][0]["pin_sides"] = ["W"]
        st_ab["macros"][1]["pin_sides"] = ["E"]
        st_ab["macros"][1]["orientation"] = "N"
        st_ab["macros"][1]["x"] = 39.57  # back-to-back abutment gap=0, pins on outer W/E sides only
        _update_rule_params(sp_ab, "MS-CHANNEL_WIDTH", {"min_channel": 8.0, "allow_abutment": True})
        _update_rule_params(sp_ab, "MS-MIN_SPACING", {"min_gap": 0.0})
        _update_rule_params(sp_ab, "MS-MACRO_HALO", {"halo_x": 0.0, "halo_y": 0.0, "check_stdcells": False})
        _update_rule_params(sp_ab, "MS-BOUNDARY_AFFINITY_RATIO", {"min_ratio_p": 1.0, "max_dist_delta": 40.0})
        _update_rule_params(sp_ab, "MS-PIN_ACCESS_KEEPOUT", {"keepout_depth": 1.0, "check_stdcells": False, "prefer_pins_facing_core_center": False})
        _update_rule_params(sp_ab, "MS-CORE_UTILIZATION_RANGE", {"min_util": 0.05, "max_util": 0.75, "require_positive_stdcell_area": False})
        self.assertEqual(check_model_spec(sp_ab, st_ab)["status"], "PASS")

        # 10. MS-BOUNDARY_AFFINITY_RATIO (negative when macro moved to interior > delta on all 4 edges)
        sp, st = _mut_spec_state()
        st["macros"][1]["x"] = 55.0
        st["macros"][1]["y"] = 25.0  # d_i = min(52.91, 19.4, 21.57, 35.2) = 19.4 > 10.0 um
        _update_rule_params(sp, "MS-PIN_ACCESS_KEEPOUT", {"keepout_depth": 2.0, "prefer_pins_facing_core_center": False})
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-BOUNDARY_AFFINITY_RATIO"])

        # 11. MS-MACRO_AREA_RATIO_CAP (positive at 0.40, negative when allow_core_resize=true & ratio > 0.10)
        sp, st = _mut_spec_state()
        sp["variables"]["allow_core_resize"] = True
        _update_rule_params(sp, "MS-MACRO_AREA_RATIO_CAP", {"max_ratio": 0.15})
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-MACRO_AREA_RATIO_CAP"])

        # 12. MS-CORE_UTILIZATION_RANGE (negative on stdcell_excl_max breach)
        sp, st = _mut_spec_state()
        sp["variables"]["allow_core_resize"] = True
        _update_rule_params(sp, "MS-CORE_UTILIZATION_RANGE", {"min_util": 0.05, "max_util": 0.75, "stdcell_excl_max": 0.40})
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-CORE_UTILIZATION_RANGE"])

        # 13. MS-ASPECT_RATIO_TARGET (negative when allow_core_resize=true & tolerance missed)
        sp, st = _mut_spec_state()
        sp["variables"]["allow_core_resize"] = True
        _update_rule_params(sp, "MS-ASPECT_RATIO_TARGET", {"min_aspect_ratio": 0.8, "max_aspect_ratio": 1.25, "target_ratio": 1.20, "tolerance": 0.05})
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-ASPECT_RATIO_TARGET"])

        # 14. MS-PIN_ACCESS_KEEPOUT (negative when macro pins face wall with zero clearance)
        sp, st = _mut_spec_state()
        st["macros"][0]["orientation"] = "FN"  # local E pin flips to W, facing core wall at x=2.09!
        r = check_model_spec(sp, st)
        self.assertEqual(r["violated_rule_ids"], ["MS-PIN_ACCESS_KEEPOUT"])

        # 15. MS-HIGH_INTERCONNECT_MACRO_CLUSTER (soft preference positive + negative warning without failing hard constraints)
        sp, st = _mut_spec_state()
        _update_rule_params(sp, "MS-HIGH_INTERCONNECT_MACRO_CLUSTER", {"min_shared_nets": 4, "max_manhattan_dist": 50.0, "distance_mode": "center_manhattan"})
        r = check_model_spec(sp, st)
        self.assertEqual(r["status"], "PASS_WITH_SOFT_WARNINGS")
        self.assertTrue(r["passed_hard_constraints"])
        self.assertFalse(r["passed_soft_preferences"])
        self.assertEqual(r["soft_violations"][0]["rule_id"], "MS-HIGH_INTERCONNECT_MACRO_CLUSTER")

    def test_04_objectives_8_orientations_and_unsupported_metric_fail_closed(self):
        # 1. Exact 8-orientation pin_based_hpwl_um parity against EDAgent pin_metrics.measure()
        if not (EDAGENT_ROOT / "macro_agent/pin_metrics.py").is_file():
            self.skipTest("EDAgent pin_metrics.py not present")
        if str(EDAGENT_ROOT) not in sys.path:
            sys.path.insert(0, str(EDAGENT_ROOT))
        from macro_agent.def_validation import read_def, validate_placement  # noqa: E402
        from macro_agent.pin_metrics import measure as legacy_pin_measure  # noqa: E402

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            lef_p = tmp / "test.lef"
            def_p = tmp / "test.def"
            lef_p.write_text(
                "VERSION 5.8 ;\nUNITS\n  DATABASE MICRONS 2000 ;\nEND UNITS\n"
                "MACRO MCELL\n  CLASS BLOCK ;\n  ORIGIN 0 0 ;\n  SIZE 10 BY 20 ;\n"
                "  PIN P0\n    DIRECTION INOUT ;\n    PORT\n      LAYER metal3 ;\n        RECT 8.0 4.0 10.0 6.0 ;\n    END\n  END P0\n"
                "END MCELL\n",
                encoding="utf-8",
            )
            # 8 macros covering all 8 orientations N, S, E, W, FN, FS, FE, FW
            orients = ["N", "S", "E", "W", "FN", "FS", "FE", "FW"]
            comps = []
            net_eps = []
            for idx, ori in enumerate(orients):
                x = 10000 + idx * 60000
                y = 20000
                comps.append(f"  - m_{ori} MCELL + FIXED ( {x} {y} ) {ori} ;")
                net_eps.append(f"( m_{ori} P0 )")
            def_p.write_text(
                "VERSION 5.8 ;\nDESIGN ori8 ;\nUNITS DISTANCE MICRONS 2000 ;\n"
                "DIEAREA ( 0 0 ) ( 600000 100000 ) ;\n"
                f"COMPONENTS {len(comps)} ;\n" + "\n".join(comps) + "\nEND COMPONENTS\n"
                "PINS 1 ;\n"
                "  - io0 + NET n0 + DIRECTION INPUT + USE SIGNAL + PORT + LAYER metal5 ( -100 -100 ) ( 100 100 ) + FIXED ( 5000 5000 ) N ;\n"
                "END PINS\n"
                f"NETS 1 ;\n  - n0 ( PIN io0 ) {' '.join(net_eps)} ;\nEND NETS\n"
                "END DESIGN\n",
                encoding="utf-8",
            )
            native_m = legacy_pin_measure(def_p, [lef_p])
            d_parsed = read_def(def_p)
            val_res = validate_placement(d_parsed, d_parsed, d_parsed, [lef_p])
            self.assertTrue(val_res["passed"])

            # Build matching pd04 layout state
            macros_pd04 = []
            for idx, ori in enumerate(orients):
                macros_pd04.append({
                    "id": f"m_{ori}", "master": "MCELL",
                    "x": 10000 + idx * 60000, "y": 20000,
                    "width": 20000, "height": 40000, "orientation": ori,
                    "status": "FIXED", "fixed": True,
                    "pins": {"P0": [18000, 10000]},  # mean of RECT (8..10, 4..6) um * 2000
                })
            lstate = {
                "schema_version": "pd04-layout-state-v1", "case_id": "ori8",
                "evaluation_stage": "L1_real_macro_legal",
                "units": {"distance_unit": "dbu", "dbu_per_micron": 2000},
                "core_rect": [0, 0, 600000, 100000], "die_rect": [0, 0, 600000, 100000],
                "macros": macros_pd04, "stdcells": [], "blockages": [],
                "ports": [{"id": "io0", "x": 5000, "y": 5000}],
                "nets": [{"id": "n0", "weight": 1.0, "endpoints": [{"inst": "PIN", "pin": "io0"}, *[{"inst": f"m_{o}", "pin": "P0"} for o in orients]]}],
            }
            canon = _canonicalize_layout(lstate, {"distance_unit": "dbu", "dbu_per_micron": 2000}, "L1_real_macro_legal")
            hpwl_um, unit = evaluate_metric("pin_based_hpwl_um", canon)
            self.assertEqual(unit, "um")
            self.assertAlmostEqual(hpwl_um, native_m["hpwl_um"], places=9)

        # 1b. Exact evaluations for all 4 objective rules (weighted_macro_center_hpwl, pin_based_hpwl_um, mean_boundary_distance_um, boundary_coverage_ratio)
        l0_toy = json.loads((EDAGENT_ROOT / "cases/toy/connected_groups.json").read_text(encoding="utf-8"))
        l0_res = check_model_spec(self.l0_spec, toy_case_to_layout_state(l0_toy))
        self.assertEqual(l0_res["status"], "PASS")
        self.assertAlmostEqual(l0_res["objectives"]["primary"]["value"], 2145.0, places=9)

        tiny_res = check_model_spec(self.tiny_spec, self.tiny_state)
        self.assertEqual(tiny_res["objectives"]["primary"]["metric"], "pin_based_hpwl_um")
        self.assertGreater(tiny_res["objectives"]["primary"]["value"], 0.0)
        self.assertEqual(tiny_res["objectives"]["secondary_terms"][0]["value"], 0.0)
        self.assertEqual(tiny_res["objectives"]["secondary_terms"][1]["value"], 1.0)

        # 2. Unsupported metrics & mixed-unit rejections fail closed
        bad_l0 = copy.deepcopy(self.l0_spec)
        bad_l0["objective"]["primary_metric"] = "pin_based_hpwl_um"
        r = check_model_spec(bad_l0)
        self.assertEqual(r["status"], "REJECTED_UNSUPPORTED_METRIC")
        self.assertIn("unsupported_metric", r["summary"])

        bad_l2 = copy.deepcopy(self.tiny_spec)
        bad_l2["evaluation_stage"] = "L2_std_placement_proxy"
        bad_l2["objective"]["primary_metric"] = "weighted_macro_center_hpwl"
        self.assertEqual(check_model_spec(bad_l2)["status"], "REJECTED_UNSUPPORTED_METRIC")

        bad_unknown = copy.deepcopy(self.tiny_spec)
        bad_unknown["objective"]["secondary_terms"].append({"metric": "routed_tns_ps", "direction": "maximize", "unit": "ps", "weight": 0.1, "normalization_ref": "clock"})
        self.assertEqual(check_model_spec(bad_unknown)["status"], "REJECTED_UNSUPPORTED_METRIC")

        bad_mix = copy.deepcopy(self.tiny_spec)
        bad_mix["objective"]["secondary_terms"][0]["normalization_ref"] = None
        r_mix = check_model_spec(bad_mix)
        self.assertEqual(r_mix["status"], "REJECTED_INVALID_SPEC")
        self.assertIn("invalid_mixed_unit_objective", r_mix["summary"])

        bad_unit = copy.deepcopy(self.tiny_spec)
        bad_unit["hard_constraints"][0]["unit"] = "grid_unit"
        r_unit = check_model_spec(bad_unit)
        self.assertEqual(r_unit["status"], "REJECTED_INVALID_SPEC")
        self.assertIn("unit_mismatch", r_unit["summary"])

        # Negative cases for mean_boundary_distance_um & boundary_coverage_ratio (unplaced macro & missing epsilon_bound)
        unplaced_state = copy.deepcopy(self.tiny_state)
        unplaced_state["macros"][0]["status"] = "UNPLACED"
        unplaced_state["macros"][0]["x"] = None
        canon_unplaced = _canonicalize_layout(unplaced_state, self.tiny_spec["units"], "L1_real_macro_legal")
        for mname in ("mean_boundary_distance_um", "boundary_coverage_ratio"):
            with self.assertRaises(ModelSpecValidationError):
                evaluate_metric(mname, canon_unplaced)
        bad_eps = copy.deepcopy(self.tiny_spec)
        bad_eps["objective"]["combination_mode"] = "epsilon_constraint"
        bad_eps["objective"]["secondary_terms"][0]["epsilon_bound"] = None
        self.assertEqual(check_model_spec(bad_eps)["status"], "REJECTED_INVALID_SPEC")

    def test_05_conflict_pinpointing_and_never_relax_policy(self):
        self.assertGreaterEqual(len(self.conflict_cases), 10)
        for case in self.conflict_cases:
            with self.subTest(conflict=case["conflict_case_id"]):
                spec, state = _apply_patch(self.tiny_spec, self.tiny_state, case)
                res = check_model_spec(spec, state)
                self.assertEqual(res["status"], case["expected_status"])
                self.assertTrue(res["conflict_detected"])
                self.assertFalse(res["passed_hard_constraints"])
                self.assertTrue(res["conflict_policy_enforced"])
                self.assertTrue(all(c["relaxed"] is False for c in res["spec_conflicts"]))
                for exp_rid in case["expected_conflicting_rules"]:
                    self.assertIn(exp_rid, res["violated_rule_ids"])

        # Attempting to relax conflict_policy fails closed immediately
        relaxed_spec = copy.deepcopy(self.tiny_spec)
        relaxed_spec["conflict_policy"] = "relax_on_conflict"
        r = check_model_spec(relaxed_spec, self.tiny_state)
        self.assertEqual(r["status"], "REJECTED_INVALID_SPEC")
        self.assertIn("invalid_conflict_policy", r["summary"])

    def test_06_ieda_consistency_and_ipl_summary_parser(self):
        sample_report = (
            "| Instances Count | 3067 |\n"
            "| Nets Count | 3221 |\n"
            "| - Macro Count | 2 |\n"
            "| Total HPWL | 56399653 |\n"
            "| Core Range Violated Count | 0 |\n"
            "| Row/Site Alignment Violated Count | 0 |\n"
            "| Power Alignment Violated Count | 0 |\n"
            "| Overlap Violated Count | 0 |\n"
        )
        parsed = parse_ieda_ipl_summary(sample_report)
        self.assertTrue(parsed["placement_checks_passed"])
        self.assertEqual(parsed["hpwl_dbu"], 56399653)

        rep = run_consistency_suite()
        self.assertTrue(rep["all_passed"], msg=json.dumps(rep, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    unittest.main()
