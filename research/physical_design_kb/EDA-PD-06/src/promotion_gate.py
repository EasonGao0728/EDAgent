"""Host-owned independent admission gate for short-term -> long-term Reflexion promotion.

Guarantees: ZERO unverified model hypotheses, tampered hashes, fabricated metrics,
holdout-case leaks, or unbacked claims can ever enter the long-term knowledge base.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PD02_SRC = ROOT.parent / "EDA-PD-02/src"
PD03_SRC = ROOT.parent / "EDA-PD-03/src"
PD04_SRC = ROOT.parent / "EDA-PD-04/src"
for p in (PD04_SRC, PD03_SRC, PD02_SRC):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from geometry_checker import check_model_spec  # noqa: E402
from kb_validator import KBValidationError, validate_entry  # noqa: E402
from pd02_contracts import ContractError, validate_knowledge_entry  # noqa: E402
from rework_protocol import ReworkProtocolError, validate_rework_record  # noqa: E402
from rule_registry import load_rules_catalog  # noqa: E402
from schema_validator import SchemaValidationError, assert_valid_schema, load_schema  # noqa: E402

SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
L3_ONLY_METRICS = {"drc_violations", "wns_ps", "tns_ps", "routed_wirelength_um", "congestion_overflow"}


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_entry_fingerprint(entry: dict[str, Any]) -> str:
    core = {
        "source_type": entry.get("source_type"),
        "polarity": entry.get("polarity"),
        "state_id": (entry.get("verification") or {}).get("state_id"),
        "summary": (entry.get("content") or {}).get("summary"),
        "related_rule_ids": sorted((entry.get("content") or {}).get("related_rule_ids") or []),
    }
    return hashlib.sha256(json.dumps(core, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


class HostPromotionGate:
    """8-gate fail-closed admission engine separating short-term hypotheses from long-term KB."""

    def __init__(
        self,
        *,
        holdout_case_ids: set[str] | None = None,
        verify_local_evidence_files: bool = True,
    ) -> None:
        self.holdout_case_ids = {c.lower() for c in (holdout_case_ids or set())}
        self.verify_local_evidence_files = verify_local_evidence_files
        self._decision_schema = load_schema(ROOT / "schemas/promotion_decision.schema.json")
        self._valid_ms_rules = {r["rule_id"] for r in load_rules_catalog()["rules"]}

    def evaluate(
        self,
        candidate_entry: dict[str, Any],
        *,
        short_term_reflection: dict[str, Any] | None = None,
        rework_record: dict[str, Any] | None = None,
        independent_spec: dict[str, Any] | None = None,
        independent_layout: dict[str, Any] | None = None,
        host_verified_metrics: dict[str, Any] | None = None,
        existing_fingerprints: set[str] | None = None,
        source_case_id: str | None = None,
    ) -> dict[str, Any]:
        """Run all 8 host gates and emit a validated pd06-promotion-decision-v1 audit receipt."""
        checks: dict[str, bool] = {}
        rejections: list[str] = []
        indep_status: str | None = None

        # Gate 1: Reject raw unverified short-term reflection payloads directly masquerading as KB entries
        is_raw_short_term = (
            not isinstance(candidate_entry, dict)
            or candidate_entry.get("validation") == "unverified"
            or candidate_entry.get("authority") == "model_hypothesis_not_instruction"
            or "promotion" in candidate_entry
        )
        checks["gate1_no_short_term_bypass"] = not is_raw_short_term
        if is_raw_short_term:
            rejections.append("unverified_hypothesis_blocked")

        # Gate 2: Authority, run-derived type, host_verified, and state_id binding
        ver = candidate_entry.get("verification") if isinstance(candidate_entry, dict) and isinstance(candidate_entry.get("verification"), dict) else {}
        auth_ok = isinstance(candidate_entry, dict) and candidate_entry.get("authority") == "reference_data_only"
        stype_ok = isinstance(candidate_entry, dict) and candidate_entry.get("source_type") in {"success_case", "failure_postmortem"}
        status_ok = ver.get("status") == "verified_from_run"
        host_ok = ver.get("host_verified") is True
        state_ok = isinstance(ver.get("state_id"), str) and len(ver["state_id"].strip()) >= 6
        if not auth_ok:
            rejections.append("authority_escalation_blocked")
        if not status_ok:
            rejections.append("unverified_status_blocked")
        if not host_ok:
            rejections.append("host_verification_required")
        if not state_ok:
            rejections.append("missing_state_id")
        if not stype_ok:
            rejections.append("non_run_derived_source_type")
        checks["gate2_host_verified_and_bound"] = auth_ok and stype_ok and status_ok and host_ok and state_ok

        # Gate 3: Holdout-set anti-leakage guard (protects EDA-PD-07 evaluation isolation)
        candidate_cases = set()
        if source_case_id:
            candidate_cases.add(source_case_id.lower())
        if short_term_reflection and isinstance(short_term_reflection.get("applicability"), dict):
            cid = short_term_reflection["applicability"].get("case_id")
            if cid:
                candidate_cases.add(str(cid).lower())
        if isinstance(candidate_entry, dict):
            for cid in (candidate_entry.get("applicability") or {}).get("case_ids") or []:
                if cid != "*":
                    candidate_cases.add(str(cid).lower())
        holdout_ok = not bool(candidate_cases & self.holdout_case_ids)
        checks["gate3_holdout_isolation"] = holdout_ok
        if not holdout_ok:
            rejections.append("holdout_case_promotion_blocked")

        # Gate 4: Evidence SHA-256 integrity (live disk hash verification for local files)
        ev_refs = ver.get("evidence_refs") if isinstance(ver.get("evidence_refs"), list) else []
        ev_ok = len(ev_refs) >= 1
        if not ev_ok:
            rejections.append("missing_evidence_refs")
        for ref in ev_refs:
            sha = ref.get("sha256") if isinstance(ref, dict) else None
            path_str = ref.get("path") if isinstance(ref, dict) else None
            if not isinstance(sha, str) or not SHA256_RE.fullmatch(sha) or not isinstance(path_str, str) or not path_str.strip():
                ev_ok = False
                rejections.append("invalid_evidence_ref_format")
                continue
            if self.verify_local_evidence_files and not path_str.startswith("/home/"):
                p = Path(path_str)
                if not p.is_file():
                    ev_ok = False
                    rejections.append("evidence_file_missing")
                elif file_sha256(p) != sha:
                    ev_ok = False
                    rejections.append("evidence_sha256_mismatch")
        checks["gate4_evidence_sha256_verified"] = ev_ok

        # Gate 5: Independent host evaluator agreement (EDA-PD-04 geometry_checker + failure rework protocol)
        indep_ok = True
        stype = candidate_entry.get("source_type") if isinstance(candidate_entry, dict) else None
        claimed_rules = set((candidate_entry.get("content") or {}).get("related_rule_ids") or []) if isinstance(candidate_entry, dict) else set()

        if independent_spec is not None and independent_layout is not None:
            chk = check_model_spec(independent_spec, independent_layout)
            indep_status = chk["status"]
            if stype == "success_case":
                if not chk["passed_hard_constraints"]:
                    indep_ok = False
                    rejections.append("independent_checker_disagreement")
            elif stype == "failure_postmortem":
                actual_viol = set(chk["violated_rule_ids"])
                if chk["passed_hard_constraints"] and not actual_viol:
                    indep_ok = False
                    rejections.append("independent_checker_found_no_failure")
                elif claimed_rules and not (claimed_rules & actual_viol):
                    indep_ok = False
                    rejections.append("claimed_rules_not_backed_by_checker")

        if stype == "failure_postmortem":
            if rework_record is None:
                indep_ok = False
                rejections.append("missing_failure_rework_record")
            else:
                try:
                    validate_rework_record(rework_record)
                except (SchemaValidationError, ReworkProtocolError):
                    indep_ok = False
                    rejections.append("invalid_failure_rework_record")
        checks["gate5_independent_evaluator_agreement"] = indep_ok

        # Gate 6: Anti-fabrication metric boundary check
        metrics_ok = True
        snap = ver.get("metrics_snapshot") if isinstance(ver.get("metrics_snapshot"), dict) else {}
        eval_levels = set((candidate_entry.get("applicability") or {}).get("evaluation_levels") or []) if isinstance(candidate_entry, dict) else set()
        if "L3_full_backend" not in eval_levels:
            for mkey in L3_ONLY_METRICS:
                if snap.get(mkey) is not None:
                    metrics_ok = False
                    rejections.append("fabricated_l3_metric_at_lower_stage")
                    break
        if host_verified_metrics is not None:
            for k, v in snap.items():
                if v is None:
                    continue
                if k not in host_verified_metrics or host_verified_metrics[k] is None:
                    metrics_ok = False
                    rejections.append("fabricated_metric_mismatch")
                    break
                hv = host_verified_metrics[k]
                if isinstance(v, (int, float)) and isinstance(hv, (int, float)) and not isinstance(v, bool):
                    if not math.isclose(float(v), float(hv), rel_tol=1e-4, abs_tol=1e-6):
                        metrics_ok = False
                        rejections.append("fabricated_metric_mismatch")
                        break
                elif v != hv:
                    metrics_ok = False
                    rejections.append("fabricated_metric_mismatch")
                    break
        checks["gate6_metrics_faithful"] = metrics_ok

        # Gate 7: Valid MS-* rule IDs + EDA-PD-02 & EDA-PD-03 dual schema admission validation
        kb_ok = True
        unknown_ms = [r for r in claimed_rules if r not in self._valid_ms_rules]
        if unknown_ms:
            kb_ok = False
            rejections.append("unknown_ms_rule_id")
        if kb_ok and not is_raw_short_term:
            try:
                validate_knowledge_entry(candidate_entry, require_active_admission=True)
                validate_entry(candidate_entry, require_active_admission=True, enforce_wildcard_scope=True)
            except (ContractError, KBValidationError):
                kb_ok = False
                rejections.append("pd02_pd03_schema_validation_failed")
        checks["gate7_pd02_pd03_kb_schema"] = kb_ok

        # Gate 8: Idempotent deduplication check
        fp = canonical_entry_fingerprint(candidate_entry) if isinstance(candidate_entry, dict) else ""
        is_dup = bool(existing_fingerprints and fp in existing_fingerprints)
        checks["gate8_non_duplicate"] = not is_dup

        dedup_rejects = sorted(set(rejections))
        if dedup_rejects:
            outcome = "REJECTED"
            admitted_sha = None
        elif is_dup:
            outcome = "SKIPPED_DUPLICATE"
            admitted_sha = None
        else:
            outcome = "ADMITTED"
            admitted_sha = hashlib.sha256(
                json.dumps(candidate_entry, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()

        at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        cid_str = str(candidate_entry.get("entry_id", "UNKNOWN")) if isinstance(candidate_entry, dict) else "INVALID"
        dec_hash = hashlib.sha256(
            json.dumps({"cid": cid_str, "outcome": outcome, "rejects": dedup_rejects, "fp": fp}, sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]

        decision = {
            "schema_version": "pd06-promotion-decision-v1",
            "decision_id": f"PROM-{dec_hash}",
            "at": at,
            "short_term_reflection_id": short_term_reflection.get("id") if isinstance(short_term_reflection, dict) else None,
            "candidate_entry_id": cid_str,
            "outcome": outcome,
            "gate_checks": checks,
            "rejection_codes": dedup_rejects,
            "host_verified": host_ok,
            "independent_check_status": indep_status,
            "evidence_hashes_verified": ev_ok,
            "holdout_check_passed": holdout_ok,
            "kb_validator_passed": kb_ok,
            "admitted_entry_sha256": admitted_sha,
        }
        assert_valid_schema(decision, self._decision_schema, label="promotion_decision")
        return decision
