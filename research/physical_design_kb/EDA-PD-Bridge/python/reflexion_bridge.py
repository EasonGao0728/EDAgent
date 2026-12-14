"""Zero-invasive Dual-Layer Reflexion, Rework Protocol & Feedback Ingestion bridge.

Connects:
- EDA-PD-02 Item 5 feedback contract: {case_id, state_id, metrics_snapshot, evidence_refs}
- EDA-PD-06 ShortTermMemory, FailureReworkRecord, HostPromotionGate (8-gate), LongTermReflexionStore
- EDA-PD-07 Holdout Freeze Manifest (all 36 Tier-A/Tier-B holdout aliases blocked at Gate 3)
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

from .paths import (
    DEFAULT_EDAGENT_ROOT,
    PD07_ROOT,
    default_bridge_cache_root,
    ensure_pd_paths,
)

ensure_pd_paths()

from long_term_store import LongTermReflexionStore  # noqa: E402
from rework_protocol import build_failure_rework_record  # noqa: E402
from short_term_memory import ShortTermMemory, compute_task_scope  # noqa: E402

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
L3_ONLY_METRICS = ("drc_violations", "routed_wirelength_um", "wns_ns", "tns_ns", "total_power_mw")
VALID_EVAL_LEVELS = {
    "L0_toy_geometry",
    "L1_real_macro_legal",
    "L2_std_placement_proxy",
    "L3_full_backend",
}


class FeedbackContractError(ValueError):
    """Raised when algorithm/evaluation feedback violates null-safety or evidence integrity."""


def load_holdout_case_aliases() -> set[str]:
    """Load all frozen Tier-A and Tier-B holdout case aliases from EDA-PD-07 read-only."""
    manifest = json.loads((PD07_ROOT / "data/holdout_freeze_manifest_v1.json").read_text(encoding="utf-8"))
    aliases: set[str] = set()
    for case in manifest["holdout_set"]["cases"]:
        aliases.add(str(case["case_id"]).lower())
        aliases.add(str(case["base_design_id"]).lower())
        for al in case.get("aliases_and_variants", []):
            aliases.add(str(al).lower())
    return aliases


def validate_feedback_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate EDA-PD-02 Item 5 cross-module feedback: {case_id, state_id, metrics_snapshot, evidence_refs}.

    Enforces:
    - Required fields present and non-empty
    - Every evidence_ref carries a valid 64-hex sha256
    - Unmeasured downstream L3 metrics (DRC, routed wirelength, WNS/TNS, power) MUST be null at L0/L1/L2
    """
    if not isinstance(payload, dict):
        raise FeedbackContractError("feedback payload must be an object")

    for req in ("case_id", "state_id", "metrics_snapshot", "evidence_refs"):
        if req not in payload:
            raise FeedbackContractError(f"missing required feedback field: {req}")

    case_id = str(payload["case_id"]).strip()
    state_id = str(payload["state_id"]).strip()
    if not case_id or not state_id:
        raise FeedbackContractError("case_id and state_id must be non-empty strings")

    stage = str(payload.get("evaluation_stage", "L1_real_macro_legal"))
    if stage not in VALID_EVAL_LEVELS:
        raise FeedbackContractError(f"invalid evaluation_stage: {stage}")

    metrics = payload["metrics_snapshot"]
    if not isinstance(metrics, dict):
        raise FeedbackContractError("metrics_snapshot must be an object")

    if stage in ("L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy"):
        fabricated = [k for k in L3_ONLY_METRICS if metrics.get(k) is not None]
        if fabricated:
            raise FeedbackContractError(
                f"unmeasured_downstream_metric_must_be_null: stage='{stage}' cannot populate {fabricated}"
            )

    refs = payload["evidence_refs"]
    if not isinstance(refs, list) or not refs:
        raise FeedbackContractError("evidence_refs must be a non-empty list")
    for idx, ref in enumerate(refs):
        if not isinstance(ref, dict):
            raise FeedbackContractError(f"evidence_refs[{idx}] must be an object")
        if not str(ref.get("path", "")).strip():
            raise FeedbackContractError(f"evidence_refs[{idx}].path is required")
        sha = str(ref.get("sha256", "")).lower()
        if not SHA256_RE.fullmatch(sha):
            raise FeedbackContractError(f"evidence_refs[{idx}].sha256 must be 64 lowercase hex characters")

    holdout_aliases = load_holdout_case_aliases()
    is_holdout = case_id.lower() in holdout_aliases
    return {
        "valid": True,
        "case_id": case_id,
        "state_id": state_id,
        "evaluation_stage": stage,
        "is_holdout_case": is_holdout,
        "long_term_promotion_allowed": not is_holdout,
        "evidence_count": len(refs),
    }


