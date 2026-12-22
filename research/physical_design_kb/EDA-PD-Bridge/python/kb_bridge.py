"""Drop-in zero-invasive knowledge retrieval bridge for EDAgent.

Compatible with:
1. EDAgent/macro_agent/knowledge.py -> retrieve(folder, state, query, version)
2. EDAgent/macro_agent/dsh_host.py  -> knowledge(query)
3. EDAgent/dsh/context-manager.mjs  -> sections.retrieved_knowledge.items[].data projection

Reads strictly read-only from EDA-PD-03 (48-entry baseline) or EDA-PD-08 (86-entry consolidated KB)
plus optional caller-supplied overlay KBs, and guards against ever writing into read-only EDAgent/.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

from .paths import (
    DEFAULT_EDAGENT_ROOT,
    PD03_ROOT,
    PD08_ROOT,
    default_bridge_cache_root,
    ensure_pd_paths,
)

ensure_pd_paths()

from pd03_retriever import (  # noqa: E402
    PD03Retriever,
    load_lexicon,
    project_for_context_manager,
    retrieve_legacy_compatible,
)


def _strip_internal_fields(entry: dict[str, Any]) -> dict[str, Any]:
    """Remove packaging metadata keys (e.g. `_asset_origin`) before strict PD-03 schema validation."""
    return {k: v for k, v in entry.items() if not k.startswith("_")}


def load_verified_entries(
    kb_mode: str = "consolidated",
    extra_overlay_paths: list[str | Path] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load verified KB entries read-only ('consolidated'=86 entries, 'pd03_baseline'=48 entries)."""
    if kb_mode == "consolidated":
        src = PD08_ROOT / "data/kb_assets_consolidated_v1.json"
        raw = json.loads(src.read_text(encoding="utf-8"))
        base_entries = [_strip_internal_fields(e) for e in raw["entries"]]
        source_label = "EDA-PD-08/data/kb_assets_consolidated_v1.json"
    elif kb_mode == "pd03_baseline":
        src = PD03_ROOT / "data/knowledge_base_v1.json"
        raw = json.loads(src.read_text(encoding="utf-8"))
        base_entries = [_strip_internal_fields(e) for e in raw]
        source_label = "EDA-PD-03/data/knowledge_base_v1.json"
    else:
        raise ValueError(f"Unsupported kb_mode: {kb_mode!r} (expected 'consolidated' or 'pd03_baseline')")

    seen_ids = {str(e["entry_id"]) for e in base_entries}
    merged = list(base_entries)
    overlay_counts: list[dict[str, Any]] = []

    for ov in extra_overlay_paths or []:
        p = Path(ov)
        if not p.is_file():
            continue
        ov_raw = json.loads(p.read_text(encoding="utf-8"))
        ov_items = ov_raw if isinstance(ov_raw, list) else ov_raw.get("entries", [])
        added = 0
        for item in ov_items:
            clean = _strip_internal_fields(item)
            eid = str(clean.get("entry_id", ""))
            if eid and eid not in seen_ids:
                seen_ids.add(eid)
                merged.append(clean)
                added += 1
        overlay_counts.append({"path": str(p), "added": added})

    meta = {
        "kb_mode": kb_mode,
        "primary_source": source_label,
        "base_count": len(base_entries),
        "overlays": overlay_counts,
        "total_loaded": len(merged),
    }
    return merged, meta


def build_retriever(
    kb_mode: str = "consolidated",
    extra_overlay_paths: list[str | Path] | None = None,
) -> tuple[PD03Retriever, dict[str, Any]]:
    """Construct a live PD03Retriever backed by 86-entry consolidated or 48-entry baseline KB."""
    entries, meta = load_verified_entries(kb_mode=kb_mode, extra_overlay_paths=extra_overlay_paths)
    lexicon = load_lexicon(PD03_ROOT / "data/bilingual_aliases.json")
    retriever = PD03Retriever(entries, lexicon)
    admitted = sum(1 for ok in retriever._admitted_flags if ok)
    meta["admitted_count"] = admitted
    meta["blocked_count"] = len(entries) - admitted
    return retriever, meta


def _assert_safe_receipt_folder(folder: Path) -> None:
    """Prevent accidental writes into EDAgent root outside EDA-PD-Bridge/.cache."""
    resolved = folder.resolve()
    bridge_cache = default_bridge_cache_root().resolve()
    if resolved == bridge_cache or bridge_cache in resolved.parents:
        return
    edagent_resolved = DEFAULT_EDAGENT_ROOT.resolve()
    if resolved == edagent_resolved or edagent_resolved in resolved.parents:
        raise PermissionError(
            f"Refusing to write retrieval receipt inside read-only EDAgent repo: {resolved}. "
            "Pass a run directory inside EDA-PD-Bridge/.cache or outside EDAgent."
        )


