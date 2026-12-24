"""Rule registry loader and Fail-Closed ModelSpec validator for EDA-PD-04."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from schema_validator import SchemaValidationError, load_schema, validate_against_schema

ROOT = Path(__file__).resolve().parents[1]
CONFLICT_POLICY = "report_and_abort_never_relax_hard_constraints"

SUPPORTED_METRICS_BY_STAGE: dict[str, set[str]] = {
    "L0_toy_geometry": {"weighted_macro_center_hpwl", "mean_boundary_distance_um", "boundary_coverage_ratio"},
    "L1_real_macro_legal": {"weighted_macro_center_hpwl", "pin_based_hpwl_um", "mean_boundary_distance_um", "boundary_coverage_ratio"},
    "L2_std_placement_proxy": {"pin_based_hpwl_um", "mean_boundary_distance_um", "boundary_coverage_ratio"},
    "L3_full_backend": {"pin_based_hpwl_um", "mean_boundary_distance_um", "boundary_coverage_ratio"},
}

DISTANCE_KINDS = {
    "core_boundary",
    "grid",
    "non_overlap",
    "min_spacing",
    "blockages",
    "macro_halo",
    "channel_width",
    "boundary_affinity_ratio",
    "pin_access_keepout",
    "high_interconnect_macro_cluster",
}
RATIO_KINDS = {"macro_area_ratio_cap", "core_utilization_range", "aspect_ratio_target"}
IDENTITY_KINDS = {"fixed_macros", "target_scope"}

RULE_ID_RE = re.compile(r"^MS-[A-Z0-9_]+$")


class ModelSpecValidationError(ValueError):
    """Fail-closed validation error carrying a structured error code."""

    def __init__(self, code: str, message: str, *, rule_ids: list[str] | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.rule_ids = rule_ids or []


def load_rules_catalog(path: Path | None = None) -> dict[str, Any]:
    target = path or (ROOT / "data/modelspec_rules_v1.json")
    data = json.loads(target.read_text(encoding="utf-8"))
    schema = load_schema(ROOT / "schemas/modelspec_rules_catalog.schema.json")
    errs = validate_against_schema(data, schema)
    if errs:
        raise ModelSpecValidationError("invalid_catalog", "; ".join(errs[:5]))
    return data


def get_rule_index(catalog: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    cat = catalog or load_rules_catalog()
    return {r["kind"]: r for r in cat["rules"]}


def validate_spec_fail_closed(spec: dict[str, Any], *, catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate ModelSpec instance against PD04 Draft 2020-12 schema + semantic invariants.

    Checks unsupported_metric, conflict_policy, mixed-unit normalization, stage units,
    and per-rule unit/parameter bounds deterministically.
    """
    if not isinstance(spec, dict):
        raise ModelSpecValidationError("invalid_spec", "ModelSpec must be a JSON object")

    if spec.get("conflict_policy") != CONFLICT_POLICY:
        raise ModelSpecValidationError(
            "invalid_conflict_policy",
            f"conflict_policy must be '{CONFLICT_POLICY}' (never silently relax hard constraints)",
        )

    stage = spec.get("evaluation_stage")
    if stage not in SUPPORTED_METRICS_BY_STAGE:
        raise ModelSpecValidationError("invalid_stage", f"unsupported evaluation_stage: {stage!r}")

    # 1. Fail-closed unsupported_metric check BEFORE schema enum errors mask custom metric strings
    obj = spec.get("objective")
    if not isinstance(obj, dict):
        raise ModelSpecValidationError("invalid_spec", "objective must be an object")
    supported = SUPPORTED_METRICS_BY_STAGE[stage]
    pm = obj.get("primary_metric")
    if pm not in supported:
        raise ModelSpecValidationError(
            "unsupported_metric",
            f"primary_metric '{pm}' is not supported at evaluation_stage='{stage}' (supported={sorted(supported)})",
        )
    mode = obj.get("combination_mode")
    sec = obj.get("secondary_terms", [])
    if mode == "single" and sec:
        raise ModelSpecValidationError("invalid_objective", "combination_mode='single' cannot include secondary_terms")
    for term in sec:
        t_metric = term.get("metric") if isinstance(term, dict) else None
        if t_metric not in supported:
            raise ModelSpecValidationError(
                "unsupported_metric",
                f"secondary metric '{t_metric}' is not supported at evaluation_stage='{stage}'",
            )
        if mode == "weighted_normalized":
            if term.get("weight") is None or not term.get("normalization_ref"):
                raise ModelSpecValidationError(
                    "invalid_mixed_unit_objective",
                    "weighted_normalized requires explicit weight and normalization_ref on every secondary term",
                )
        if mode == "epsilon_constraint" and term.get("epsilon_bound") is None:
            raise ModelSpecValidationError(
                "invalid_objective",
                "epsilon_constraint requires explicit epsilon_bound on every secondary term",
            )

    # 2. Units vs evaluation_stage check
    units = spec.get("units")
    if not isinstance(units, dict):
        raise ModelSpecValidationError("invalid_units", "units must be an object")
    dist_unit = units.get("distance_unit")
    dbu = units.get("dbu_per_micron")
    if stage == "L0_toy_geometry":
        if dist_unit != "grid_unit":
            raise ModelSpecValidationError("unit_mismatch", "L0_toy_geometry requires units.distance_unit == 'grid_unit'")
    else:
        if dist_unit not in {"um", "dbu"}:
            raise ModelSpecValidationError("unit_mismatch", f"{stage} requires physical distance_unit 'um' or 'dbu', got {dist_unit!r}")
        if not isinstance(dbu, int) or isinstance(dbu, bool) or dbu < 1:
            raise ModelSpecValidationError("unit_mismatch", f"{stage} requires positive integer units.dbu_per_micron")

    # 3. Structural Draft 2020-12 JSON Schema validation (includes per-rule params schemas)
    inst_schema = load_schema(ROOT / "schemas/modelspec_instance_v1.schema.json")
    schema_errs = validate_against_schema(spec, inst_schema)
    if schema_errs:
        raise ModelSpecValidationError("invalid_schema", "; ".join(schema_errs[:6]))

    # 4. Semantic per-rule parameter and unit checks
    rule_idx = get_rule_index(catalog)
    for item in [*spec.get("hard_constraints", []), *spec.get("soft_preferences", [])]:
        rid = item["rule_id"]
        kind = item["kind"]
        unit = item.get("unit")
        params = item["params"]
        if not RULE_ID_RE.fullmatch(rid):
            raise ModelSpecValidationError("invalid_rule_id", f"invalid rule_id: {rid}", rule_ids=[rid])
        rule_def = rule_idx.get(kind)
        if rule_def is None:
            raise ModelSpecValidationError("unsupported_rule_kind", f"unknown rule kind '{kind}'", rule_ids=[rid])

        if kind in DISTANCE_KINDS:
            if unit is not None and unit not in rule_def["allowed_units"]:
                raise ModelSpecValidationError("unit_mismatch", f"{rid} ({kind}) got invalid unit {unit!r}", rule_ids=[rid])
            if stage == "L0_toy_geometry" and unit in {"um", "dbu"}:
                raise ModelSpecValidationError("unit_mismatch", f"{rid} uses physical unit '{unit}' at L0_toy_geometry", rule_ids=[rid])
            if stage != "L0_toy_geometry" and unit == "grid_unit":
                raise ModelSpecValidationError("unit_mismatch", f"{rid} uses 'grid_unit' at physical stage {stage}", rule_ids=[rid])
        elif kind in RATIO_KINDS:
            if unit not in {"ratio", "dimensionless"}:
                raise ModelSpecValidationError("unit_mismatch", f"{rid} ({kind}) requires unit='ratio', got {unit!r}", rule_ids=[rid])
        elif kind in IDENTITY_KINDS:
            if unit is not None:
                raise ModelSpecValidationError("unit_mismatch", f"{rid} ({kind}) requires unit=null, got {unit!r}", rule_ids=[rid])

        # Bounds ordering invariants within single rule params
        if kind == "core_boundary":
            x0, y0, x1, y1 = params["core_rect"]
            if x1 <= x0 or y1 <= y0:
                raise ModelSpecValidationError("invalid_rule_params", f"{rid}: core_rect must satisfy x1 > x0 and y1 > y0", rule_ids=[rid])
        elif kind == "core_utilization_range":
            if params["min_util"] > params["max_util"]:
                raise ModelSpecValidationError("invalid_rule_params", f"{rid}: min_util > max_util", rule_ids=[rid])
        elif kind == "aspect_ratio_target":
            if params["min_aspect_ratio"] > params["max_aspect_ratio"]:
                raise ModelSpecValidationError("invalid_rule_params", f"{rid}: min_aspect_ratio > max_aspect_ratio", rule_ids=[rid])
            if "target_ratio" in params and "tolerance" in params:
                tr, tol = params["target_ratio"], params["tolerance"]
                if tr + tol < params["min_aspect_ratio"] or tr - tol > params["max_aspect_ratio"]:
                    raise ModelSpecValidationError("invalid_rule_params", f"{rid}: target_ratio +/- tolerance disjoint from [min, max]", rule_ids=[rid])

    return spec