def _assert_safe_storage_path(path: Path) -> None:
    resolved = path.resolve()
    bridge_cache = default_bridge_cache_root().resolve()
    if resolved == bridge_cache or bridge_cache in resolved.parents:
        return
    edagent_resolved = DEFAULT_EDAGENT_ROOT.resolve()
    if resolved == edagent_resolved or edagent_resolved in resolved.parents:
        raise PermissionError(f"Refusing to write bridge state inside read-only EDAgent repo: {resolved}")


def create_short_term_memory(run_id: str, *, storage_dir: str | Path | None = None) -> ShortTermMemory:
    """Create a task-scoped EDA-PD-06 ShortTermMemory isolated under D:\\YT\\SRTP-EDA\\EDA-PD-Bridge\\.cache."""
    root = Path(storage_dir) if storage_dir is not None else (default_bridge_cache_root() / "short-term-memory")
    _assert_safe_storage_path(root)
    run_hash = hashlib.sha256(str(run_id).encode("utf-8")).hexdigest()[:24]
    return ShortTermMemory(root / run_hash)


def record_rework_from_check_result(
    task: dict[str, Any],
    *,
    stage: str,
    evidence_refs: list[dict[str, Any]],
    root_cause_summary: str,
    rework_actions: list[str],
    check_result: dict[str, Any],
    failure_category: str = "constraint_violation",
) -> dict[str, Any]:
    """Create a validated EDA-PD-06 FailureReworkRecord locking preserve_hard_constraints=True."""
    return build_failure_rework_record(
        task,
        stage=stage,
        evidence_refs=evidence_refs,
        root_cause_summary=root_cause_summary,
        rework_actions=rework_actions,
        check_result=check_result,
        failure_category=failure_category,
    )


def promote_to_long_term_store(
    candidate_entry: dict[str, Any],
    *,
    overlay_path: str | Path | None = None,
    audit_log_path: str | Path | None = None,
    short_term_reflection: dict[str, Any] | None = None,
    rework_record: dict[str, Any] | None = None,
    independent_spec: dict[str, Any] | None = None,
    independent_layout: dict[str, Any] | None = None,
    host_verified_metrics: dict[str, Any] | None = None,
    source_case_id: str | None = None,
    verify_local_evidence_files: bool = True,
) -> dict[str, Any]:
    """Run candidate through EDA-PD-06 LongTermReflexionStore 8-gate admission with full PD-07 holdout armor."""
    cache = default_bridge_cache_root() / "long-term-overlay"
    ov_path = Path(overlay_path) if overlay_path is not None else (cache / "bridge_overlay_kb.json")
    au_path = Path(audit_log_path) if audit_log_path is not None else (cache / "bridge_promotion_audit.jsonl")
    _assert_safe_storage_path(ov_path)
    _assert_safe_storage_path(au_path)

    holdout_ids = load_holdout_case_aliases()
    store = LongTermReflexionStore(
        overlay_path=ov_path,
        audit_log_path=au_path,
        holdout_case_ids=holdout_ids,
        verify_local_evidence_files=verify_local_evidence_files,
    )
    decision = store.attempt_promotion(
        candidate_entry,
        short_term_reflection=short_term_reflection,
        rework_record=rework_record,
        independent_spec=independent_spec,
        independent_layout=independent_layout,
        host_verified_metrics=host_verified_metrics,
        source_case_id=source_case_id,
    )
    return {
        "decision": decision,
        "overlay_path": str(ov_path),
        "audit_log_path": str(au_path),
        "overlay_entry_count": len(store.load_overlay_entries()),
        "holdout_aliases_armed": len(holdout_ids),
    }


__all__ = [
    "FeedbackContractError",
    "compute_task_scope",
    "create_short_term_memory",
    "load_holdout_case_aliases",
    "promote_to_long_term_store",
    "record_rework_from_check_result",
    "validate_feedback_payload",
]
