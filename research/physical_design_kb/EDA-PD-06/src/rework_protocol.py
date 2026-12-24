"""Failure diagnosis & non-relaxing rework protocol linked to EDA-PD-04 MS-* rules."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PD04_SRC = ROOT.parent / "EDA-PD-04/src"
if str(PD04_SRC) not in sys.path:
    sys.path.insert(0, str(PD04_SRC))

from rule_registry import CONFLICT_POLICY, load_rules_catalog  # noqa: E402
from schema_validator import assert_valid_schema, load_schema  # noqa: E402
from short_term_memory import compute_task_scope  # noqa: E402


class ReworkProtocolError(ValueError):
    """Raised when a failure rework record violates rule attribution or no-relaxation invariants."""


def _known_ms_rule_ids() -> set[str]:
    return {r["rule_id"] for r in load_rules_catalog()["rules"]}


def build_failure_rework_record(
    task: dict[str, Any],
    *,
    stage: str,
    evidence_refs: list[dict[str, Any]],
    root_cause_summary: str,
    rework_actions: list[str],
    check_result: dict[str, Any] | None = None,
    violated_rule_ids: list[str] | None = None,
    failure_category: str | None = None,
) -> dict[str, Any]:
    """Build and schema-validate a failure rework ticket from PD-04 check results and host evidence.

    Never relaxes hard constraints; spec conflicts are marked requires_human_contract_revision=True.
    """
    valid_rules = _known_ms_rule_ids()
    spec_conflicts: list[dict[str, Any]] = []
    if check_result is not None:
        rids = sorted(set(check_result.get("violated_rule_ids", [])) | set(violated_rule_ids or []))
        spec_conflicts = list(check_result.get("spec_conflicts", []))
        if failure_category is None:
            st = check_result.get("status")
            if st == "ABORT_SPEC_CONFLICT":
                failure_category = "spec_constraint_conflict"
            elif st == "REJECTED_UNSUPPORTED_METRIC":
                failure_category = "unsupported_metric_rejected"
            else:
                failure_category = "hard_constraint_violation"
    else:
        rids = sorted(set(violated_rule_ids or []))
        failure_category = failure_category or "drc_quality_hotspot"

    if not rids:
        raise ReworkProtocolError("failure rework record must pinpoint at least one MS-* rule_id")
    unknown = [r for r in rids if r not in valid_rules]
    if unknown:
        raise ReworkProtocolError(f"unknown MS-* rule_ids in failure rework record: {unknown}")

    contract = task.get("contract") or {}
    has_conflict = bool(spec_conflicts) or failure_category == "spec_constraint_conflict"
    key_material = json.dumps(
        {"run": task.get("run"), "state_id": task.get("state_id"), "rules": rids, "stage": stage},
        sort_keys=True,
    ).encode("utf-8")
    rework_id = "RWK-" + hashlib.sha256(key_material).hexdigest()[:12].upper()

    record: dict[str, Any] = {
        "schema_version": "pd06-failure-rework-v1",
        "rework_id": rework_id,
        "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "task_run": str(task.get("run", "")),
        "scope": compute_task_scope(task),
        "case_id": str(contract.get("case_id", "")),
        "state_id": str(task.get("state_id", "")),
        "backend_version": str(contract.get("backend_version", "")),
        "stage": stage,
        "failure_category": failure_category,
        "violated_rule_ids": rids,
        "spec_conflicts": spec_conflicts,
        "root_cause_summary": root_cause_summary.strip(),
        "evidence_refs": evidence_refs,
        "rework_plan": {
            "actions": [a.strip() for a in rework_actions if a and a.strip()],
            "preserve_hard_constraints": True,
            "conflict_policy": CONFLICT_POLICY,
            "target_rules": rids,
            "requires_human_contract_revision": has_conflict,
        },
        "status": "aborted_contract_conflict" if has_conflict else "open",
    }
    schema = load_schema(ROOT / "schemas/failure_rework_record.schema.json")
    assert_valid_schema(record, schema, label="failure_rework_record")
    return record


def validate_rework_record(record: dict[str, Any]) -> dict[str, Any]:
    """Validate an existing failure rework record fail-closed against schema and known MS-* rules."""
    schema = load_schema(ROOT / "schemas/failure_rework_record.schema.json")
    assert_valid_schema(record, schema, label="failure_rework_record")
    valid_rules = _known_ms_rule_ids()
    bad = [r for r in record["violated_rule_ids"] if r not in valid_rules]
    if bad:
        raise ReworkProtocolError(f"unknown MS-* rule_ids in rework record: {bad}")
    return record
