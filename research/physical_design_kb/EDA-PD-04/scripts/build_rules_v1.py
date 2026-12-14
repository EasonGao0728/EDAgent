"""Build and validate data/modelspec_rules_v1.json (ModelSpec Rule Library v1, 19 formal rules)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from schema_validator import assert_valid_schema, load_schema  # noqa: E402

SUPPORTED_METRICS_BY_STAGE = {
    "L0_toy_geometry": [
        "weighted_macro_center_hpwl",
        "mean_boundary_distance_um",
        "boundary_coverage_ratio",
    ],
    "L1_real_macro_legal": [
        "weighted_macro_center_hpwl",
        "pin_based_hpwl_um",
        "mean_boundary_distance_um",
        "boundary_coverage_ratio",
    ],
    "L2_std_placement_proxy": [
        "pin_based_hpwl_um",
        "mean_boundary_distance_um",
        "boundary_coverage_ratio",
    ],
    "L3_full_backend": [
        "pin_based_hpwl_um",
        "mean_boundary_distance_um",
        "boundary_coverage_ratio",
    ],
}

ALL_STAGES = [
    "L0_toy_geometry",
    "L1_real_macro_legal",
    "L2_std_placement_proxy",
    "L3_full_backend",
]

REAL_STAGES = [
    "L1_real_macro_legal",
    "L2_std_placement_proxy",
    "L3_full_backend",
]


def _extract_params_schemas(instance_schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Extract per-kind params schemas directly from modelspec_instance_v1.schema.json to avoid drift."""
    out: dict[str, dict[str, Any]] = {}
    defs = instance_schema.get("$defs", {})
    for group_name in ("hard_constraint_item", "soft_preference_item"):
        for branch in defs.get(group_name, {}).get("allOf", []):
            kind = branch.get("if", {}).get("properties", {}).get("kind", {}).get("const")
            ps = branch.get("then", {}).get("properties", {}).get("params")
            if kind and isinstance(ps, dict):
                resolved = dict(ps)
                if "$defs" in defs or defs:
                    resolved = json.loads(json.dumps(ps).replace('"#/$defs/rect4"', json.dumps(defs["rect4"])))
                out[kind] = resolved
    return out


