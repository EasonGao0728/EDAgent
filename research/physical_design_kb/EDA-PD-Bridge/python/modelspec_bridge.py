"""Zero-invasive ModelSpec & geometry bridge connecting EDA-PD-02/04 with EDAgent/macro_agent/algorithm_agent.py.

Key cross-module interoperability feature discovered during source inspection:
- EDAgent real toy fixtures (connected_groups.json, blocked_channel.json) declare `"units": "abstract_units"`,
  and algorithm_agent.check_spec() requires `spec["units"] == request["units"]`.
- EDA-PD-02 pd02-modelspec-v1 canonicalizes L0 toy units as `distance_unit = "grid_unit"`.
- This bridge translates `abstract_units <-> grid_unit` transparently ONLY at `L0_toy_geometry`
  while strictly failing closed on L1-L3 physical stages, unsupported_metric, mixed-unit addition,
  and hard-constraint conflicts (ABORT_SPEC_CONFLICT, relaxed=False).
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

from .paths import ensure_edagent_path, ensure_pd_paths

ensure_pd_paths()

from def_adapter import toy_case_to_layout_state  # noqa: E402
from geometry_checker import check_model_spec  # noqa: E402
from pd02_contracts import (  # noqa: E402
    ContractError,
    to_legacy_algorithm_agent_spec,
    validate_model_spec,
)

# Exact 7 legacy hard constraint kinds from EDAgent/macro_agent/algorithm_agent.py:20
LEGACY_CONSTRAINTS = [
    "core_boundary",
    "grid",
    "fixed_macros",
    "non_overlap",
    "min_spacing",
    "blockages",
    "target_scope",
]


def _import_edagent_toy_modules(edagent_root: Path | None = None):
    """Lazily import read-only EDAgent algorithm_agent, geometry, and adapters.toy (0 .pyc writes)."""
    ensure_edagent_path(edagent_root)
    from macro_agent import algorithm_agent, geometry  # noqa: WPS433
    from macro_agent.adapters import toy as toy_adapter  # noqa: WPS433

    return algorithm_agent, geometry, toy_adapter


def toy_request_to_pd02_spec(
    request: dict[str, Any],
    toy_case: dict[str, Any],
    *,
    model_spec_id: str | None = None,
    knowledge_refs: list[str] | None = None,
) -> dict[str, Any]:
    """Lift an EDAgent tool_request_v1 + toy case snapshot into a validated pd02-modelspec-v1."""
    core = toy_case["core"]
    core_rect = [core["x"], core["y"], core["x"] + core["width"], core["y"] + core["height"]]
    target_ids = list(request["target_ids"])
    fixed_ids = [m["id"] for m in toy_case["macros"] if m.get("fixed", False)]
    movable_ids = [m["id"] for m in toy_case["macros"] if not m.get("fixed", False)]
    if not set(target_ids) <= set(movable_ids):
        raise ContractError(f"target_ids {target_ids} includes non-movable or unknown macro IDs")

    legacy_units = str(request.get("units", toy_case.get("units", "grid_unit")))
    case_slug = "".join(ch if ch.isalnum() else "-" for ch in toy_case["case_id"].upper()).strip("-") or "TOY"
    spec_id = model_spec_id or f"MSPEC-BRIDGE-{case_slug}-01"

    allowed_orients: list[str] = ["R0"]
    for m in toy_case["macros"]:
        for o in m.get("allowed_orientations", ["R0"]):
            if o not in allowed_orients:
                allowed_orients.append(o)

    spec: dict[str, Any] = {
        "schema_version": "pd02-modelspec-v1",
        "model_spec_id": spec_id,
        "request_id": str(request["request_id"]),
        "base_state_id": str(request["base_state_id"]),
        "evaluation_stage": "L0_toy_geometry",
        "units": {
            "distance_unit": "grid_unit",
            "dbu_per_micron": None,
            "area_unit": "grid_unit^2",
        },
        "variables": {
            "movable_macro_ids": target_ids,
            "fixed_macro_ids": fixed_ids,
            "allow_rotation": False,
            "allowed_orientations": ["R0"],
            "allow_core_resize": False,
            "description": f"Movable toy macro coordinates for {target_ids} (legacy units='{legacy_units}')",
        },
        "objective": {
            "template_id": "legal_then_min_weighted_hpwl",
            "primary_metric": str(request["metric"]),
            "direction": "minimize",
            "combination_mode": "single",
            "secondary_terms": [],
        },
        "hard_constraints": [
            {"rule_id": "MS-CORE_BOUNDARY", "kind": "core_boundary", "params": {"core_rect": core_rect}, "unit": "grid_unit"},
            {
                "rule_id": "MS-GRID",
                "kind": "grid",
                "params": {
                    "step_x": toy_case.get("grid", 1),
                    "step_y": toy_case.get("grid", 1),
                    "origin_x": core["x"],
                    "origin_y": core["y"],
                    "allowed_orientations": ["R0"],
                },
                "unit": "grid_unit",
            },
            {"rule_id": "MS-FIXED_MACROS", "kind": "fixed_macros", "params": {"ids": fixed_ids}, "unit": None},
            {"rule_id": "MS-NON_OVERLAP", "kind": "non_overlap", "params": {"scope": "macros_only"}, "unit": "grid_unit"},
            {"rule_id": "MS-MIN_SPACING", "kind": "min_spacing", "params": {"min_gap": toy_case.get("min_spacing", 0)}, "unit": "grid_unit"},
            {"rule_id": "MS-BLOCKAGES", "kind": "blockages", "params": {"respect_all_keepouts": True}, "unit": "grid_unit"},
            {"rule_id": "MS-TARGET_SCOPE", "kind": "target_scope", "params": {"allowed_ids": target_ids}, "unit": None},
        ],
        "soft_preferences": [],
        "conflict_policy": "report_and_abort_never_relax_hard_constraints",
        "knowledge_refs": list(knowledge_refs or ["KB-LIT-001", "KB-API-009"]),
        "assumptions": [
            f"L0 toy geometry lifted from EDAgent request '{request['request_id']}' (legacy units='{legacy_units}' mapped to canonical 'grid_unit')",
        ],
        "limitations": [
            "L0 toy macro-center HPWL proxy only; does not represent real chip pins, routing congestion, DRC, or timing",
        ],
        "host_status": "accepted_template",
    }
    return validate_model_spec(spec)


def validate_and_check_modelspec(
    spec: dict[str, Any],
    layout_state: dict[str, Any],
) -> dict[str, Any]:
    """Run EDA-PD-02 schema/contract check followed by EDA-PD-04 standalone geometry checker."""
    validate_model_spec(spec)
    result = check_model_spec(spec, layout_state)
    return result


def downgrade_to_algorithm_agent_spec(
    spec: dict[str, Any],
    method: str,
    *,
    request: dict[str, Any] | None = None,
    verify_with_edagent: bool = True,
    edagent_root: Path | None = None,
) -> dict[str, Any]:
    """Downgrade an L0 pd02-modelspec-v1 to EDAgent/macro_agent/algorithm_agent.py SPEC_SCHEMA.

    Handles the real-world L0 unit alias (`grid_unit` -> `request['units']`, e.g. `abstract_units`)
    strictly at L0_toy_geometry, and optionally validates the downgraded dict directly against
    EDAgent's live `algorithm_agent.check_spec(legacy_spec, request)`.
    """
    legacy = to_legacy_algorithm_agent_spec(spec, method)
    mapped_units = legacy["units"]
    unit_bridge_applied = False

    if request is not None:
        req_units = str(request.get("units", ""))
        if req_units and req_units != mapped_units:
            # Allow bridging abstract/custom toy unit names ONLY at L0_toy_geometry
            if spec.get("evaluation_stage") == "L0_toy_geometry" and mapped_units == "grid_unit":
                legacy["units"] = req_units
                unit_bridge_applied = True

    host_accepted = None
    if verify_with_edagent and request is not None:
        algorithm_agent, _, _ = _import_edagent_toy_modules(edagent_root)
        host_accepted = algorithm_agent.check_spec(copy.deepcopy(legacy), request)

    return {
        "legacy_spec": legacy,
        "unit_bridge_applied": unit_bridge_applied,
        "canonical_pd02_unit": spec["units"]["distance_unit"],
        "edagent_host_accepted": host_accepted,
    }


def verify_toy_case_parity_with_edagent(
    toy_case: dict[str, Any],
    *,
    target_ids: list[str] | None = None,
    request: dict[str, Any] | None = None,
    edagent_root: Path | None = None,
) -> dict[str, Any]:
    """Verify exact legality + HPWL + check_spec parity between EDAgent and EDA-PD-02/04 on a real toy case."""
    algorithm_agent, geometry, toy_adapter = _import_edagent_toy_modules(edagent_root)

    validated_case = toy_adapter.validate_case(toy_case)
    ed_errors = geometry.legality(validated_case)
    ed_metrics = geometry.metrics(validated_case)
    ed_legal = len(ed_errors) == 0

    movable = [m["id"] for m in validated_case["macros"] if not m["fixed"]]
    req = request or {
        "schema_version": "tool_request_v1",
        "request_id": "req_0123456789abcdef01234567",
        "base_state_id": "bridge_parity_snapshot",
        "metric": "weighted_macro_center_hpwl",
        "units": validated_case["units"],
        "target_ids": list(target_ids or movable),
        "hard_constraints": list(algorithm_agent.CONSTRAINTS),
    }

    pd02_spec = toy_request_to_pd02_spec(req, validated_case)
    pd04_layout = toy_case_to_layout_state(validated_case)
    pd04_res = check_model_spec(pd02_spec, pd04_layout)
    pd04_legal = pd04_res["status"] == "PASS"
    pd04_hpwl = float(pd04_res["objectives"]["primary"]["value"])
    ed_hpwl = float(ed_metrics["weighted_hpwl"])
    hpwl_abs_diff = abs(pd04_hpwl - ed_hpwl)

    downgrade = downgrade_to_algorithm_agent_spec(
        pd02_spec,
        method="Coordinate descent over legal grid swaps preserving all 7 frozen constraints.",
        request=req,
        verify_with_edagent=True,
        edagent_root=edagent_root,
    )

    return {
        "case_id": validated_case["case_id"],
        "edagent_units": validated_case["units"],
        "edagent_legal": ed_legal,
        "edagent_errors": ed_errors,
        "pd04_status": pd04_res["status"],
        "pd04_legal": pd04_legal,
        "legality_parity": ed_legal == pd04_legal,
        "edagent_weighted_hpwl": ed_hpwl,
        "pd04_weighted_hpwl": pd04_hpwl,
        "hpwl_abs_diff": hpwl_abs_diff,
        "hpwl_parity": hpwl_abs_diff < 1e-9,
        "unit_bridge_applied": downgrade["unit_bridge_applied"],
        "edagent_check_spec_status": downgrade["edagent_host_accepted"]["host_status"],
        "edagent_constraints_exact_match": sorted(algorithm_agent.CONSTRAINTS) == sorted(LEGACY_CONSTRAINTS),
        "all_parity_checks_passed": (
            ed_legal == pd04_legal
            and hpwl_abs_diff < 1e-9
            and downgrade["edagent_host_accepted"]["host_status"] == "accepted_template"
            and sorted(algorithm_agent.CONSTRAINTS) == sorted(LEGACY_CONSTRAINTS)
        ),
    }
