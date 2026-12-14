"""Strict Knowledge Base & Provenance Validator for EDA-PD-03.

Zero third-party dependencies (Python 3.10+ stdlib only).
Enforces every invariant of EDA-PD-02 `pd02-knowledge-entry-v1` PLUS:
  - Strict additionalProperties checking on every nested object
  - Explicit backend_version enforcement (wildcard '*' restricted to literature/expert_heuristic)
  - 100% source provenance & live LF-SHA-256 verification against source_registry.json
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

SOURCE_TYPES = {
    "literature",
    "backend_doc",
    "project_api",
    "expert_heuristic",
    "success_case",
    "failure_postmortem",
}
RUN_DERIVED_TYPES = {"success_case", "failure_postmortem"}
WILDCARD_ALLOWED_TYPES = {"literature", "expert_heuristic"}
POLARITIES = {"positive", "negative", "neutral_reference"}
PDKS = {"nangate45", "sky130", "asap7", "ics55", "toy", "pdk_agnostic"}
STAGES = {
    "input",
    "floorplan",
    "placement",
    "clock",
    "routing",
    "optimization",
    "verification",
    "diagnosis",
    "evolution",
}
EVAL_LEVELS = {
    "L0_toy_geometry",
    "L1_real_macro_legal",
    "L2_std_placement_proxy",
    "L3_full_backend",
}
VERIFICATION_STATUSES = {"reviewed", "verified_from_run", "unverified", "rejected", "retired"}
ACTIVE_ADMISSION_STATUSES = {"reviewed", "verified_from_run"}
EVIDENCE_KINDS = {"stage_receipt", "acceptance", "profile", "roundtrip", "doc_snapshot", "log"}

ENTRY_ID_RE = re.compile(r"^KB-[A-Z]{2,6}-[0-9]{3,5}$")
RULE_ID_RE = re.compile(r"^MS-[A-Z0-9_]+$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

ALLOWED_TOP_KEYS = {
    "schema_version",
    "entry_id",
    "title",
    "source_type",
    "polarity",
    "authority",
    "source",
    "applicability",
    "preconditions",
    "content",
    "verification",
    "tags",
    "aliases",
}
ALLOWED_SOURCE_KEYS = {"source_ref", "section_or_page", "content_version", "citation"}
ALLOWED_APP_KEYS = {"pdks", "stages", "backend_versions", "case_ids", "macro_scale", "evaluation_levels"}
ALLOWED_CONTENT_KEYS = {
    "summary",
    "recommendation",
    "rationale",
    "parameter_hints",
    "related_rule_ids",
    "limitations",
}
ALLOWED_VER_KEYS = {
    "status",
    "host_verified",
    "state_id",
    "evidence_refs",
    "metrics_snapshot",
    "reviewed_at",
    "reviewed_by",
}
ALLOWED_EV_KEYS = {"path", "sha256", "kind"}


class KBValidationError(ValueError):
    """Raised when a knowledge entry violates pd02-knowledge-entry-v1 or admission gates."""


def _req_str(obj: dict[str, Any], key: str, min_len: int = 1, max_len: int | None = None) -> str:
    val = obj.get(key)
    if not isinstance(val, str) or len(val.strip()) < min_len:
        raise KBValidationError(f"missing or short string field '{key}' (min_len={min_len})")
    if max_len is not None and len(val) > max_len:
        raise KBValidationError(f"field '{key}' exceeds max length {max_len} (got {len(val)})")
    return val


def _check_extra_keys(obj: dict[str, Any], allowed: set[str], ctx: str) -> None:
    extra = set(obj.keys()) - allowed
    if extra:
        raise KBValidationError(f"unexpected keys in {ctx}: {sorted(extra)}")


def validate_entry(
    entry: dict[str, Any],
    *,
    require_active_admission: bool = True,
    enforce_wildcard_scope: bool = True,
) -> dict[str, Any]:
    """Validate one knowledge entry against pd02-knowledge-entry-v1 and admission gates."""
    if not isinstance(entry, dict):
        raise KBValidationError("entry must be a JSON object")
    _check_extra_keys(entry, ALLOWED_TOP_KEYS, "entry")

    if entry.get("schema_version") != "pd02-knowledge-entry-v1":
        raise KBValidationError("schema_version must be 'pd02-knowledge-entry-v1'")

    eid = _req_str(entry, "entry_id")
    if not ENTRY_ID_RE.fullmatch(eid):
        raise KBValidationError(f"invalid entry_id format: {eid}")
    _req_str(entry, "title", min_len=4, max_len=160)

    stype = entry.get("source_type")
    if stype not in SOURCE_TYPES:
        raise KBValidationError(f"invalid source_type: {stype}")
    if entry.get("polarity") not in POLARITIES:
        raise KBValidationError(f"invalid polarity: {entry.get('polarity')}")
    if entry.get("authority") != "reference_data_only":
        raise KBValidationError("authority violation: must be 'reference_data_only'")

    # Source provenance
    src = entry.get("source")
    if not isinstance(src, dict):
        raise KBValidationError("source must be an object")
    _check_extra_keys(src, ALLOWED_SOURCE_KEYS, f"{eid}.source")
    _req_str(src, "source_ref", min_len=2)
    _req_str(src, "section_or_page", min_len=1)
    _req_str(src, "content_version", min_len=6)
    if "citation" in src and src["citation"] is not None and not isinstance(src["citation"], str):
        raise KBValidationError(f"{eid}.source.citation must be string or null")

    # Applicability
    app = entry.get("applicability")
    if not isinstance(app, dict):
        raise KBValidationError("applicability must be an object")
    _check_extra_keys(app, ALLOWED_APP_KEYS, f"{eid}.applicability")
    if not isinstance(app.get("pdks"), list) or not app["pdks"] or not set(app["pdks"]) <= PDKS:
        raise KBValidationError(f"invalid applicability.pdks: {app.get('pdks')}")
    if not isinstance(app.get("stages"), list) or not app["stages"] or not set(app["stages"]) <= STAGES:
        raise KBValidationError(f"invalid applicability.stages: {app.get('stages')}")
    bvs = app.get("backend_versions")
    if not isinstance(bvs, list) or not bvs or any(not isinstance(x, str) or not x.strip() for x in bvs):
        raise KBValidationError("applicability.backend_versions must be a non-empty string list")
    if enforce_wildcard_scope and "*" in bvs and stype not in WILDCARD_ALLOWED_TYPES:
        raise KBValidationError(
            f"{eid}: wildcard backend_version '*' is only allowed for {sorted(WILDCARD_ALLOWED_TYPES)}, not '{stype}'"
        )
    if not isinstance(app.get("evaluation_levels"), list) or not app["evaluation_levels"] or not set(app["evaluation_levels"]) <= EVAL_LEVELS:
        raise KBValidationError(f"invalid applicability.evaluation_levels: {app.get('evaluation_levels')}")
    ms = app.get("macro_scale")
    if not isinstance(ms, dict) or set(ms.keys()) != {"min_macros", "max_macros"}:
        raise KBValidationError("applicability.macro_scale must have exact keys min_macros, max_macros")
    if isinstance(ms["min_macros"], bool) or not isinstance(ms["min_macros"], int) or ms["min_macros"] < 0:
        raise KBValidationError("macro_scale.min_macros must be non-negative int")
    max_m = ms["max_macros"]
    if max_m is not None and (isinstance(max_m, bool) or not isinstance(max_m, int) or max_m < ms["min_macros"]):
        raise KBValidationError("macro_scale.max_macros must be null or int >= min_macros")

    # Preconditions & Content
    pre = entry.get("preconditions")
    if not isinstance(pre, list) or not pre or any(not isinstance(x, str) or len(x.strip()) < 2 for x in pre):
        raise KBValidationError("preconditions must be non-empty list of strings")

    content = entry.get("content")
    if not isinstance(content, dict):
        raise KBValidationError("content must be an object")
    _check_extra_keys(content, ALLOWED_CONTENT_KEYS, f"{eid}.content")
    _req_str(content, "summary", min_len=10, max_len=240)
    _req_str(content, "recommendation", min_len=5, max_len=1200)
    _req_str(content, "rationale", min_len=5, max_len=1200)
    lims = content.get("limitations")
    if not isinstance(lims, list) or not lims or any(not isinstance(x, str) or len(x.strip()) < 2 for x in lims):
        raise KBValidationError("content.limitations must be non-empty list of strings")
    for rid in content.get("related_rule_ids", []):
        if not isinstance(rid, str) or not RULE_ID_RE.fullmatch(rid):
            raise KBValidationError(f"invalid related_rule_id: {rid}")

    # Verification & Evidence-Gated Admission
    ver = entry.get("verification")
    if not isinstance(ver, dict):
        raise KBValidationError("verification must be an object")
    _check_extra_keys(ver, ALLOWED_VER_KEYS, f"{eid}.verification")
    vstat = ver.get("status")
    if vstat not in VERIFICATION_STATUSES:
        raise KBValidationError(f"invalid verification.status: {vstat}")
    if not isinstance(ver.get("host_verified"), bool):
        raise KBValidationError("verification.host_verified must be boolean")

    ev_refs = ver.get("evidence_refs")
    if not isinstance(ev_refs, list):
        raise KBValidationError("verification.evidence_refs must be a list")
    for ref in ev_refs:
        if not isinstance(ref, dict):
            raise KBValidationError(f"invalid evidence_ref in {eid}")
        _check_extra_keys(ref, ALLOWED_EV_KEYS, f"{eid}.verification.evidence_refs[]")
        if not ref.get("path") or not SHA256_RE.fullmatch(str(ref.get("sha256", ""))):
            raise KBValidationError(f"invalid evidence_ref sha256/path in {eid}")
        if ref.get("kind") not in EVIDENCE_KINDS:
            raise KBValidationError(f"invalid evidence_ref kind in {eid}: {ref.get('kind')}")

    if require_active_admission:
        if vstat not in ACTIVE_ADMISSION_STATUSES:
            raise KBValidationError(f"admission blocked: verification.status='{vstat}'")
        if not ver.get("reviewed_at") or not DATE_RE.fullmatch(str(ver["reviewed_at"])):
            raise KBValidationError("admission blocked: reviewed_at YYYY-MM-DD required")
        if not ver.get("reviewed_by") or not isinstance(ver["reviewed_by"], str):
            raise KBValidationError("admission blocked: reviewed_by required")
        if stype in RUN_DERIVED_TYPES:
            if not ver["host_verified"]:
                raise KBValidationError(f"admission blocked: {stype} requires host_verified=True")
            if vstat != "verified_from_run":
                raise KBValidationError(f"admission blocked: {stype} requires status='verified_from_run'")
            if not ver.get("state_id") or not ev_refs:
                raise KBValidationError(f"admission blocked: {eid} requires state_id and >=1 evidence_ref")

    tags = entry.get("tags")
    if not isinstance(tags, list) or not tags or any(not isinstance(t, str) or not t.strip() for t in tags):
        raise KBValidationError("tags must be a non-empty list of strings")

    return entry


def lf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def verify_source_traceability(
    entries: list[dict[str, Any]],
    source_registry: dict[str, Any],
    *,
    check_local_files: bool = True,
) -> dict[str, Any]:
    """Verify 100% of knowledge entries trace cleanly to source_registry and (where local) live SHA-256."""
    sources = source_registry.get("sources", {})
    checked = 0
    traceable = 0
    local_hash_checked = 0
    local_hash_matched = 0
    failures: list[dict[str, str]] = []

    for e in entries:
        checked += 1
        eid = e["entry_id"]
        src = e["source"]
        sref = src["source_ref"]
        if sref not in sources:
            failures.append({"entry_id": eid, "reason": f"source_ref not registered: {sref}"})
            continue
        reg = sources[sref]
        origin = reg.get("origin_kind")
        ok = True

        if origin in {"edagent_repo_file", "project_design_doc", "local_workspace_artifact"}:
            if check_local_files:
                local_hash_checked += 1
                lp = Path(reg["local_path"])
                if not lp.is_file():
                    ok = False
                    failures.append({"entry_id": eid, "reason": f"local file missing: {lp}"})
                else:
                    live_sha = lf_sha256(lp)
                    if live_sha != reg["verified_lf_sha256"]:
                        ok = False
                        failures.append({"entry_id": eid, "reason": f"local file hash drift for {sref}"})
                    else:
                        local_hash_matched += 1
        elif origin == "server_verified_receipt_via_pd01":
            ev_shas = [r["sha256"] for r in e["verification"]["evidence_refs"]]
            if reg.get("verified_evidence_sha256") not in ev_shas:
                ok = False
                failures.append({"entry_id": eid, "reason": f"server receipt sha256 mismatch for {sref}"})
        elif origin == "academic_publication":
            if not src.get("citation") or not reg.get("citation"):
                ok = False
                failures.append({"entry_id": eid, "reason": f"academic publication missing citation: {sref}"})
        else:
            ok = False
            failures.append({"entry_id": eid, "reason": f"unknown origin_kind: {origin}"})

        if ok:
            traceable += 1

    return {
        "entries_checked": checked,
        "entries_traceable": traceable,
        "traceability_rate": round(traceable / checked, 4) if checked else 0.0,
        "local_hash_checked": local_hash_checked,
        "local_hash_matched": local_hash_matched,
        "failures": failures,
    }


def audit_knowledge_base(
    kb_path: Path,
    registry_path: Path,
    *,
    check_local_files: bool = True,
) -> dict[str, Any]:
    """Run full schema, uniqueness, coverage, and provenance audit on knowledge_base_v1.json."""
    entries = json.loads(kb_path.read_text(encoding="utf-8"))
    registry = json.loads(registry_path.read_text(encoding="utf-8"))

    seen_ids: set[str] = set()
    schema_errors: list[dict[str, str]] = []
    for idx, entry in enumerate(entries):
        eid = entry.get("entry_id", f"INDEX-{idx}")
        if eid in seen_ids:
            schema_errors.append({"entry_id": eid, "error": "duplicate entry_id"})
        seen_ids.add(eid)
        try:
            validate_entry(entry, require_active_admission=True, enforce_wildcard_scope=True)
        except KBValidationError as exc:
            schema_errors.append({"entry_id": eid, "error": str(exc)})

    trace = verify_source_traceability(entries, registry, check_local_files=check_local_files)
    by_source_type = Counter(e["source_type"] for e in entries)
    by_polarity = Counter(e["polarity"] for e in entries)
    by_stage = Counter(st for e in entries for st in e["applicability"]["stages"])
    by_pdk = Counter(p for e in entries for p in e["applicability"]["pdks"])
    by_eval = Counter(lv for e in entries for lv in e["applicability"]["evaluation_levels"])
    max_summary_len = max((len(e["content"]["summary"]) for e in entries), default=0)

    return {
        "total_entries": len(entries),
        "schema_valid_count": len(entries) - len(schema_errors),
        "schema_errors": schema_errors,
        "max_summary_len": max_summary_len,
        "compaction_240_safe": max_summary_len <= 240,
        "coverage": {
            "source_types": dict(sorted(by_source_type.items())),
            "polarities": dict(sorted(by_polarity.items())),
            "stages": dict(sorted(by_stage.items())),
            "pdks": dict(sorted(by_pdk.items())),
            "evaluation_levels": dict(sorted(by_eval.items())),
        },
        "traceability": trace,
        "passed": (
            len(entries) >= 40
            and not schema_errors
            and trace["traceability_rate"] == 1.0
            and len(by_source_type) == 6
            and len(by_stage) == 9
            and max_summary_len <= 240
        ),
    }
