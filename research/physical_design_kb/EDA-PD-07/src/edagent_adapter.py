"""Adapter converting native EDAgent run outputs (acceptance.json, metrics.json, memory.json)
into schema-validated EDA-PD-07 ablation run records without metric conflation.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ablation_protocol import STAGE_NO_DRC_OR_TIMING
from holdout_isolation import resolve_case_taxonomy, sha256_file
from schema_check import validate_pd07


def _extract_hpwl_um(metrics: dict[str, Any], acceptance: dict[str, Any]) -> tuple[float | None, str | None, int | None]:
    dbu = metrics.get("dbu_per_micron") or (acceptance.get("independent") or {}).get("units_dbu_per_micron")
    hpwl_um = metrics.get("hpwl_microns")
    if hpwl_um is None and metrics.get("hpwl_dbu") is not None and dbu:
        hpwl_um = float(metrics["hpwl_dbu"]) / float(dbu)
    hpwl_def = metrics.get("hpwl_definition")
    if hpwl_um is not None and not hpwl_def:
        hpwl_def = "unspecified_hpwl_definition"
    return (round(float(hpwl_um), 4) if hpwl_um is not None else None, hpwl_def, int(dbu) if dbu else None)


def _extract_kb_citations(memory: dict[str, Any] | None, frozen_kb_ids: set[str] | None) -> tuple[int, int]:
    if not memory:
        return 0, 0
    total = 0
    traceable = 0
    for receipt in memory.get("receipts", []):
        if receipt.get("tool") not in {"mp_task_retrieve", "mp_tools_search"}:
            continue
        ref_data = receipt.get("reference_data") or {}
        items = ref_data.get("results") or ref_data.get("items") or []
        for item in items:
            eid = item.get("entry_id") or item.get("id")
            if not eid:
                continue
            total += 1
            if frozen_kb_ids is None or eid in frozen_kb_ids:
                traceable += 1
    return total, traceable


def convert_edagent_artifacts_to_run_record(
    *,
    run_id: str,
    arm_id: str,
    repeat_idx: int,
    random_seed: int,
    evaluation_stage: str,
    model_id: str,
    tool_catalog_sha256: str,
    freeze_bundle_sha256: str,
    budget: dict[str, Any],
    acceptance: dict[str, Any],
    metrics: dict[str, Any],
    memory: dict[str, Any] | None = None,
    evidence_refs: list[dict[str, str]] | None = None,
    frozen_kb_ids: set[str] | None = None,
    token_usage: dict[str, int | None] | None = None,
    agent_llm_seconds: float = 0.0,
    early_stopped_runs: int = 0,
    early_stop_saved_seconds: float = 0.0,
    runs_to_legal_routable: int | None = None,
    hard_constraint_relaxation_count: int = 0,
    unsupported_metric_refusals: int = 0,
    holdout_promoted_entries_count: int = 0,
    promoted_kb_case_ids: list[str] | None = None,
    data_provenance: str = "LIVE_SERVER_VERIFIED",
) -> dict[str, Any]:
    """Convert native EDAgent JSON artifacts into a strictly typed pd07-ablation-run-record-v1 object."""
    case_id = str(acceptance.get("case_id") or metrics.get("case_id") or "")
    if not case_id:
        raise ValueError("acceptance.json or metrics.json must include non-empty case_id")
    tax = resolve_case_taxonomy(case_id)
    if not tax["split"].startswith("tier_"):
        raise ValueError(f"Case '{case_id}' is not an isolated holdout case (split='{tax['split']}')")

    hpwl_um, hpwl_def, dbu = _extract_hpwl_um(metrics, acceptance)
    unmeasured: dict[str, str] = {}

    # Strict stage-faithful null propagation: never fabricate L3 DRC/timing at L0/L1,
    # and never treat acceptance['drc']['passed'] (tool executed) as 0 violations.
    if evaluation_stage in STAGE_NO_DRC_OR_TIMING:
        drc_count: int | None = None
        wns_ns: float | None = None
        tns_ns: float | None = None
        unmeasured["drc_violations"] = f"Not measured at {evaluation_stage}"
        unmeasured["wns_ns"] = f"Not measured at {evaluation_stage}"
        unmeasured["tns_ns"] = f"Not measured at {evaluation_stage}"
    else:
        drc_block = acceptance.get("drc") or {}
        drc_count = drc_block.get("violation_count")
        if drc_count is None:
            unmeasured["drc_violations"] = "DRC stage did not emit violation_count"
        timing_block = metrics.get("timing")
        if isinstance(timing_block, dict):
            wns_ns = timing_block.get("wns_ns")
            tns_ns = timing_block.get("tns_ns")
        else:
            wns_ns = None
            tns_ns = None
            unmeasured["wns_ns"] = "Timing not measured or null in metrics.json"
            unmeasured["tns_ns"] = "Timing not measured or null in metrics.json"

    if hpwl_um is None:
        unmeasured["hpwl_um"] = "HPWL unavailable in metrics.json"

    macro_passed = bool((acceptance.get("macro_placement") or {}).get("passed", False))
    indep_passed = bool((acceptance.get("independent") or {}).get("passed", False))
    legal_passed = macro_passed and indep_passed and bool(acceptance.get("case_run_passed", False))
    routable_passed = bool(
        legal_passed
        and (
            evaluation_stage in {"L0_toy_geometry", "L1_real_macro_legal"}
            or acceptance.get("full_backend_workflow_completed", False)
        )
    )

    backend_runs_used = int(metrics.get("executions") or 1)
    resolved_runs_to_lr = runs_to_legal_routable if runs_to_legal_routable is not None else (backend_runs_used if routable_passed else None)

    tok = token_usage or {}
    prompt_tokens = tok.get("prompt_tokens")
    completion_tokens = tok.get("completion_tokens")
    total_tokens = tok.get("total_tokens")
    if total_tokens is None and prompt_tokens is not None and completion_tokens is not None:
        total_tokens = int(prompt_tokens) + int(completion_tokens)

    backend_sec = float(metrics.get("elapsed_wall_seconds") or 0.0)
    wall_sec = round(backend_sec + float(agent_llm_seconds), 3)
    kb_total, kb_traceable = _extract_kb_citations(memory, frozen_kb_ids)

    refs = list(evidence_refs or [])
    final_def = acceptance.get("final_def") or {}
    if not refs and final_def.get("path") and final_def.get("sha256"):
        refs.append({"path": str(final_def["path"]), "sha256": str(final_def["sha256"]), "kind": "final_def"})
    if not refs:
        raise ValueError("At least one SHA-256 verified evidence_ref is required.")

    record = {
        "schema_version": "pd07-ablation-run-record-v1",
        "run_id": run_id,
        "data_provenance": data_provenance,
        "arm_id": arm_id,
        "case_id": case_id,
        "base_design_id": tax["base_design_id"],
        "rtl_family": tax["rtl_family"],
        "holdout_tier": tax["split"],
        "repeat_idx": repeat_idx,
        "random_seed": random_seed,
        "evaluation_stage": evaluation_stage,
        "model_id": model_id,
        "tool_catalog_sha256": tool_catalog_sha256,
        "freeze_bundle_sha256": freeze_bundle_sha256,
        "budget": budget,
        "outcomes": {
            "legal_passed": legal_passed,
            "routable_passed": routable_passed,
            "backend_runs_used": backend_runs_used,
            "runs_to_legal_routable": resolved_runs_to_lr,
            "early_stopped_runs": early_stopped_runs,
            "early_stop_saved_seconds": float(early_stop_saved_seconds),
            "termination_reason": "target_met" if routable_passed else str(acceptance.get("overall_phase1") or "budget_exhausted_or_failed"),
        },
        "physical_metrics": {
            "hpwl_um": hpwl_um,
            "hpwl_definition": hpwl_def,
            "dbu_per_micron": dbu,
            "drc_violations": drc_count,
            "wns_ns": wns_ns,
            "tns_ns": tns_ns,
            "unmeasured_reasons": unmeasured,
        },
        "cost_metrics": {
            "total_tokens": total_tokens,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "context_json_chars": tok.get("context_json_chars"),
            "llm_calls": int(metrics.get("model_reservations") or 0),
            "maker_calls": int(metrics.get("maker_calls") or 0),
            "wall_seconds": wall_sec,
            "agent_llm_seconds": float(agent_llm_seconds),
            "backend_eda_seconds": backend_sec,
        },
        "compliance": {
            "kb_citations_total": kb_total,
            "kb_citations_traceable": kb_traceable,
            "hard_constraint_relaxation_count": hard_constraint_relaxation_count,
            "unsupported_metric_refusals": unsupported_metric_refusals,
            "holdout_promoted_entries_count": holdout_promoted_entries_count,
            "promoted_kb_case_ids": list(promoted_kb_case_ids or []),
        },
        "evidence_refs": refs,
    }
    validate_pd07(record, "ablation_run_record_v1.schema.json", label=f"adapted_{run_id}")
    return record


def load_edagent_dir_record(run_dir: Path, **kwargs: Any) -> dict[str, Any]:
    """Convenience loader reading acceptance.json, metrics.json, and optional memory.json from a run directory."""
    acc_p = run_dir / "acceptance.json"
    met_p = run_dir / "metrics.json"
    mem_p = run_dir / "memory.json"
    acceptance = json.loads(acc_p.read_text(encoding="utf-8"))
    metrics = json.loads(met_p.read_text(encoding="utf-8"))
    memory = json.loads(mem_p.read_text(encoding="utf-8")) if mem_p.is_file() else None
    refs = [
        {"path": str(acc_p), "sha256": sha256_file(acc_p), "kind": "acceptance_json"},
        {"path": str(met_p), "sha256": sha256_file(met_p), "kind": "metrics_json"},
    ]
    return convert_edagent_artifacts_to_run_record(
        acceptance=acceptance,
        metrics=metrics,
        memory=memory,
        evidence_refs=refs,
        **kwargs,
    )
