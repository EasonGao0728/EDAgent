"""Deterministic JSON-over-stdio CLI bridge invoked by Node.js ESM adapters.

Input  (stdin):  {"action": "<name>", "payload": {...}}
Output (stdout): {"ok": true, "result": ...} | {"ok": false, "error_type": "...", "error": "..."}
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

# Allow running both as `py -3 -B python/bridge_cli.py` and as `py -3 -B -m python.bridge_cli`
BRIDGE_ROOT = Path(__file__).resolve().parents[1]
if str(BRIDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(BRIDGE_ROOT))

from python.kb_bridge import (  # noqa: E402
    build_retriever,
    knowledge_for_dsh_host,
    retrieve,
    verify_kb_stage_parity,
)
from python.modelspec_bridge import (  # noqa: E402
    downgrade_to_algorithm_agent_spec,
    validate_and_check_modelspec,
    verify_toy_case_parity_with_edagent,
)
from python.paths import PD07_ROOT, PD08_ROOT  # noqa: E402
from python.reflexion_bridge import (  # noqa: E402
    load_holdout_case_aliases,
    promote_to_long_term_store,
    record_rework_from_check_result,
    validate_feedback_payload,
)


def handle_action(action: str, payload: dict[str, Any]) -> Any:
    if action == "health":
        _, meta = build_retriever(kb_mode=payload.get("kb_mode", "consolidated"))
        man7 = json.loads((PD07_ROOT / "data/holdout_freeze_manifest_v1.json").read_text(encoding="utf-8"))
        man8 = json.loads((PD08_ROOT / "data/midterm_asset_manifest_v1.json").read_text(encoding="utf-8"))
        return {
            "bridge_version": "1.0.0",
            "kb_mode": meta["kb_mode"],
            "admitted_entries": meta["admitted_count"],
            "pd07_freeze_bundle_sha256": man7["freeze_bundle_sha256"],
            "pd07_holdout_aliases_count": len(load_holdout_case_aliases()),
            "pd08_upstream_verified_files": man8["upstream_integrity_audit"]["total_verified_files"],
            "pd08_upstream_all_passed": man8["upstream_integrity_audit"]["all_checksum_manifests_passed"],
        }

    if action == "retrieve":
        return retrieve(
            folder=payload.get("folder"),
            state=payload["state"],
            query=payload["query"],
            version=payload.get("version"),
            stage=payload.get("stage"),
            pdk=payload.get("pdk"),
            macro_count=payload.get("macro_count"),
            kb_mode=payload.get("kb_mode", "consolidated"),
            extra_overlay_paths=payload.get("extra_overlay_paths"),
            persist_receipt=bool(payload.get("persist_receipt", True)),
        )

    if action == "dsh_host_knowledge":
        return knowledge_for_dsh_host(
            query=payload["query"],
            backend_version=payload.get("backend_version", "toy-geometry-v1"),
            case_id=payload.get("case_id"),
            stage=payload.get("stage"),
            pdk=payload.get("pdk"),
            kb_mode=payload.get("kb_mode", "consolidated"),
        )

    if action == "stage_parity":
        return verify_kb_stage_parity(
            tool_library_stages=payload["tool_library_stages"],
            kb_mode=payload.get("kb_mode", "consolidated"),
        )

    if action == "check_modelspec":
        return validate_and_check_modelspec(payload["spec"], payload["layout_state"])

    if action == "downgrade_modelspec":
        return downgrade_to_algorithm_agent_spec(
            payload["spec"],
            method=payload["method"],
            request=payload.get("request"),
            verify_with_edagent=bool(payload.get("verify_with_edagent", True)),
        )

    if action == "verify_toy_parity":
        return verify_toy_case_parity_with_edagent(
            payload["toy_case"],
            target_ids=payload.get("target_ids"),
            request=payload.get("request"),
        )

    if action == "validate_feedback":
        return validate_feedback_payload(payload["feedback"])

    if action == "build_rework":
        return record_rework_from_check_result(
            payload["task"],
            stage=payload["stage"],
            evidence_refs=payload["evidence_refs"],
            root_cause_summary=payload["root_cause_summary"],
            rework_actions=payload["rework_actions"],
            check_result=payload["check_result"],
            failure_category=payload.get("failure_category", "constraint_violation"),
        )

    if action == "promote_entry":
        return promote_to_long_term_store(
            payload["candidate_entry"],
            overlay_path=payload.get("overlay_path"),
            audit_log_path=payload.get("audit_log_path"),
            short_term_reflection=payload.get("short_term_reflection"),
            rework_record=payload.get("rework_record"),
            independent_spec=payload.get("independent_spec"),
            independent_layout=payload.get("independent_layout"),
            host_verified_metrics=payload.get("host_verified_metrics"),
            source_case_id=payload.get("source_case_id"),
            verify_local_evidence_files=bool(payload.get("verify_local_evidence_files", True)),
        )

    raise ValueError(f"Unknown bridge action: {action!r}")


def main() -> None:
    raw = sys.stdin.read()
    try:
        req = json.loads(raw)
        action = str(req["action"])
        payload = req.get("payload") or {}
        result = handle_action(action, payload)
        out = {"ok": True, "result": result}
    except Exception as exc:  # noqa: BLE001
        out = {"ok": False, "error_type": type(exc).__name__, "error": str(exc)}
    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