def retrieve(
    folder: str | Path | None,
    state: dict[str, Any],
    query: str,
    version: str | None = None,
    *,
    stage: str | None = None,
    pdk: str | None = None,
    macro_count: int | None = None,
    kb_mode: str = "consolidated",
    extra_overlay_paths: list[str | Path] | None = None,
    persist_receipt: bool = True,
) -> dict[str, Any]:
    """Drop-in replacement for EDAgent/macro_agent/knowledge.py:retrieve(folder, state, query, version).

    Preserves:
    - Exact fail-closed check against state['contract']['backend_version']
    - Document-level Fail-Closed version interception (100% tested on PD-03/08)
    - Bilingual BM25 + IDF coverage no_match rejection
    - Context-manager compatible hits ({chunk_id, source_ref, section_or_page, text<=240})
    - Durable receipt persistence at <folder>/retrieval/<sha16>.json when persist_receipt=True
    """
    retriever, meta = build_retriever(kb_mode=kb_mode, extra_overlay_paths=extra_overlay_paths)

    if persist_receipt:
        target_folder = Path(folder) if folder is not None else (default_bridge_cache_root() / "retrieval-runs" / "default")
        _assert_safe_receipt_folder(target_folder)
        resp = retrieve_legacy_compatible(
            retriever,
            target_folder,
            state,
            query,
            version,
            stage=stage,
            pdk=pdk,
            macro_count=macro_count,
        )
    else:
        contract = state.get("contract", {})
        backend_version = str(contract.get("backend_version", ""))
        state_id = str(
            state.get("state_id")
            or hashlib.sha256(json.dumps(state, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:24]
        )
        if version and version != backend_version:
            resp = {
                "schema_version": "pd02-retrieval-response-v1",
                "query": query,
                "status": "incompatible_version",
                "no_match_reason": f"Requested version '{version}' != contract backend_version '{backend_version}'",
                "authority": "reference_data_only",
                "backend_version": backend_version,
                "state_id": state_id,
                "hits": [],
                "total_matches": 0,
                "truncated": False,
                "excluded": [],
                "evidence_ref": None,
            }
        else:
            req = {
                "schema_version": "pd02-retrieval-request-v1",
                "query": query,
                "backend_version": backend_version,
                "state_id": state_id,
                "filters": {
                    "pdk": pdk or contract.get("pdk"),
                    "stage": stage,
                    "case_id": contract.get("case_id"),
                    "macro_count": macro_count,
                    "include_cross_case": True,
                },
                "top_k": 3,
                "min_score": 0.25,
            }
            resp = retriever.retrieve(req)

    # Ensure every hit also carries macro_agent/knowledge.py fields (`reviewed_at`, `backend_version`)
    contract_bv = str(state.get("contract", {}).get("backend_version", resp.get("backend_version", "")))
    by_id = {e["entry_id"]: e for e in retriever.raw_entries}
    for hit in resp.get("hits", []):
        src_entry = by_id.get(hit.get("entry_id", ""))
        if src_entry:
            ver = src_entry.get("verification", {})
            hit.setdefault("reviewed_at", ver.get("reviewed_at") or ver.get("verified_at"))
        hit.setdefault("backend_version", contract_bv)

    resp["kb_bridge_meta"] = {
        "kb_mode": meta["kb_mode"],
        "admitted_entries": meta["admitted_count"],
        "context_manager_projection": project_for_context_manager(resp),
    }
    return resp


def knowledge_for_dsh_host(
    query: str,
    *,
    backend_version: str = "toy-geometry-v1",
    case_id: str | None = None,
    stage: str | None = None,
    pdk: str | None = None,
    kb_mode: str = "consolidated",
) -> dict[str, Any]:
    """Drop-in replacement for EDAgent/macro_agent/dsh_host.py:knowledge(query) (used by algorithm_agent.py:63)."""
    retriever, meta = build_retriever(kb_mode=kb_mode)
    req = {
        "schema_version": "pd02-retrieval-request-v1",
        "query": query,
        "backend_version": backend_version,
        "state_id": "dsh_host_lookup",
        "filters": {
            "pdk": pdk,
            "stage": stage,
            "case_id": case_id,
            "include_cross_case": True,
        },
        "top_k": 3,
        "min_score": 0.20,
    }
    resp = retriever.retrieve(req)
    dsh_hits = []
    for h in resp.get("hits", []):
        dsh_hits.append(
            {
                "chunk_id": h["chunk_id"],
                "entry_id": h["entry_id"],
                "source_ref": h["source_ref"],
                "section_or_page": h["section_or_page"],
                "lines": [1, 1],
                "content_version": h["content_version"],
                "text": h["text"],
                "score": h["score"],
            }
        )
    return {
        "status": resp["status"],
        "hits": dsh_hits,
        "truncated": resp.get("truncated", False),
        "authority": "reference_data_only",
        "backend_version": backend_version,
        "admitted_entries": meta["admitted_count"],
    }


def verify_kb_stage_parity(
    tool_library_stages: list[str],
    *,
    kb_mode: str = "consolidated",
) -> dict[str, Any]:
    """Verify 1:1 parity between active KB applicability.stages and EDAgent/dsh/tool-library.mjs stages."""
    entries, meta = load_verified_entries(kb_mode=kb_mode)
    kb_stages: set[str] = set()
    stage_counts: dict[str, int] = {}
    for e in entries:
        for st in e.get("applicability", {}).get("stages", []):
            kb_stages.add(st)
            stage_counts[st] = stage_counts.get(st, 0) + 1

    tl_set = set(tool_library_stages)
    extra_in_kb = sorted(kb_stages - tl_set)
    missing_from_kb = sorted(tl_set - kb_stages)
    return {
        "kb_mode": kb_mode,
        "total_entries": meta["total_loaded"],
        "tool_library_stages": sorted(tl_set),
        "kb_stages": sorted(kb_stages),
        "exact_match": (len(extra_in_kb) == 0 and len(missing_from_kb) == 0),
        "extra_in_kb": extra_in_kb,
        "missing_from_kb": missing_from_kb,
        "entries_per_stage": dict(sorted(stage_counts.items())),
    }
