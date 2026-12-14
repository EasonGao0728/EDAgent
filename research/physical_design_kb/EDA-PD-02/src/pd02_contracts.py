"""Deterministic contract validators & reference retrieval/ModelSpec bridge for EDA-PD-02 v1.

Zero third-party dependencies (Python 3.10+ stdlib only) so it runs identically on Windows
and the Linux office server. Directly compatible with:
  - macro_agent/knowledge.py (retrieve response shape)
  - dsh/context-manager.mjs (retrieved_knowledge compaction keys)
  - dsh/tool-library.mjs (stage taxonomy)
  - dsh/decision-context.mjs (Short-term -> Long-term promotion gate)
  - macro_agent/algorithm_agent.py (model_spec_v1 bridge & CONSTRAINTS)
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

# ---- Vocabularies synchronized with EDAgent repo ----
SOURCE_TYPES = {
    "literature",
    "backend_doc",
    "project_api",
    "expert_heuristic",
    "success_case",
    "failure_postmortem",
}
RUN_DERIVED_TYPES = {"success_case", "failure_postmortem"}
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

# Legacy algorithm_agent.py CONSTRAINTS (7) + extended floorplan physical rules
LEGACY_CONSTRAINTS = [
    "core_boundary",
    "grid",
    "fixed_macros",
    "non_overlap",
    "min_spacing",
    "blockages",
    "target_scope",
]
ALL_CONSTRAINT_KINDS = set(LEGACY_CONSTRAINTS) | {
    "macro_halo",
    "channel_width",
    "boundary_affinity_ratio",
    "macro_area_ratio_cap",
    "core_utilization_range",
    "aspect_ratio_target",
    "pin_access_keepout",
}

SUPPORTED_METRICS_BY_STAGE = {
    "L0_toy_geometry": {"weighted_macro_center_hpwl", "mean_boundary_distance_um", "boundary_coverage_ratio"},
    "L1_real_macro_legal": {"weighted_macro_center_hpwl", "pin_based_hpwl_um", "mean_boundary_distance_um", "boundary_coverage_ratio"},
    "L2_std_placement_proxy": {"pin_based_hpwl_um", "mean_boundary_distance_um", "boundary_coverage_ratio"},
    "L3_full_backend": {"pin_based_hpwl_um", "mean_boundary_distance_um", "boundary_coverage_ratio"},
}

BILINGUAL_ALIASES = {
    "网表": "netlist",
    "布局": "placement",
    "宏布局": "macro_placement",
    "回读": "readback",
    "导出": "def",
    "合法": "validation",
    "约束": "constraints",
    "轨道": "tracks",
    "质量": "quality",
    "修复": "repair",
    "短路": "short",
    "金属短路": "metal_short",
    "宏占比": "macro_area_ratio",
    "扩核": "floorplan_adaptation",
    "靠边": "boundary_affinity",
    "宏靠四周": "boundary_affinity",
    "通道": "channel_width",
    "间距": "macro_halo",
    "利用率": "utilization",
    "长宽比": "aspect_ratio",
    "阻塞": "blockages",
    "哨兵": "sentinel",
    "固定宏": "fixed_macros",
    "基线": "baseline",
}

ENTRY_ID_RE = re.compile(r"^KB-[A-Z]{2,6}-[0-9]{3,5}$")
RULE_ID_RE = re.compile(r"^MS-[A-Z0-9_]+$")
MSPEC_ID_RE = re.compile(r"^MSPEC-[A-Za-z0-9_-]{4,48}$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


class ContractError(ValueError):
    """Raised when a payload violates PD02 contract invariants."""


def _req_nonempty_str(obj: dict, key: str, max_len: int | None = None) -> str:
    val = obj.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ContractError(f"missing or empty string field: {key}")
    if max_len is not None and len(val) > max_len:
        raise ContractError(f"field '{key}' exceeds max length {max_len} (got {len(val)})")
    return val


def validate_knowledge_entry(entry: dict, *, require_active_admission: bool = True) -> dict:
    """Validate a pd02-knowledge-entry-v1 object and enforce long-term admission gate."""
    if not isinstance(entry, dict):
        raise ContractError("entry must be a JSON object")
    if entry.get("schema_version") != "pd02-knowledge-entry-v1":
        raise ContractError("schema_version must be 'pd02-knowledge-entry-v1'")

    eid = _req_nonempty_str(entry, "entry_id")
    if not ENTRY_ID_RE.fullmatch(eid):
        raise ContractError(f"invalid entry_id format: {eid}")
    _req_nonempty_str(entry, "title", max_len=160)

    stype = entry.get("source_type")
    if stype not in SOURCE_TYPES:
        raise ContractError(f"invalid source_type: {stype}")
    if entry.get("polarity") not in POLARITIES:
        raise ContractError(f"invalid polarity: {entry.get('polarity')}")
    if entry.get("authority") != "reference_data_only":
        raise ContractError("authority violation: must be 'reference_data_only'")

    # Source provenance
    src = entry.get("source")
    if not isinstance(src, dict):
        raise ContractError("source must be an object")
    _req_nonempty_str(src, "source_ref")
    _req_nonempty_str(src, "section_or_page")
    cv = _req_nonempty_str(src, "content_version")
    if len(cv) < 6:
        raise ContractError("source.content_version must be >= 6 chars")

    # Applicability
    app = entry.get("applicability")
    if not isinstance(app, dict):
        raise ContractError("applicability must be an object")
    if not app.get("pdks") or not set(app["pdks"]) <= PDKS:
        raise ContractError(f"invalid applicability.pdks: {app.get('pdks')}")
    if not app.get("stages") or not set(app["stages"]) <= STAGES:
        raise ContractError(f"invalid applicability.stages: {app.get('stages')}")
    bvs = app.get("backend_versions")
    if not isinstance(bvs, list) or not bvs or any(not isinstance(x, str) or not x for x in bvs):
        raise ContractError("applicability.backend_versions must be a non-empty string list")
    if not app.get("evaluation_levels") or not set(app["evaluation_levels"]) <= EVAL_LEVELS:
        raise ContractError(f"invalid applicability.evaluation_levels: {app.get('evaluation_levels')}")
    ms = app.get("macro_scale")
    if not isinstance(ms, dict) or not isinstance(ms.get("min_macros"), int) or ms["min_macros"] < 0:
        raise ContractError("applicability.macro_scale.min_macros must be non-negative int")
    max_m = ms.get("max_macros")
    if max_m is not None and (not isinstance(max_m, int) or max_m < ms["min_macros"]):
        raise ContractError("applicability.macro_scale.max_macros must be null or >= min_macros")

    # Preconditions & Content
    pre = entry.get("preconditions")
    if not isinstance(pre, list) or not pre or any(not isinstance(x, str) or len(x.strip()) < 2 for x in pre):
        raise ContractError("preconditions must be a non-empty list of strings")

    content = entry.get("content")
    if not isinstance(content, dict):
        raise ContractError("content must be an object")
    _req_nonempty_str(content, "summary", max_len=240)
    _req_nonempty_str(content, "recommendation", max_len=1200)
    _req_nonempty_str(content, "rationale", max_len=1200)
    lims = content.get("limitations")
    if not isinstance(lims, list) or not lims:
        raise ContractError("content.limitations must be a non-empty list")
    for rid in content.get("related_rule_ids", []):
        if not isinstance(rid, str) or not RULE_ID_RE.fullmatch(rid):
            raise ContractError(f"invalid related_rule_id: {rid}")

    # Verification & Evidence-Gated Admission
    ver = entry.get("verification")
    if not isinstance(ver, dict):
        raise ContractError("verification must be an object")
    vstat = ver.get("status")
    if vstat not in VERIFICATION_STATUSES:
        raise ContractError(f"invalid verification.status: {vstat}")
    if not isinstance(ver.get("host_verified"), bool):
        raise ContractError("verification.host_verified must be boolean")

    ev_refs = ver.get("evidence_refs")
    if not isinstance(ev_refs, list):
        raise ContractError("verification.evidence_refs must be a list")
    for ref in ev_refs:
        if not isinstance(ref, dict) or not ref.get("path") or not SHA256_RE.fullmatch(str(ref.get("sha256", ""))):
            raise ContractError(f"invalid evidence_ref in {eid}: must have path and 64-hex sha256")

    if require_active_admission:
        if vstat not in ACTIVE_ADMISSION_STATUSES:
            raise ContractError(f"admission blocked: verification.status='{vstat}' (unverified/rejected/retired cannot enter active KB)")
        if not ver.get("reviewed_at") or not DATE_RE.fullmatch(str(ver["reviewed_at"])):
            raise ContractError("admission blocked: valid reviewed_at (YYYY-MM-DD) required")
        if not ver.get("reviewed_by"):
            raise ContractError("admission blocked: reviewed_by required")
        if stype in RUN_DERIVED_TYPES:
            if not ver["host_verified"]:
                raise ContractError(f"admission blocked: source_type='{stype}' requires host_verified=True")
            if vstat != "verified_from_run":
                raise ContractError(f"admission blocked: source_type='{stype}' requires verification.status='verified_from_run'")
            if not ver.get("state_id") or not ev_refs:
                raise ContractError(f"admission blocked: run-derived entry '{eid}' requires state_id and >=1 evidence_ref")

    tags = entry.get("tags")
    if not isinstance(tags, list) or not tags:
        raise ContractError("tags must be a non-empty list")

    return entry


def _tokenize(text: str) -> set[str]:
    expanded = text
    for cn, en in BILINGUAL_ALIASES.items():
        if cn in expanded:
            expanded += " " + en + " "
    # Extract ASCII identifiers and Chinese tokens (2+ chars or individual CJK fallback)
    ascii_toks = set(re.findall(r"[a-z0-9_]+", expanded.lower()))
    cjk_seqs = re.findall(r"[\u4e00-\u9fff]{2,}", expanded)
    cjk_bigrams = set()
    for seq in cjk_seqs:
        cjk_bigrams.add(seq)
        for i in range(len(seq) - 1):
            cjk_bigrams.add(seq[i : i + 2])
    return ascii_toks | cjk_bigrams


def retrieve_knowledge(entries: list[dict], request: dict) -> dict:
    """Reference deterministic retriever implementing pd02-retrieval-api-v1.
    Preserves compatibility with macro_agent/knowledge.py and dsh/context-manager.mjs.
    """
    if not isinstance(request, dict) or request.get("schema_version") != "pd02-retrieval-request-v1":
        raise ContractError("invalid retrieval request schema_version")
    query = request.get("query", "")
    bv = request.get("backend_version", "")
    state_id = request.get("state_id", "")
    if not isinstance(query, str) or not query.strip() or len(query) > 1200 or not bv or not state_id:
        return {
            "schema_version": "pd02-retrieval-response-v1",
            "query": str(query),
            "status": "invalid_query",
            "no_match_reason": "query, backend_version, and state_id are required",
            "authority": "reference_data_only",
            "backend_version": str(bv),
            "state_id": str(state_id),
            "hits": [],
            "total_matches": 0,
            "truncated": False,
            "excluded": [],
            "evidence_ref": None,
        }

    flt = request.get("filters") or {}
    top_k = int(request.get("top_k", 3))
    min_score = float(request.get("min_score", 0.2))
    q_tokens = _tokenize(query)

    hits = []
    excluded = []
    version_blocked_count = 0
    scope_eligible_count = 0

    for entry in entries:
        eid = entry.get("entry_id", "UNKNOWN")
        sref = entry.get("source", {}).get("source_ref", "unknown")
        # 1. Admission gate check
        try:
            validate_knowledge_entry(entry, require_active_admission=True)
        except ContractError:
            excluded.append({"entry_id": eid, "source_ref": sref, "reason": "unverified_entry_blocked"})
            continue

        app = entry["applicability"]
        # 2. Metadata filters (PDK / stage / case / macro_scale)
        pdk = flt.get("pdk")
        if pdk and pdk not in app["pdks"] and "pdk_agnostic" not in app["pdks"]:
            excluded.append({"entry_id": eid, "source_ref": sref, "reason": "pdk_mismatch"})
            continue
        stage = flt.get("stage")
        if stage and stage not in app["stages"]:
            excluded.append({"entry_id": eid, "source_ref": sref, "reason": "stage_mismatch"})
            continue
        case_id = flt.get("case_id")
        entry_cases = app.get("case_ids") or ["*"]
        include_cross = flt.get("include_cross_case", True)
        if case_id:
            if include_cross:
                if case_id not in entry_cases and "*" not in entry_cases:
                    excluded.append({"entry_id": eid, "source_ref": sref, "reason": "case_scope_mismatch"})
                    continue
            else:
                if case_id not in entry_cases:
                    excluded.append({"entry_id": eid, "source_ref": sref, "reason": "case_scope_mismatch"})
                    continue
        mc = flt.get("macro_count")
        if mc is not None:
            lo, hi = app["macro_scale"]["min_macros"], app["macro_scale"]["max_macros"]
            if mc < lo or (hi is not None and mc > hi):
                excluded.append({"entry_id": eid, "source_ref": sref, "reason": "macro_scale_out_of_range"})
                continue

        # 3. Backend version compatibility check
        if bv not in app["backend_versions"] and "*" not in app["backend_versions"]:
            version_blocked_count += 1
            excluded.append({"entry_id": eid, "source_ref": sref, "reason": "document_backend_incompatible"})
            continue

        scope_eligible_count += 1

        # 4. Deterministic keyword + alias scoring
        doc_blob = " ".join([
            entry["title"],
            entry["content"]["summary"],
            entry["content"]["recommendation"],
            " ".join(entry.get("tags", [])),
            " ".join(entry.get("aliases", [])),
        ])
        d_tokens = _tokenize(doc_blob)
        matched = sorted(q_tokens & d_tokens)
        score = round(len(matched) / len(q_tokens), 4) if q_tokens else 0.0
        if score < min_score:
            excluded.append({"entry_id": eid, "source_ref": sref, "reason": "below_score_threshold"})
            continue

        full_text = f"{entry['content']['summary']} 建议：{entry['content']['recommendation']}"
        hits.append({
            "chunk_id": f"{eid}:{entry['source']['content_version'][:12]}",
            "entry_id": eid,
            "title": entry["title"],
            "source_ref": sref,
            "section_or_page": entry["source"]["section_or_page"],
            "content_version": entry["source"]["content_version"],
            "backend_version": bv,
            "applicable_backend_versions": app["backend_versions"],
            "reviewed_at": entry["verification"]["reviewed_at"],
            "source_type": entry["source_type"],
            "polarity": entry["polarity"],
            "verification_status": entry["verification"]["status"],
            "matched_terms": matched,
            "score": score,
            "text": full_text,
            "related_rule_ids": entry["content"].get("related_rule_ids", []),
        })

    hits.sort(key=lambda h: (-h["score"], h["entry_id"]))
    total = len(hits)

    if hits:
        status = "matched"
        reason = None
    elif scope_eligible_count == 0 and version_blocked_count > 0:
        status = "incompatible_version"
        reason = f"All {version_blocked_count} scope-matching entries are incompatible with backend_version='{bv}'"
    else:
        status = "no_match"
        reason = "No verified knowledge entry met metadata filters and score threshold"

    resp = {
        "schema_version": "pd02-retrieval-response-v1",
        "query": query,
        "status": status,
        "no_match_reason": reason,
        "authority": "reference_data_only",
        "backend_version": bv,
        "state_id": state_id,
        "hits": hits[:top_k],
        "total_matches": total,
        "truncated": total > top_k,
        "excluded": excluded,
        "evidence_ref": None,
    }
    resp_hash = hashlib.sha256(json.dumps(resp, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    resp["evidence_ref"] = f"retrieval/{resp_hash}.json"
    return resp


def project_for_context_manager(response: dict) -> dict:
    """Verify exact projection expected by dsh/context-manager.mjs lines 84-88."""
    return {
        "query": response["query"],
        "status": response["status"],
        "evidence_ref": response["evidence_ref"],
        "hits": [
            {
                "chunk_id": h["chunk_id"],
                "source_ref": h["source_ref"],
                "section_or_page": h["section_or_page"],
                "excerpt": h["text"][:240],
            }
            for h in response["hits"]
        ],
    }


def validate_model_spec(spec: dict) -> dict:
    """Validate pd02-modelspec-v1, failing closed on unsupported_metric, variable conflict,
    or unnormalized mixed-unit addition.
    """
    if not isinstance(spec, dict) or spec.get("schema_version") != "pd02-modelspec-v1":
        raise ContractError("schema_version must be 'pd02-modelspec-v1'")
    mid = _req_nonempty_str(spec, "model_spec_id")
    if not MSPEC_ID_RE.fullmatch(mid):
        raise ContractError(f"invalid model_spec_id: {mid}")
    _req_nonempty_str(spec, "request_id")
    _req_nonempty_str(spec, "base_state_id")

    stage = spec.get("evaluation_stage")
    if stage not in EVAL_LEVELS:
        raise ContractError(f"invalid evaluation_stage: {stage}")
    if spec.get("conflict_policy") != "report_and_abort_never_relax_hard_constraints":
        raise ContractError("conflict_policy must forbid silent constraint relaxation")

    # Units
    units = spec.get("units")
    if not isinstance(units, dict) or units.get("distance_unit") not in {"um", "dbu", "grid_unit"}:
        raise ContractError("invalid units.distance_unit")
    if stage != "L0_toy_geometry" and (not isinstance(units.get("dbu_per_micron"), int) or units["dbu_per_micron"] < 1):
        raise ContractError("real physical stages (L1-L3) require positive integer units.dbu_per_micron")

    # Variables & disjointness check
    v = spec.get("variables")
    if not isinstance(v, dict):
        raise ContractError("variables must be an object")
    mov = v.get("movable_macro_ids")
    fix = v.get("fixed_macro_ids")
    if not isinstance(mov, list) or not mov or len(set(mov)) != len(mov):
        raise ContractError("variables.movable_macro_ids must be a non-empty list of distinct IDs")
    if not isinstance(fix, list) or len(set(fix)) != len(fix):
        raise ContractError("variables.fixed_macro_ids must be a list of distinct IDs")
    overlap = set(mov) & set(fix)
    if overlap:
        raise ContractError(f"constraint conflict: movable_macro_ids and fixed_macro_ids overlap: {sorted(overlap)}")

    # Objective & unsupported_metric fail-closed check
    obj = spec.get("objective")
    if not isinstance(obj, dict):
        raise ContractError("objective must be an object")
    pm = obj.get("primary_metric")
    supported = SUPPORTED_METRICS_BY_STAGE[stage]
    if pm not in supported:
        raise ContractError(f"unsupported_metric: '{pm}' is not supported at evaluation_stage='{stage}' (supported={sorted(supported)})")

    mode = obj.get("combination_mode")
    sec = obj.get("secondary_terms", [])
    if mode == "single" and sec:
        raise ContractError("combination_mode='single' cannot contain secondary_terms")
    for term in sec:
        if term.get("metric") not in supported:
            raise ContractError(f"unsupported_metric: secondary term '{term.get('metric')}' unsupported at '{stage}'")
        if mode == "weighted_normalized":
            if term.get("weight") is None or not term.get("normalization_ref"):
                raise ContractError("weighted_normalized requires explicit weight and normalization_ref to prevent mixed-unit addition")
        if mode == "epsilon_constraint" and term.get("epsilon_bound") is None:
            raise ContractError("epsilon_constraint requires explicit epsilon_bound")

    # Hard constraints
    hcs = spec.get("hard_constraints")
    if not isinstance(hcs, list) or not hcs:
        raise ContractError("hard_constraints must be non-empty")
    for hc in hcs:
        if not RULE_ID_RE.fullmatch(str(hc.get("rule_id", ""))):
            raise ContractError(f"invalid hard_constraint rule_id: {hc.get('rule_id')}")
        if hc.get("kind") not in ALL_CONSTRAINT_KINDS:
            raise ContractError(f"unsupported hard_constraint kind: {hc.get('kind')}")
        if not isinstance(hc.get("params"), dict):
            raise ContractError(f"hard_constraint {hc.get('rule_id')} params must be an object")

    for req_list in ("assumptions", "limitations"):
        arr = spec.get(req_list)
        if not isinstance(arr, list) or not arr:
            raise ContractError(f"{req_list} must be a non-empty list")

    return spec


def to_legacy_algorithm_agent_spec(spec: dict, method: str) -> dict:
    """Downgrade an L0 pd02-modelspec-v1 to exact macro_agent/algorithm_agent.py SPEC_SCHEMA."""
    validate_model_spec(spec)
    if spec["evaluation_stage"] != "L0_toy_geometry":
        raise ContractError("Only L0_toy_geometry can project to legacy algorithm_agent model_spec_v1")
    if spec["objective"]["primary_metric"] != "weighted_macro_center_hpwl":
        raise ContractError("unsupported_metric for legacy algorithm_agent (requires weighted_macro_center_hpwl)")
    kinds = [c["kind"] for c in spec["hard_constraints"]]
    if sorted(kinds) != sorted(LEGACY_CONSTRAINTS):
        raise ContractError(f"legacy algorithm_agent requires exact 7 CONSTRAINTS; got {kinds}")
    return {
        "metric": spec["objective"]["primary_metric"],
        "units": spec["units"]["distance_unit"],
        "variables": spec["variables"].get("description") or f"movable={spec['variables']['movable_macro_ids']}",
        "hard_constraints": kinds,
        "method": method,
        "assumptions": "; ".join(spec["assumptions"]),
        "limitations": "; ".join(spec["limitations"]),
    }