def build_rules_catalog() -> dict[str, Any]:
    inst_schema = load_schema(ROOT / "schemas/modelspec_instance_v1.schema.json")
    params_map = _extract_params_schemas(inst_schema)

    rules = [
        {
            "rule_id": "MS-CORE_BOUNDARY",
            "category": "hard_constraint",
            "kind": "core_boundary",
            "origin": "legacy_algorithm_agent_7",
            "title_zh": "核区与芯片边界包容约束",
            "title_en": "Core and Die Boundary Containment",
            "math_definition": "For every placed macro (and stdcell if include_stdcells=true) i with oriented box [x_i, y_i, x_i+w'_i, y_i+h'_i]: x_0 <= x_i, y_0 <= y_i, x_i+w'_i <= x_1, y_i+h'_i <= y_1; and if die_rect is checked, core_rect <= die_rect and all placed components stay within die_rect.",
            "formula_latex": r"\forall i \in \mathcal{I}_{\text{scope}}:\; x_0 \le x_i \land y_0 \le y_i \land x_i+w'_i \le x_1 \land y_i+h'_i \le y_1",
            "unit": "um",
            "allowed_units": ["um", "dbu", "grid_unit"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["core_boundary"],
            "default_params_example": {"core_rect": [2.09, 5.6, 96.14, 100.8], "include_stdcells": True},
            "ieda_native_equivalence": {
                "mode": "exact_1_to_1",
                "ieda_checks": ["iPL: Core Range Violated Count == 0", "def_validation: outside_die", "macro_stages: macro_outside_core", "geometry.py: outside core"],
                "notes": "Matches iEDA integer DBU core/die containment with 0 tolerance at L1-L3 and 1e-9 float tolerance at L0."
            },
            "conflict_pairs": ["MS-FIXED_MACROS", "MS-ASPECT_RATIO_TARGET", "MS-MACRO_AREA_RATIO_CAP", "MS-CORE_UTILIZATION_RANGE", "MS-MACRO_HALO", "MS-CHANNEL_WIDTH", "MS-GRID"],
            "kb_refs": ["KB-LIT-001", "KB-LIT-002", "KB-LIT-003", "KB-LIT-007", "KB-HEU-005", "KB-HEU-006", "KB-DOC-001", "KB-DOC-002", "KB-API-001", "KB-SUC-001", "KB-SUC-002", "KB-SUC-003", "KB-FP-001"],
            "limitations": ["Does not validate power ring width or IO pad ring clearance outside core_rect unless die_rect and blockages are specified."]
        },
        {
            "rule_id": "MS-GRID",
            "category": "hard_constraint",
            "kind": "grid",
            "origin": "legacy_algorithm_agent_7",
            "title_zh": "制造网格、标准单元行站点与朝向对齐约束",
            "title_en": "Placement Grid, Row Site and Orientation Alignment",
            "math_definition": "For macros (if apply_to_macros=true): (x_i - origin_x) mod step_x == 0 and (y_i - origin_y) mod step_y == 0, with orientation in allowed_orientations. For stdcells (if check_stdcell_rows=true): each stdcell aligns to a DEF ROW (y == row.y, (x - row.x) mod row.step == 0, x >= row.x, x+w' <= row.x+row.count*row.step, and power-rail compatible row orientation).",
            "formula_latex": r"(x_i - x_{\text{org}}) \equiv 0 \pmod{\Delta x},\quad (y_i - y_{\text{org}}) \equiv 0 \pmod{\Delta y},\quad o_i \in \mathcal{O}_{\text{allow}}",
            "unit": "um",
            "allowed_units": ["um", "dbu", "grid_unit"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["grid"],
            "default_params_example": {"step_x": 0.0005, "step_y": 0.0005, "allowed_orientations": ["N"], "apply_to_macros": True, "check_stdcell_rows": True},
            "ieda_native_equivalence": {
                "mode": "exact_1_to_1",
                "ieda_checks": ["iPL: Row/Site Alignment Violated Count == 0", "iPL: Power Alignment Violated Count == 0", "def_validation: row_site_violation / row_orientation_violation", "geometry.py: off grid"],
                "notes": "At L1-L3 with check_stdcell_rows=true, validates standard-cell site step and N/FS power-rail row orientation parity identically to iEDA iPL and def_validation.py."
            },
            "conflict_pairs": ["MS-CORE_BOUNDARY", "MS-FIXED_MACROS", "MS-ASPECT_RATIO_TARGET"],
            "kb_refs": ["KB-LIT-007", "KB-HEU-005", "KB-API-001", "KB-SUC-001", "KB-SUC-003"],
            "limitations": ["Hard macro manufacturing grid granularity (e.g. 1 DBU vs site_width) must match PDK tech LEF policy."]
        },
        {
            "rule_id": "MS-FIXED_MACROS",
            "category": "hard_constraint",
            "kind": "fixed_macros",
            "origin": "legacy_algorithm_agent_7",
            "title_zh": "固定宏与已锁定实例不可变约束",
            "title_en": "Fixed Macro Immutability and Disjointness",
            "math_definition": "Fixed macro IDs F must be disjoint from movable_macro_ids; each i in F must have status==FIXED (or fixed==true at L0) and match baseline reference (x, y, orientation) with zero drift.",
            "formula_latex": r"\mathcal{F} \cap \mathcal{V}_{\text{mov}} = \emptyset \;\land\; \forall i \in \mathcal{F}:\; (x_i, y_i, o_i) = (x_i^{\text{ref}}, y_i^{\text{ref}}, o_i^{\text{ref}})",
            "unit": None,
            "allowed_units": [None],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["fixed_macros"],
            "default_params_example": {"ids": [], "require_fixed_status": True},
            "ieda_native_equivalence": {
                "mode": "exact_1_to_1",
                "ieda_checks": ["def_validation: fixed_instance_changed", "macro_stages: FIXED status check", "geometry.py: fixed macro cannot be moved"],
                "notes": "Strictly enforces DEF FIXED lock and rejects any spec where a macro is simultaneously movable and fixed."
            },
            "conflict_pairs": ["MS-TARGET_SCOPE", "MS-CORE_BOUNDARY", "MS-NON_OVERLAP", "MS-MIN_SPACING", "MS-MACRO_HALO", "MS-CHANNEL_WIDTH", "MS-BLOCKAGES", "MS-BOUNDARY_AFFINITY_RATIO", "MS-GRID"],
            "kb_refs": ["KB-LIT-005", "KB-HEU-006", "KB-DOC-002", "KB-DOC-006", "KB-IEDA-001", "KB-API-001", "KB-SUC-002"],
            "limitations": ["Does not validate internal macro pin equivalence if LEF masters differ from baseline snapshot (handled by target_scope netlist conservation)."]
        },
        {
            "rule_id": "MS-NON_OVERLAP",
            "category": "hard_constraint",
            "kind": "non_overlap",
            "origin": "legacy_algorithm_agent_7",
            "title_zh": "器件与硬宏零重叠约束",
            "title_en": "Zero Rectangular Overlap Constraint",
            "math_definition": "For every distinct pair (i, j) in scope (macros-macros, macros-stdcells, stdcells-stdcells), open interiors do not intersect: max(x_i, x_j) >= min(x_i+w'_i, x_j+w'_j) or max(y_i, y_j) >= min(y_i+h'_i, y_j+h'_j).",
            "formula_latex": r"\forall i \neq j:\; \max(x_i, x_j) \ge \min(x_i+w'_i, x_j+w'_j) \;\lor\; \max(y_i, y_j) \ge \min(y_i+h'_i, y_j+h'_j)",
            "unit": "um",
            "allowed_units": ["um", "dbu", "grid_unit"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["non_overlap"],
            "default_params_example": {"scope": "all_placed"},
            "ieda_native_equivalence": {
                "mode": "exact_1_to_1",
                "ieda_checks": ["iPL: Overlap Violated Count == 0", "def_validation: overlap", "macro_stages: macro_overlap", "geometry.py: rect_overlap(gap=0)"],
                "notes": "Uses sweep-line exact DBU interval check matching def_validation.py and iPL Overlap Violated Count."
            },
            "conflict_pairs": ["MS-FIXED_MACROS", "MS-CORE_BOUNDARY"],
            "kb_refs": ["KB-LIT-003", "KB-LIT-005", "KB-HEU-001", "KB-HEU-006", "KB-DOC-002", "KB-API-001", "KB-SUC-002", "KB-FP-001"],
            "limitations": ["Uses rectangular bounding boxes; non-rectilinear macro OBS polygons are out of scope in v1."]
        },
        {
            "rule_id": "MS-MIN_SPACING",
            "category": "hard_constraint",
            "kind": "min_spacing",
            "origin": "legacy_algorithm_agent_7",
            "title_zh": "硬宏最小间距约束",
            "title_en": "Minimum Macro-to-Macro and Macro-to-Blockage Spacing",
            "math_definition": "For any distinct pair of macros (i, j) (and macro-to-blockage if apply_to_blockages=true), Chebyshev axis gap satisfies max(dx(i,j), dy(i,j)) >= min_gap where dx = max(x_i,x_j) - min(x_i+w'_i, x_j+w'_j).",
            "formula_latex": r"\forall i \neq j \in \mathcal{M}:\; \max\big(dx(i,j),\; dy(i,j)\big) \ge s_{\min}",
            "unit": "um",
            "allowed_units": ["um", "dbu", "grid_unit"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["min_spacing"],
            "default_params_example": {"min_gap": 2.0, "apply_to_blockages": True},
            "ieda_native_equivalence": {
                "mode": "subset_plus_stricter_physical",
                "ieda_checks": ["geometry.py: rect_overlap(a, b, gap=min_spacing)", "iPL: Overlap Violated Count == 0 (when min_gap >= 0)"],
                "notes": "Generalizes L0 geometry.py min_spacing to DBU/um; stricter than iPL non-overlap whenever min_gap > 0."
            },
            "conflict_pairs": ["MS-CORE_BOUNDARY", "MS-FIXED_MACROS", "MS-CHANNEL_WIDTH"],
            "kb_refs": ["KB-HEU-002", "KB-HEU-006"],
            "limitations": ["Uniform Chebyshev gap; directional or pin-side specific clearance is modeled separately by MS-MACRO_HALO and MS-PIN_ACCESS_KEEPOUT."]
        },
        {
            "rule_id": "MS-BLOCKAGES",
            "category": "hard_constraint",
            "kind": "blockages",
            "origin": "legacy_algorithm_agent_7",
            "title_zh": "阻塞区与禁布区域避让约束",
            "title_en": "Placement and Macro Blockage Keepout",
            "math_definition": "For every blockage b matching blockage_types (default placement/macro) expanded by margin >= 0 and every scoped component i, open interiors are disjoint: B_i intersect B_b^{expanded} == empty.",
            "formula_latex": r"\forall i \in \mathcal{I}_{\text{scope}},\, \forall b \in \mathcal{B}:\; B_i \cap^{\circ} \text{Expand}(B_b, m) = \emptyset",
            "unit": "um",
            "allowed_units": ["um", "dbu", "grid_unit"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["blockages"],
            "default_params_example": {"respect_all_keepouts": True, "blockage_types": ["placement", "macro"], "margin": 0.0},
            "ieda_native_equivalence": {
                "mode": "exact_1_to_1",
                "ieda_checks": ["geometry.py: blocked area", "def_validation: BLOCKAGES", "KB-DOC-001 / KB-DOC-006"],
                "notes": "Checks explicit and DEF-imported blockages; when fail_on_unmodeled_def_blockages=true, mirrors def_validation.py fail-closed rejection on unsupported DEF BLOCKAGES/REGIONS/GROUPS."
            },
            "conflict_pairs": ["MS-FIXED_MACROS", "MS-BOUNDARY_AFFINITY_RATIO", "MS-CORE_BOUNDARY"],
            "kb_refs": ["KB-DOC-001", "KB-DOC-006"],
            "limitations": ["Partial-density soft placement blockages (PARTIAL density < 100%) are treated as hard keepouts unless explicitly excluded from blockage_types."]
        },
        {
            "rule_id": "MS-TARGET_SCOPE",
            "category": "hard_constraint",
            "kind": "target_scope",
            "origin": "legacy_algorithm_agent_7",
            "title_zh": "目标宏修改作用域与网表守恒约束",
            "title_en": "Target Modification Scope and Netlist Conservation",
            "math_definition": "Allowed target IDs T must be a non-empty subset of movable_macro_ids and disjoint from fixed_macro_ids. If baseline_snapshot is supplied and forbid_out_of_scope_moves=true, every macro m not in T must retain exact baseline (x, y, orientation); if require_netlist_conservation=true, instance masters, net signature, and top IO pin set must match baseline.",
            "formula_latex": r"\mathcal{T} \subseteq \mathcal{V}_{\text{mov}},\; \mathcal{T} \cap \mathcal{F} = \emptyset,\; \forall m \notin \mathcal{T}: \text{pos}(m) = \text{pos}_0(m)",
            "unit": None,
            "allowed_units": [None],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["target_scope"],
            "default_params_example": {"allowed_ids": ["gen_2946_", "gen_5929_"], "forbid_out_of_scope_moves": True, "require_all_targets_placed": True},
            "ieda_native_equivalence": {
                "mode": "exact_1_to_1",
                "ieda_checks": ["evaluator.py: target_ids scope", "def_validation: missing_or_changed_input_instance / net_connectivity_changed", "macro_stages: unexpected_non_macro_semantic_change"],
                "notes": "Prevents unauthorized edits to out-of-scope macros, stdcells, or netlist connectivity."
            },
            "conflict_pairs": ["MS-FIXED_MACROS", "MS-BOUNDARY_AFFINITY_RATIO"],
            "kb_refs": ["KB-HEU-003"],
            "limitations": ["Reviewed physical buffer/tie insertions during optimization stages require explicit allowlist outside pure floorplan target_scope."]
        },
        {
            "rule_id": "MS-MACRO_HALO",
            "category": "hard_constraint",
            "kind": "macro_halo",
            "origin": "pd02_physical_extension_7",
            "title_zh": "硬宏保护环（Halo）退避约束",
            "title_en": "Macro Halo Keepout Ring Constraint",
            "math_definition": "Each macro i defines an expanded halo box H_i = [x_i - hx, y_i - hy, x_i + w'_i + hx, y_i + h'_i + hy]. Placed stdcells (if check_stdcells=true) and blockages (if check_blockages=true) must have empty interior intersection with H_i. Pairwise macros satisfy either H_i intersect H_j == empty (expanded_non_overlap) or B_i intersect H_j == empty (body_outside_halo).",
            "formula_latex": r"H_i = [x_i-h_x,\; y_i-h_y,\; x_i+w'_i+h_x,\; y_i+h'_i+h_y];\quad \forall c \in \mathcal{C}_{\text{std}}:\; H_i \cap^{\circ} B_c = \emptyset",
            "unit": "um",
            "allowed_units": ["um", "dbu", "grid_unit"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["macro_halo"],
            "default_params_example": {"halo_x": 4.0, "halo_y": 4.0, "halo_pair_mode": "expanded_non_overlap", "check_stdcells": True, "enforce_core_edge": False},
            "ieda_native_equivalence": {
                "mode": "subset_plus_stricter_physical",
                "ieda_checks": ["iFP/iPL macro halo keepout", "KB-HEU-001 (Nangate45 4.0 um halo)", "KB-DRC-001 (tinyram zero-halo 1041 DRC postmortem)"],
                "notes": "Enforces physical halo buffer ring around macros; catches tinyram baseline stdcell crowding right against macro pins."
            },
            "conflict_pairs": ["MS-CORE_BOUNDARY", "MS-FIXED_MACROS", "MS-CHANNEL_WIDTH"],
            "kb_refs": ["KB-LIT-006", "KB-HEU-001", "KB-HEU-002", "KB-DOC-006", "KB-DRC-001", "KB-SUC-004", "KB-FAIL-002"],
            "limitations": ["Excessive halo reduces usable stdcell area; if enforce_core_edge=false, macros abutting core boundary remain legal."]
        },
        {
            "rule_id": "MS-CHANNEL_WIDTH",
            "category": "hard_constraint",
            "kind": "channel_width",
            "origin": "pd02_physical_extension_7",
            "title_zh": "宏间最小通道宽度约束（防窄缝死区）",
            "title_en": "Minimum Inter-Macro Channel Width",
            "math_definition": "For any two macros (i, j) whose orthogonal projections overlap strictly (creating a parallel facing corridor), the edge-to-edge gap g along the facing axis must satisfy g >= min_channel (or g == 0 only when allow_abutment=true and facing edges have no active pins). Optional check_core_channel enforces macro-to-core edge clearance.",
            "formula_latex": r"\text{overlap}_{\perp}(i,j) > 0 \implies \big(g_{\parallel}(i,j) \ge W_{\text{chan}}\big) \lor \big(\text{allow\_abutment} \land g_{\parallel}=0 \land \text{no\_facing\_pins}\big)",
            "unit": "um",
            "allowed_units": ["um", "dbu", "grid_unit"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["channel_width"],
            "default_params_example": {"min_channel": 8.0, "allow_abutment": False, "pin_facing_only": False},
            "ieda_native_equivalence": {
                "mode": "subset_plus_stricter_physical",
                "ieda_checks": ["KB-HEU-002 (tinyram min_channel=8.0 um)", "KB-DRC-001 (tinyram actual gap=3.9425 um -> 1041 DRC)"],
                "notes": "Stricter than iPL Overlap Violated Count == 0: flags sub-channel dead zones (0 < gap < min_channel) such as tinyram's 3.9425 um corridor."
            },
            "conflict_pairs": ["MS-CORE_BOUNDARY", "MS-FIXED_MACROS", "MS-MIN_SPACING", "MS-MACRO_HALO"],
            "kb_refs": ["KB-LIT-002", "KB-LIT-006", "KB-HEU-002", "KB-DRC-001", "KB-SUC-004", "KB-FAIL-002"],
            "limitations": ["Calibrated default 8.0 um comes from Nangate45 tinyram analysis; exact technology optimum requires EDA-PD-05 empirical sweep."]
        },
        {
            "rule_id": "MS-BOUNDARY_AFFINITY_RATIO",
            "category": "hard_constraint",
            "kind": "boundary_affinity_ratio",
            "origin": "pd02_physical_extension_7",
            "title_zh": "硬宏靠边比例与最大边距约束",
            "title_en": "Macro Boundary Affinity Coverage Ratio",
            "math_definition": "For target macros M_aff (or all macros if omitted), compute nearest core-edge distance d_i = min(x_i - x_0, y_i - y_0, x_1 - (x_i + w'_i), y_1 - (y_i + h'_i)). The fraction |{i in M_aff : d_i <= max_dist_delta}| / |M_aff| must be >= min_ratio_p.",
            "formula_latex": r"\frac{|\{i \in \mathcal{M}_{\text{aff}} : d_i \le \delta\}|}{|\mathcal{M}_{\text{aff}}|} \ge p_{\min},\quad d_i = \min(x_i-x_0, y_i-y_0, x_1-x_i-w'_i, y_1-y_i-h'_i)",
            "unit": "um",
            "allowed_units": ["um", "dbu", "grid_unit"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["boundary_affinity_ratio"],
            "default_params_example": {"min_ratio_p": 1.0, "max_dist_delta": 16.0},
            "ieda_native_equivalence": {
                "mode": "host_policy_extension",
                "ieda_checks": ["KB-LIT-001 (d_i formulation)", "KB-HEU-003 (netlist degree target subset gating)"],
                "notes": "Encodes peripheral macro placement heuristic without mixing units into HPWL; preserves central contiguous stdcell region."
            },
            "conflict_pairs": ["MS-FIXED_MACROS", "MS-BLOCKAGES", "MS-TARGET_SCOPE"],
            "kb_refs": ["KB-LIT-001", "KB-LIT-002", "KB-LIT-006", "KB-HEU-003"],
            "limitations": ["Should be scoped via target_macro_ids when small register-file macros have high interior stdcell connectivity (KB-HEU-003)."]
        },
        {
            "rule_id": "MS-MACRO_AREA_RATIO_CAP",
            "category": "hard_constraint",
            "kind": "macro_area_ratio_cap",
            "origin": "pd02_physical_extension_7",
            "title_zh": "硬宏总面积占比上限约束",
            "title_en": "Macro Area Ratio Upper Cap",
            "math_definition": "Sum of all hard macro areas divided by total core area must satisfy sum(w'_i * h'_i) / (W_core * H_core) <= max_ratio.",
            "formula_latex": r"R_{\text{macro}} = \frac{\sum_{i \in \mathcal{M}} w'_i h'_i}{W_{\text{core}} H_{\text{core}}} \le R_{\max}",
            "unit": "ratio",
            "allowed_units": ["ratio", "dimensionless"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["macro_area_ratio_cap"],
            "default_params_example": {"max_ratio": 0.40},
            "ieda_native_equivalence": {
                "mode": "host_policy_extension",
                "ieda_checks": ["KB-HEU-004 (warning cap 0.40, high-risk >=0.45)", "KB-FP-001 (bp_fe 0.4724 MP fail -> 1.6x 0.1843 pass)", "KB-FAIL-002 (swerv 0.4742 DRC 149846)"],
                "notes": "Directly reproduces EDA-PD-01 failure boundary across sky130_sram_pair (0.0965), tinyram (0.1775), swerv (0.4742), and bp_fe (0.4724 -> 0.1843)."
            },
            "conflict_pairs": ["MS-CORE_BOUNDARY"],
            "kb_refs": ["KB-HEU-004", "KB-SUC-003", "KB-SUC-004", "KB-FP-001", "KB-FAIL-002"],
            "limitations": ["Empirical 0.40-0.45 cap derived from Nangate45 & Sky130 benchmarks; extreme aspect-ratio macros may fail MP even below 0.40."]
        },
        {
            "rule_id": "MS-CORE_UTILIZATION_RANGE",
            "category": "hard_constraint",
            "kind": "core_utilization_range",
            "origin": "pd02_physical_extension_7",
            "title_zh": "核心区名义利用率与扣宏标准单元利用率约束",
            "title_en": "Core Nominal and Macro-Excluded Utilization Range",
            "math_definition": "Nominal utilization U_nom = (A_stdcell + A_macro) / A_core must satisfy min_util <= U_nom <= max_util. If stdcell_excl_max is specified, free-space stdcell utilization U_std = A_stdcell / (A_core - A_macro) must satisfy U_std <= stdcell_excl_max (failing closed if A_core <= A_macro).",
            "formula_latex": r"U_{\min} \le \frac{A_{\text{std}} + A_{\text{macro}}}{A_{\text{core}}} \le U_{\max},\quad \frac{A_{\text{std}}}{A_{\text{core}} - A_{\text{macro}}} \le U_{\text{std,max}}",
            "unit": "ratio",
            "allowed_units": ["ratio", "dimensionless"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["core_utilization_range"],
            "default_params_example": {"min_util": 0.05, "max_util": 0.75, "stdcell_excl_max": 0.70},
            "ieda_native_equivalence": {
                "mode": "host_policy_extension",
                "ieda_checks": ["KB-HEU-004 (report nominal + macro_ratio + stdcell_excl)", "KB-LIT-004 (density overflow prevention)"],
                "notes": "Separates nominal utilization from macro-excluded stdcell utilization so high macro ratio cannot hide stdcell congestion."
            },
            "conflict_pairs": ["MS-CORE_BOUNDARY"],
            "kb_refs": ["KB-LIT-004", "KB-HEU-004", "KB-HEU-007"],
            "limitations": ["Average core utilization cannot detect localized stdcell density hotspots inside narrow channels (handled by MS-CHANNEL_WIDTH & iPL density)."]
        },
        {
            "rule_id": "MS-ASPECT_RATIO_TARGET",
            "category": "hard_constraint",
            "kind": "aspect_ratio_target",
            "origin": "pd02_physical_extension_7",
            "title_zh": "核心区长宽比与站点取整目标约束",
            "title_en": "Core Aspect Ratio Target and Site Grid Alignment",
            "math_definition": "Core aspect ratio AR = H_core / W_core must satisfy min_aspect_ratio <= AR <= max_aspect_ratio (and |AR - target_ratio| <= tolerance if both given). If site_width / site_height are provided, W_core mod site_width == 0 and H_core mod site_height == 0.",
            "formula_latex": r"AR_{\min} \le \frac{H_{\text{core}}}{W_{\text{core}}} \le AR_{\max},\quad W_{\text{core}} \equiv 0 \pmod{w_{\text{site}}},\; H_{\text{core}} \equiv 0 \pmod{h_{\text{site}}}",
            "unit": "ratio",
            "allowed_units": ["ratio", "dimensionless"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["aspect_ratio_target"],
            "default_params_example": {"min_aspect_ratio": 0.5, "max_aspect_ratio": 2.0, "target_ratio": 1.0, "tolerance": 0.25},
            "ieda_native_equivalence": {
                "mode": "host_policy_extension",
                "ieda_checks": ["KB-HEU-005 (core_site integer grid during controlled floorplan adaptation)", "iFP: CORE_AREA site snapping"],
                "notes": "Prevents extreme elongated core boxes or non-site-aligned floorplan expansion."
            },
            "conflict_pairs": ["MS-CORE_BOUNDARY", "MS-GRID"],
            "kb_refs": ["KB-HEU-005"],
            "limitations": ["When allow_core_resize=false, an incompatible core_rect immediately aborts with [MS-CORE_BOUNDARY, MS-ASPECT_RATIO_TARGET] conflict."]
        },
        {
            "rule_id": "MS-PIN_ACCESS_KEEPOUT",
            "category": "hard_constraint",
            "kind": "pin_access_keepout",
            "origin": "pd02_physical_extension_7",
            "title_zh": "宏引脚出线走廊保护退避约束",
            "title_en": "Macro Pin-Access Corridor Keepout",
            "math_definition": "For each macro i and each oriented pin-bearing side s in {N,S,E,W} (transformed by macro orientation), construct outward corridor K_{i,s} of depth keepout_depth. K_{i,s} must remain inside core_rect (if check_core_clearance=true) and disjoint from other macros, blockages, and placed stdcells (if check_stdcells=true).",
            "formula_latex": r"\forall i \in \mathcal{M},\, \forall s \in \text{PinSides}(i, o_i):\; K_{i,s}(d_{\text{pin}}) \subseteq \text{Core} \;\land\; K_{i,s} \cap^{\circ} (\mathcal{M}_{-i} \cup \mathcal{B} \cup \mathcal{C}_{\text{std}}) = \emptyset",
            "unit": "um",
            "allowed_units": ["um", "dbu", "grid_unit"],
            "supported_stages": ALL_STAGES,
            "default_severity": "hard_error",
            "params_schema": params_map["pin_access_keepout"],
            "default_params_example": {"keepout_depth": 2.0, "check_core_clearance": True, "check_macro_blockage_overlap": True, "check_stdcells": True, "prefer_pins_facing_core_center": False},
            "ieda_native_equivalence": {
                "mode": "subset_plus_stricter_physical",
                "ieda_checks": ["pin_metrics.py orientation transform", "KB-HEU-001 (M1/M2 pin access corridor)"],
                "notes": "Uses exact pin_metrics.py 8-orientation coordinate transform to determine oriented pin sides and verify unobstructed access corridors."
            },
            "conflict_pairs": ["MS-CORE_BOUNDARY", "MS-FIXED_MACROS", "MS-CHANNEL_WIDTH"],
            "kb_refs": ["KB-HEU-001"],
            "limitations": ["If a macro has neither pin_sides nor pins metadata, pin-side keepout falls back to empty set unless explicitly specified."]
        },
        {
            "rule_id": "MS-HIGH_INTERCONNECT_MACRO_CLUSTER",
            "category": "soft_preference",
            "kind": "high_interconnect_macro_cluster",
            "origin": "pd04_cluster_extension",
            "title_zh": "高互联硬宏簇邻近软约束",
            "title_en": "High-Interconnect Macro Cluster Proximity",
            "math_definition": "For every pair of distinct macros (i, j) connected by at least min_shared_nets nets (or belonging to the same explicit_cluster), the Manhattan distance D(i, j) (center-to-center or edge-to-edge) satisfies D(i, j) <= max_manhattan_dist. Evaluated as a soft preference that never relaxes hard constraints.",
            "formula_latex": r"\forall (i, j) \in \mathcal{M}^2:\; c_{ij} \ge c_{\min} \implies D_{\text{Manhattan}}(i, j) \le D_{\max}",
            "unit": "um",
            "allowed_units": ["um", "dbu", "grid_unit"],
            "supported_stages": ALL_STAGES,
            "default_severity": "soft_warning",
            "params_schema": params_map["high_interconnect_macro_cluster"],
            "default_params_example": {"min_shared_nets": 4, "max_manhattan_dist": 60.0, "distance_mode": "center_manhattan"},
            "ieda_native_equivalence": {
                "mode": "host_policy_extension",
                "ieda_checks": ["KB-LIT-006 (Hier-RTLMP macro clustering)", "EDAgent connected_groups net affinity"],
                "notes": "Models connectivity-driven clustering in soft_preferences so it guides optimization while strictly obeying conflict_policy (never relaxing hard constraints)."
            },
            "conflict_pairs": ["MS-BOUNDARY_AFFINITY_RATIO", "MS-CHANNEL_WIDTH"],
            "kb_refs": ["KB-LIT-006", "KB-HEU-003"],
            "limitations": ["Evaluated against flat netlists or explicit_clusters; logical hierarchy names are not required."]
        },
        {
            "rule_id": "MS-OBJ_WEIGHTED_MACRO_CENTER_HPWL",
            "category": "objective",
            "kind": "weighted_macro_center_hpwl",
            "origin": "pd02_objective_metric",
            "title_zh": "目标函数：加权宏中心半周线长（HPWL）",
            "title_en": "Objective: Weighted Macro-Center HPWL",
            "math_definition": "Sum over all nets e of weight(e) * ((max x_v - min x_v) + (max y_v - min y_v)) where each macro v is represented by its oriented bounding-box center (x_v + w'_v/2, y_v + h'_v/2) and each port by (px, py). Supported only at L0_toy_geometry and L1_real_macro_legal; fails closed with unsupported_metric at L2/L3.",
            "formula_latex": r"\text{HPWL}_{\text{ctr}} = \sum_{e \in \mathcal{E}} w_e \Big[(\max_{v \in e} cx_v - \min_{v \in e} cx_v) + (\max_{v \in e} cy_v - \min_{v \in e} cy_v)\Big]",
            "unit": "grid_unit",
            "allowed_units": ["grid_unit", "um"],
            "supported_stages": ["L0_toy_geometry", "L1_real_macro_legal"],
            "default_severity": "objective_metric",
            "params_schema": {"type": "object", "additionalProperties": False, "properties": {}},
            "default_params_example": {},
            "ieda_native_equivalence": {
                "mode": "exact_1_to_1",
                "ieda_checks": ["geometry.py: hpwl(case)"],
                "notes": "Matches EDAgent/macro_agent/geometry.py hpwl() identically on connected_groups and blocked_channel (e.g. 2145.0)."
            },
            "conflict_pairs": [],
            "kb_refs": ["KB-HEU-007"],
            "limitations": ["Macro-center proxy ignores physical pin offsets; strictly barred from L2/L3 via unsupported_metric."]
        },
        {
            "rule_id": "MS-OBJ_PIN_BASED_HPWL",
            "category": "objective",
            "kind": "pin_based_hpwl_um",
            "origin": "pd02_objective_metric",
            "title_zh": "目标函数：引脚级物理半周线长（um）",
            "title_en": "Objective: Pin-Based Physical HPWL (um)",
            "math_definition": "Sum over all signal nets e of ((max x_pin - min x_pin) + (max y_pin - min y_pin)) in integer DBU divided by dbu_per_micron, using exact 8-orientation LEF pin transforms. Supported only at L1-L3; fails closed with unsupported_metric at L0_toy_geometry.",
            "formula_latex": r"\text{HPWL}_{\text{pin}} = \frac{1}{\text{DBU}/\mu\text{m}} \sum_{e \in \mathcal{E}} \Big[(\max_{p \in e} x_p^{\text{dbu}} - \min_{p \in e} x_p^{\text{dbu}}) + (\max_{p \in e} y_p^{\text{dbu}} - \min_{p \in e} y_p^{\text{dbu}})\Big]",
            "unit": "um",
            "allowed_units": ["um"],
            "supported_stages": REAL_STAGES,
            "default_severity": "objective_metric",
            "params_schema": {"type": "object", "additionalProperties": False, "properties": {}},
            "default_params_example": {},
            "ieda_native_equivalence": {
                "mode": "metric_exact_dbu",
                "ieda_checks": ["iPL: Total HPWL (DBU)", "pin_metrics.py: measure() & audit()"],
                "notes": "Matches pin_metrics.py integer DBU orientation transformation and iPL Total HPWL definition; not routed wirelength."
            },
            "conflict_pairs": [],
            "kb_refs": ["KB-API-006", "KB-HEU-007"],
            "limitations": ["Requires positive integer dbu_per_micron and real pin coordinates; fails closed at L0 with unsupported_metric."]
        },
        {
            "rule_id": "MS-OBJ_MEAN_BOUNDARY_DISTANCE",
            "category": "objective",
            "kind": "mean_boundary_distance_um",
            "origin": "pd02_objective_metric",
            "title_zh": "目标函数：硬宏平均最近核边界距离",
            "title_en": "Objective: Mean Nearest Core Boundary Distance",
            "math_definition": "Arithmetic mean over scoped macros i of d_i = min(x_i - x_0, y_i - y_0, x_1 - (x_i + w'_i), y_1 - (y_i + h'_i)), expressed in um (L1-L3) or layout distance_unit.",
            "formula_latex": r"\overline{d} = \frac{1}{|\mathcal{M}_{\text{scope}}|} \sum_{i \in \mathcal{M}_{\text{scope}}} d_i",
            "unit": "um",
            "allowed_units": ["um", "grid_unit"],
            "supported_stages": ALL_STAGES,
            "default_severity": "objective_metric",
            "params_schema": {"type": "object", "additionalProperties": False, "properties": {"target_macro_ids": {"type": "array", "items": {"type": "string"}}}},
            "default_params_example": {},
            "ieda_native_equivalence": {
                "mode": "host_policy_extension",
                "ieda_checks": ["KB-LIT-001 (d_i formulation)"],
                "notes": "Computes exact geometric clearance to core boundary; when combined with HPWL must use lexicographic, epsilon_constraint, or weighted_normalized."
            },
            "conflict_pairs": [],
            "kb_refs": ["KB-LIT-001", "KB-LIT-002"],
            "limitations": ["Raw addition with HPWL without normalization_ref is blocked by conflict/unit guard."]
        },
        {
            "rule_id": "MS-OBJ_BOUNDARY_COVERAGE_RATIO",
            "category": "objective",
            "kind": "boundary_coverage_ratio",
            "origin": "pd02_objective_metric",
            "title_zh": "目标函数：满足边距阈值的硬宏占比",
            "title_en": "Objective: Boundary Coverage Ratio",
            "math_definition": "Fraction of scoped macros satisfying d_i <= delta: |{i : d_i <= delta}| / |M_scope| in [0, 1].",
            "formula_latex": r"\text{BCR}(\delta) = \frac{|\{i \in \mathcal{M}_{\text{scope}} : d_i \le \delta\}|}{|\mathcal{M}_{\text{scope}}|}",
            "unit": "ratio",
            "allowed_units": ["ratio"],
            "supported_stages": ALL_STAGES,
            "default_severity": "objective_metric",
            "params_schema": {"type": "object", "additionalProperties": False, "properties": {"delta": {"type": "number", "minimum": 0}, "target_macro_ids": {"type": "array", "items": {"type": "string"}}}},
            "default_params_example": {"delta": 10.0},
            "ieda_native_equivalence": {
                "mode": "host_policy_extension",
                "ieda_checks": ["KB-LIT-001 (fraction d_i <= delta)"],
                "notes": "Dimensionless ratio metric in [0, 1]; complements mean_boundary_distance_um."
            },
            "conflict_pairs": [],
            "kb_refs": ["KB-LIT-001", "KB-HEU-003"],
            "limitations": ["Requires explicit delta threshold (defaults to 0.0 if omitted, i.e., exact edge abutment)."]
        },
    ]

    catalog = {
        "schema_version": "pd04-modelspec-catalog-v1",
        "catalog_version": "1.0.0",
        "generated_at": "2026-12-13T00:45:00+08:00",
        "conflict_policy": "report_and_abort_never_relax_hard_constraints",
        "supported_metrics_by_stage": SUPPORTED_METRICS_BY_STAGE,
        "rule_count": len(rules),
        "rules": rules,
    }

    catalog_schema = load_schema(ROOT / "schemas/modelspec_rules_catalog.schema.json")
    assert_valid_schema(catalog, catalog_schema, label="modelspec_rules_v1")

    # Cross-verify all kb_refs against EDA-PD-03 if available locally
    pd03_kb_path = ROOT.parent / "EDA-PD-03/data/knowledge_base_v1.json"
    if pd03_kb_path.is_file():
        kb_data = json.loads(pd03_kb_path.read_text(encoding="utf-8"))
        entries = kb_data if isinstance(kb_data, list) else kb_data.get("entries", kb_data.get("items", []))
        valid_kb_ids = {e["entry_id"] for e in entries}
        for rule in rules:
            missing = [k for k in rule["kb_refs"] if k not in valid_kb_ids]
            if missing:
                raise ValueError(f"Rule {rule['rule_id']} references unknown PD-03 KB IDs: {missing}")

    out_path = ROOT / "data/modelspec_rules_v1.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Built & validated {out_path} ({len(rules)} rules: 14 hard + 1 soft + 4 objectives)")
    return catalog


if __name__ == "__main__":
    build_rules_catalog()
