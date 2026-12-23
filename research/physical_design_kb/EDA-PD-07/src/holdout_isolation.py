"""Holdout-set isolation, anti-leakage auditor, and cryptographic freeze manifest builder for EDA-PD-07."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from schema_check import ROOT, validate_pd07

WORKSPACE_ROOT = ROOT.parent
PD06_SRC = WORKSPACE_ROOT / "EDA-PD-06/src"
if str(PD06_SRC) not in sys.path:
    sys.path.insert(0, str(PD06_SRC))


class IsolationViolationError(ValueError):
    """Raised when dev/holdout isolation, anti-backflow, or holdout admission constraints are violated."""


class FreezeHashMismatchError(ValueError):
    """Raised when frozen baseline artifacts or bundle digests differ from the freeze manifest."""


DEV_CASES: list[str] = ["tinyram", "sky130_sram_pair", "swerv_nangate45"]
DEV_TOUCHED_CASE_SET: set[str] = {"tinyram", "sky130_sram_pair", "swerv_nangate45", "bp_fe", "bp_fe_orig", "bp_fe_1p6x_bringup"}
DEV_TOUCHED_RTL_FAMILIES: list[str] = ["tinyram", "sky130_sram_pair", "swerv", "blackparrot_fe_only"]

FROZEN_ARTIFACT_SPECS: list[dict[str, str]] = [
    {
        "artifact_id": "pd01_physical_profile_summary",
        "module": "EDA-PD-01",
        "relative_path": "EDA-PD-01/reports/physical_profile_summary.csv",
        "role": "Development baseline static layout profile summary",
    },
    {
        "artifact_id": "pd03_knowledge_base_v1",
        "module": "EDA-PD-03",
        "relative_path": "EDA-PD-03/data/knowledge_base_v1.json",
        "role": "Frozen 48-entry static expert knowledge base",
    },
    {
        "artifact_id": "pd03_source_registry",
        "module": "EDA-PD-03",
        "relative_path": "EDA-PD-03/data/source_registry.json",
        "role": "Frozen KB source traceability registry",
    },
    {
        "artifact_id": "pd03_eval_benchmark_v1",
        "module": "EDA-PD-03",
        "relative_path": "EDA-PD-03/eval/benchmark_v1.json",
        "role": "Retrieval evaluation benchmark (76 queries)",
    },
    {
        "artifact_id": "pd04_modelspec_rules_v1",
        "module": "EDA-PD-04",
        "relative_path": "EDA-PD-04/data/modelspec_rules_v1.json",
        "role": "Frozen 19-rule ModelSpec constraint & objective catalog",
    },
    {
        "artifact_id": "pd05_sweep_matrix_v1",
        "module": "EDA-PD-05",
        "relative_path": "EDA-PD-05/data/sweep_matrix_v1.json",
        "role": "36-run development-set sweep matrix",
    },
    {
        "artifact_id": "pd05_early_stop_calibration_v1",
        "module": "EDA-PD-05",
        "relative_path": "EDA-PD-05/reports/early_stop_calibration_v1.json",
        "role": "Development-set early-stop threshold calibration",
    },
    {
        "artifact_id": "pd06_demo_overlay_kb",
        "module": "EDA-PD-06",
        "relative_path": "EDA-PD-06/reports/demo_overlay_kb.json",
        "role": "Pre-holdout verified Reflexion overlay KB snapshot",
    },
    {
        "artifact_id": "pd06_promotion_audit_log",
        "module": "EDA-PD-06",
        "relative_path": "EDA-PD-06/reports/promotion_audit_log.jsonl",
        "role": "Pre-holdout 8-gate admission audit log",
    },
]

HOLDOUT_CATALOG: list[dict[str, Any]] = [
    {
        "case_id": "ariane133",
        "base_design_id": "ariane133",
        "rtl_family": "ariane",
        "tier": "tier_a_strict_unseen_rtl_family",
        "pdk": "nangate45",
        "standard_cells": 168949,
        "hard_macros": 132,
        "workbench_profile": "Input audit",
        "qualification_status": "NOT_AVAILABLE (native import failed exit 139; retained normalized DEF endpoints matched)",
        "ready_for_full_backend": False,
        "eligible_stages": ["L0_toy_geometry", "L1_real_macro_legal"],
        "aliases_and_variants": [
            "ariane133",
            "ariane133_holdout",
            "ariane133_nangate45",
            "ariane133_sky130",
            "ariane133_asap7",
            "ariane133_ics55",
        ],
        "notes": "Strict unseen Ariane/CVA6 RTL family (zero presence in PD-01~PD-06); Sky130/ASAP7/ICS55 variants share base_design_id for deduplication.",
    },
    {
        "case_id": "ariane136",
        "base_design_id": "ariane136",
        "rtl_family": "ariane",
        "tier": "tier_a_strict_unseen_rtl_family",
        "pdk": "nangate45",
        "standard_cells": 174893,
        "hard_macros": 136,
        "workbench_profile": "Input audit",
        "qualification_status": "NOT_AVAILABLE (native import failed exit 139; retained normalized DEF endpoints matched)",
        "ready_for_full_backend": False,
        "eligible_stages": ["L0_toy_geometry", "L1_real_macro_legal"],
        "aliases_and_variants": [
            "ariane136",
            "ariane136_holdout",
            "ariane136_nangate45",
            "ariane136_sky130",
            "ariane136_asap7",
            "ariane136_ics55",
        ],
        "notes": "Strict unseen Ariane/CVA6 RTL family (136-macro configuration); grouped under rtl_family='ariane' in family-deduplicated aggregation.",
    },
    {
        "case_id": "bp_be",
        "base_design_id": "bp_be",
        "rtl_family": "blackparrot",
        "tier": "tier_b_intra_family_cross_scale",
        "pdk": "nangate45",
        "standard_cells": 42264,
        "hard_macros": 10,
        "workbench_profile": "Input audit",
        "qualification_status": "Native import DEF (54,103 nets; endpoints matched); full backend NOT_AVAILABLE",
        "ready_for_full_backend": False,
        "eligible_stages": ["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy"],
        "aliases_and_variants": [
            "bp_be",
            "bp_be_holdout",
            "bp_be_nangate45",
            "bp_be_sky130",
            "bp_be_asap7",
            "bp_be_ics55",
        ],
        "notes": "Excluded from PD-05/06; disclosed as Tier-B because dev-touched bp_fe shares the BlackParrot RTL family.",
    },
    {
        "case_id": "bp_multi",
        "base_design_id": "bp_multi",
        "rtl_family": "blackparrot",
        "tier": "tier_b_intra_family_cross_scale",
        "pdk": "nangate45",
        "standard_cells": 70634,
        "hard_macros": 26,
        "workbench_profile": "Input audit",
        "qualification_status": "Native import DEF (92,108 nets; endpoints matched); archived routing AUDITED",
        "ready_for_full_backend": False,
        "eligible_stages": ["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy"],
        "aliases_and_variants": [
            "bp_multi",
            "bp_multi_holdout",
            "bp_multi_nangate45",
            "bp_multi_sky130",
            "bp_multi_asap7",
            "bp_multi_ics55",
        ],
        "notes": "Excluded from PD-05/06; disclosed as Tier-B cross-scale subsystem in BlackParrot family.",
    },
    {
        "case_id": "bp",
        "base_design_id": "bp",
        "rtl_family": "blackparrot",
        "tier": "tier_b_intra_family_cross_scale",
        "pdk": "nangate45",
        "standard_cells": 120146,
        "hard_macros": 24,
        "workbench_profile": "Input audit",
        "qualification_status": "Native import DEF (154,082 nets; endpoints matched); archived routing AUDITED",
        "ready_for_full_backend": False,
        "eligible_stages": ["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy"],
        "aliases_and_variants": [
            "bp",
            "bp_holdout",
            "bp_nangate45",
            "bp_sky130",
            "bp_asap7",
            "bp_ics55",
        ],
        "notes": "Excluded from PD-05/06; disclosed as Tier-B full-core BlackParrot configuration.",
    },
    {
        "case_id": "bp_quad",
        "base_design_id": "bp_quad",
        "rtl_family": "blackparrot",
        "tier": "tier_b_intra_family_cross_scale",
        "pdk": "nangate45",
        "standard_cells": 1235389,
        "hard_macros": 220,
        "workbench_profile": "Input audit",
        "qualification_status": "NOT_AVAILABLE (native import failed exit 134; retained normalized DEF endpoints matched)",
        "ready_for_full_backend": False,
        "eligible_stages": ["L0_toy_geometry", "L1_real_macro_legal"],
        "aliases_and_variants": [
            "bp_quad",
            "bp_quad_holdout",
            "bp_quad_nangate45",
            "bp_quad_sky130",
            "bp_quad_asap7",
            "bp_quad_ics55",
        ],
        "notes": "Excluded from PD-05/06; disclosed as Tier-B 220-macro quad-core scale-up in BlackParrot family.",
    },
]

ALL_HOLDOUT_CASE_ALIASES: set[str] = {
    alias.lower()
    for item in HOLDOUT_CATALOG
    for alias in item["aliases_and_variants"]
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_digest(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def normalize_case_id(raw_case_id: str) -> str:
    """Normalize PDK/holdout suffixes while keeping distinct subsystems (bp_fe vs bp vs bp_be)."""
    cid = raw_case_id.strip().lower()
    for suffix in ("_holdout", "_nangate45", "_sky130", "_asap7", "_ics55"):
        if cid.endswith(suffix):
            cid = cid[: -len(suffix)]
    return cid


def resolve_case_taxonomy(case_id: str) -> dict[str, str]:
    """Classify a case_id into holdout Tier-A/Tier-B, dev set, or unknown."""
    norm = normalize_case_id(case_id)
    for item in HOLDOUT_CATALOG:
        if case_id.strip().lower() in item["aliases_and_variants"] or norm == item["base_design_id"]:
            return {
                "case_id": case_id,
                "base_design_id": item["base_design_id"],
                "rtl_family": item["rtl_family"],
                "split": item["tier"],
            }
    if norm.startswith("ariane"):
        return {
            "case_id": case_id,
            "base_design_id": norm,
            "rtl_family": "ariane",
            "split": "tier_a_strict_unseen_rtl_family",
        }
    if norm.startswith(("bp_be", "bp_quad", "bp_multi")) or norm == "bp":
        return {
            "case_id": case_id,
            "base_design_id": norm,
            "rtl_family": "blackparrot",
            "split": "tier_b_intra_family_cross_scale",
        }
    if norm.startswith("bp_fe"):
        return {
            "case_id": case_id,
            "base_design_id": "bp_fe",
            "rtl_family": "blackparrot",
            "split": "dev_touched_shared_family",
        }
    if norm in {"tinyram", "sky130_sram_pair", "swerv", "swerv_nangate45"}:
        fam = "swerv" if norm.startswith("swerv") else norm
        return {
            "case_id": case_id,
            "base_design_id": norm,
            "rtl_family": fam,
            "split": "dev_case",
        }
    return {
        "case_id": case_id,
        "base_design_id": norm,
        "rtl_family": norm,
        "split": "unknown",
    }


def _scan_text_for_holdout_tokens(text: str) -> list[str]:
    lowered = text.lower()
    hits: list[str] = []
    # Match exact holdout tokens with word/identifier boundaries (never matching 'bp_fe' or substrings like 'subpart')
    patterns = [
        r"\bariane\d*(?:_holdout|_sky130|_asap7|_ics55|_nangate45)?\b",
        r"\bbp_quad(?:_holdout|_sky130|_asap7|_ics55|_nangate45)?\b",
        r"\bbp_be(?:_holdout|_sky130|_asap7|_ics55|_nangate45)?\b",
        r"\bbp_multi(?:_holdout|_sky130|_asap7|_ics55|_nangate45)?\b",
        r"\bbp_holdout\b",
    ]
    for pat in patterns:
        for m in re.finditer(pat, lowered):
            hits.append(m.group(0))
    return sorted(set(hits))


def _audit_kb_entries(entries: list[dict[str, Any]]) -> dict[str, Any]:
    holdout_leaks: list[dict[str, Any]] = []
    bp_fe_entries: list[str] = []
    for entry in entries:
        eid = str(entry.get("entry_id", ""))
        cids = [str(c) for c in (entry.get("applicability") or {}).get("case_ids", [])]
        blob = json.dumps(entry, ensure_ascii=False)
        token_hits = _scan_text_for_holdout_tokens(blob)
        cid_leaks = [
            c for c in cids
            if c != "*" and resolve_case_taxonomy(c)["split"].startswith("tier_")
        ]
        if token_hits or cid_leaks:
            holdout_leaks.append({"entry_id": eid, "case_ids": cid_leaks, "text_hits": token_hits})
        if "bp_fe" in blob.lower() or "bp_fe" in [c.lower() for c in cids]:
            bp_fe_entries.append(eid)
    return {
        "entry_count": len(entries),
        "holdout_leak_count": len(holdout_leaks),
        "holdout_leaks": holdout_leaks,
        "bp_fe_shared_family_entries": bp_fe_entries,
    }


def _audit_pd05_artifacts(workspace_root: Path) -> dict[str, Any]:
    sweep = json.loads((workspace_root / "EDA-PD-05/data/sweep_matrix_v1.json").read_text(encoding="utf-8"))
    calib = json.loads((workspace_root / "EDA-PD-05/reports/early_stop_calibration_v1.json").read_text(encoding="utf-8"))

    sweep_leaks: list[dict[str, Any]] = []
    for run in sweep.get("runs", []):
        cid = str(run.get("case_id", ""))
        tax = resolve_case_taxonomy(cid)
        if tax["split"].startswith("tier_"):
            sweep_leaks.append({"run_id": run.get("run_id"), "case_id": cid, "split": tax["split"]})

    calib_leaks: list[dict[str, Any]] = []
    bp_fe_calib_ids: list[str] = []
    for dec in calib.get("decisions", []):
        cid = str(dec.get("case_id", ""))
        tax = resolve_case_taxonomy(cid)
        if tax["split"].startswith("tier_"):
            calib_leaks.append({"case_id": cid, "split": tax["split"]})
        if "bp_fe" in cid.lower():
            bp_fe_calib_ids.append(cid)

    live_sweep_path = workspace_root / "EDA-PD-05/reports/sweep_results_live.json"
    live_sweep_leaks: list[dict[str, Any]] = []
    live_sweep_count = 0
    if live_sweep_path.is_file():
        live_sweep = json.loads(live_sweep_path.read_text(encoding="utf-8"))
        live_receipts = live_sweep.get("receipts", [])
        live_sweep_count = len(live_receipts)
        for rec in live_receipts:
            cid = str(rec.get("case_id", ""))
            tax = resolve_case_taxonomy(cid)
            if tax["split"].startswith("tier_"):
                live_sweep_leaks.append({"run_id": rec.get("run_id"), "case_id": cid, "split": tax["split"]})

    live_calib_path = workspace_root / "EDA-PD-05/reports/early_stop_calibration_live.json"
    live_calib_leaks: list[dict[str, Any]] = []
    live_calib_count = 0
    if live_calib_path.is_file():
        live_calib = json.loads(live_calib_path.read_text(encoding="utf-8"))
        live_decs = live_calib.get("decisions", [])
        live_calib_count = len(live_decs)
        for dec in live_decs:
            cid = str(dec.get("case_id", ""))
            base_cid = cid.split(":", 1)[0]
            tax = resolve_case_taxonomy(base_cid)
            token_hits = _scan_text_for_holdout_tokens(cid)
            if tax["split"].startswith("tier_") or token_hits:
                live_calib_leaks.append({"case_id": cid, "split": tax["split"], "text_hits": token_hits})

    return {
        "sweep_dev_cases": sweep.get("dev_cases", []),
        "sweep_holdout_excluded": sweep.get("holdout_cases_excluded", []),
        "sweep_run_count": len(sweep.get("runs", [])),
        "sweep_holdout_leak_count": len(sweep_leaks),
        "sweep_leaks": sweep_leaks,
        "live_sweep_run_count": live_sweep_count,
        "live_sweep_holdout_leak_count": len(live_sweep_leaks),
        "live_sweep_leaks": live_sweep_leaks,
        "calibration_sample_count": len(calib.get("decisions", [])),
        "calibration_holdout_leak_count": len(calib_leaks),
        "calibration_leaks": calib_leaks,
        "calibration_bp_fe_ids": bp_fe_calib_ids,
        "live_calibration_sample_count": live_calib_count,
        "live_calibration_holdout_leak_count": len(live_calib_leaks),
        "live_calibration_leaks": live_calib_leaks,
    }


def _audit_pd06_gate_enforcement(workspace_root: Path) -> dict[str, Any]:
    overlay = json.loads((workspace_root / "EDA-PD-06/reports/demo_overlay_kb.json").read_text(encoding="utf-8"))
    overlay_audit = _audit_kb_entries(overlay.get("entries", []))

    from promotion_gate import HostPromotionGate  # noqa: E402

    gate = HostPromotionGate(holdout_case_ids=ALL_HOLDOUT_CASE_ALIASES, verify_local_evidence_files=False)
    valid_template = next(e for e in overlay.get("entries", []) if e.get("source_type") == "success_case")
    blocked_results: list[dict[str, Any]] = []
    for idx, probe_case in enumerate(("ariane133", "ariane133_holdout", "ariane136_sky130", "bp_quad_holdout", "bp_be"), 1):
        candidate = json.loads(json.dumps(valid_template))
        candidate["entry_id"] = f"KB-RFL-90{idx}"
        decision = gate.evaluate(candidate, source_case_id=probe_case)
        blocked_results.append({
            "probe_case": probe_case,
            "outcome": decision["outcome"],
            "holdout_check_passed": decision["holdout_check_passed"],
            "rejection_codes": decision["rejection_codes"],
        })

    all_blocked = all(
        r["outcome"] == "REJECTED"
        and r["holdout_check_passed"] is False
        and "holdout_case_promotion_blocked" in r["rejection_codes"]
        for r in blocked_results
    )
    live_overlay_path = workspace_root / "EDA-PD-06/reports/live_overlay_kb.json"
    live_overlay_audit = {"entry_count": 0, "holdout_leak_count": 0, "holdout_leaks": []}
    if live_overlay_path.is_file():
        live_ov = json.loads(live_overlay_path.read_text(encoding="utf-8"))
        live_overlay_audit = _audit_kb_entries(live_ov.get("entries", []))

    return {
        "overlay_entry_count": overlay_audit["entry_count"],
        "overlay_holdout_leak_count": overlay_audit["holdout_leak_count"],
        "live_overlay_entry_count": live_overlay_audit["entry_count"],
        "live_overlay_holdout_leak_count": live_overlay_audit["holdout_leak_count"],
        "live_overlay_holdout_leaks": live_overlay_audit["holdout_leaks"],
        "gate_holdout_block_verified": all_blocked,
        "gate_probes": blocked_results,
    }


def build_freeze_manifest_and_audit(workspace_root: Path = WORKSPACE_ROOT) -> tuple[dict[str, Any], dict[str, Any]]:
    """Audit PD-01~PD-06 artifacts on disk and construct a hash-locked Holdout Freeze Manifest."""
    frozen_artifacts: list[dict[str, Any]] = []
    for spec in FROZEN_ARTIFACT_SPECS:
        p = workspace_root / spec["relative_path"]
        if not p.is_file():
            raise FileNotFoundError(f"Missing baseline artifact for freeze lock: {p}")
        frozen_artifacts.append({
            "artifact_id": spec["artifact_id"],
            "module": spec["module"],
            "relative_path": spec["relative_path"],
            "sha256": sha256_file(p),
            "size_bytes": p.stat().st_size,
            "role": spec["role"],
        })

    pd03_kb = json.loads((workspace_root / "EDA-PD-03/data/knowledge_base_v1.json").read_text(encoding="utf-8"))
    kb_audit = _audit_kb_entries(pd03_kb)
    pd05_audit = _audit_pd05_artifacts(workspace_root)
    pd06_audit = _audit_pd06_gate_enforcement(workspace_root)

    all_passed = (
        kb_audit["holdout_leak_count"] == 0
        and pd05_audit["sweep_holdout_leak_count"] == 0
        and pd05_audit["live_sweep_holdout_leak_count"] == 0
        and pd05_audit["calibration_holdout_leak_count"] == 0
        and pd05_audit["live_calibration_holdout_leak_count"] == 0
        and pd06_audit["overlay_holdout_leak_count"] == 0
        and pd06_audit["live_overlay_holdout_leak_count"] == 0
        and pd06_audit["gate_holdout_block_verified"] is True
    )

    tier_a_cases = [c["case_id"] for c in HOLDOUT_CATALOG if c["tier"] == "tier_a_strict_unseen_rtl_family"]
    tier_b_cases = [c["case_id"] for c in HOLDOUT_CATALOG if c["tier"] == "tier_b_intra_family_cross_scale"]
    independent_families = sorted({c["rtl_family"] for c in HOLDOUT_CATALOG})

    bundle_core = {
        "dev_cases": DEV_CASES,
        "holdout_cases": [c["case_id"] for c in HOLDOUT_CATALOG],
        "artifacts": [{k: a[k] for k in ("artifact_id", "sha256")} for a in frozen_artifacts],
    }
    freeze_bundle_sha256 = _canonical_digest(bundle_core)

    manifest: dict[str, Any] = {
        "schema_version": "pd07-holdout-freeze-manifest-v1",
        "manifest_version": "v1.0",
        "frozen_at": "2026-12-13T01:30:00+08:00",
        "freeze_policy": {
            "split_granularity": "rtl_design_family",
            "variant_dedup_rule": (
                "PDK variants (nangate45/sky130/asap7/ics55) and micro-perturbed core/constraint "
                "variants of the same chip collapse into a single base_design_id and rtl_family "
                "before computing family-level aggregate N."
            ),
            "no_backflow_to_dev": True,
            "holdout_promotion_blocked": True,
            "two_tier_stratification": (
                "Tier-A (ariane family) is strictly unseen across PD-01~PD-06; Tier-B (bp_be/bp_multi/bp/bp_quad) "
                "is excluded from PD-05/06 but shares BlackParrot RTL family with dev-touched bp_fe and must be "
                "reported in a separate stratum."
            ),
        },
        "dev_set": {
            "dev_cases": DEV_CASES,
            "dev_touched_rtl_families": DEV_TOUCHED_RTL_FAMILIES,
            "shared_family_disclosure": {
                "family": "blackparrot",
                "dev_touched_case": "bp_fe",
                "kb_entry_ids": kb_audit["bp_fe_shared_family_entries"],
                "calibration_case_ids": pd05_audit["calibration_bp_fe_ids"],
                "mitigation": (
                    "Separate Tier-A (ariane, zero BlackParrot overlap) from Tier-B (bp_be/bp_multi/bp/bp_quad) "
                    "in all primary generalization tables; prohibit pooling Tier-B into strict unseen-RTL claims."
                ),
            },
        },
        "holdout_set": {
            "total_cases": len(HOLDOUT_CATALOG),
            "independent_rtl_families": independent_families,
            "tier_a_cases": tier_a_cases,
            "tier_b_cases": tier_b_cases,
            "cases": HOLDOUT_CATALOG,
        },
        "frozen_baseline_artifacts": frozen_artifacts,
        "isolation_audit_summary": {
            "all_passed": all_passed,
            "pd03_kb_holdout_leak_count": kb_audit["holdout_leak_count"],
            "pd05_sweep_holdout_leak_count": pd05_audit["sweep_holdout_leak_count"],
            "pd05_calibration_holdout_leak_count": pd05_audit["calibration_holdout_leak_count"],
            "pd06_overlay_holdout_leak_count": pd06_audit["overlay_holdout_leak_count"],
            "pd06_gate_holdout_block_verified": pd06_audit["gate_holdout_block_verified"],
            "dev_family_overlap_disclosed": len(kb_audit["bp_fe_shared_family_entries"]) > 0,
        },
        "freeze_bundle_sha256": freeze_bundle_sha256,
    }
    validate_pd07(manifest, "holdout_freeze_manifest_v1.schema.json", label="holdout_freeze_manifest")

    audit_report: dict[str, Any] = {
        "schema_version": "pd07-isolation-audit-report-v1",
        "audited_at": manifest["frozen_at"],
        "freeze_bundle_sha256": freeze_bundle_sha256,
        "all_passed": all_passed,
        "pd03_kb_audit": kb_audit,
        "pd05_audit": pd05_audit,
        "pd06_audit": pd06_audit,
        "holdout_alias_count": len(ALL_HOLDOUT_CASE_ALIASES),
    }
    return manifest, audit_report


def verify_freeze_manifest_hashes(
    manifest: dict[str, Any],
    *,
    workspace_root: Path = WORKSPACE_ROOT,
) -> None:
    """Verify live disk baseline artifacts and freeze_bundle_sha256 match the manifest without drift."""
    validate_pd07(manifest, "holdout_freeze_manifest_v1.schema.json", label="holdout_freeze_manifest")
    for art in manifest["frozen_baseline_artifacts"]:
        p = workspace_root / art["relative_path"]
        if not p.is_file():
            raise FreezeHashMismatchError(f"Missing frozen artifact: {art['relative_path']}")
        actual = sha256_file(p)
        if actual != art["sha256"]:
            raise FreezeHashMismatchError(
                f"Frozen artifact modified ({art['artifact_id']}): expected {art['sha256']}, got {actual}"
            )
    expected_bundle = _canonical_digest({
        "dev_cases": manifest["dev_set"]["dev_cases"],
        "holdout_cases": [c["case_id"] for c in manifest["holdout_set"]["cases"]],
        "artifacts": [
            {"artifact_id": a["artifact_id"], "sha256": a["sha256"]}
            for a in manifest["frozen_baseline_artifacts"]
        ],
    })
    if manifest["freeze_bundle_sha256"] != expected_bundle:
        raise FreezeHashMismatchError(
            f"freeze_bundle_sha256 mismatch: expected {expected_bundle}, got {manifest['freeze_bundle_sha256']}"
        )


def audit_run_records_isolation(
    records: list[dict[str, Any]],
    manifest: dict[str, Any],
) -> dict[str, Any]:
    """Fail-closed check ensuring all run records belong strictly to frozen holdout cases with zero leakage."""
    allowed_holdout_ids = set(manifest["holdout_set"]["tier_a_cases"]) | set(manifest["holdout_set"]["tier_b_cases"])
    allowed_aliases = {
        alias.lower()
        for c in manifest["holdout_set"]["cases"]
        for alias in c["aliases_and_variants"]
    }
    expected_bundle = manifest["freeze_bundle_sha256"]

    leaks: list[str] = []
    for rec in records:
        rid = rec["run_id"]
        cid = rec["case_id"]
        tax = resolve_case_taxonomy(cid)
        if not tax["split"].startswith("tier_") or (cid.lower() not in allowed_aliases and tax["base_design_id"] not in allowed_holdout_ids):
            raise IsolationViolationError(
                f"Run '{rid}' targets non-holdout case '{cid}' (classified as '{tax['split']}')"
            )
        if rec["holdout_tier"] != tax["split"]:
            raise IsolationViolationError(
                f"Run '{rid}' holdout_tier '{rec['holdout_tier']}' disagrees with manifest taxonomy '{tax['split']}'"
            )
        if rec["freeze_bundle_sha256"] != expected_bundle:
            raise FreezeHashMismatchError(
                f"Run '{rid}' freeze_bundle_sha256 '{rec['freeze_bundle_sha256']}' != manifest '{expected_bundle}'"
            )
        comp = rec["compliance"]
        if comp["holdout_promoted_entries_count"] > 0:
            leaks.append(f"{rid}:holdout_promoted_entries_count={comp['holdout_promoted_entries_count']}")
        for p_cid in comp["promoted_kb_case_ids"]:
            if resolve_case_taxonomy(p_cid)["split"].startswith("tier_"):
                leaks.append(f"{rid}:promoted_kb_case_id={p_cid}")

    if leaks:
        raise IsolationViolationError("Holdout anti-backflow violation detected: " + "; ".join(leaks))

    return {
        "checked_runs": len(records),
        "holdout_leakage_count": 0,
        "freeze_bundle_sha256_verified": expected_bundle,
        "all_runs_strictly_isolated": True,
    }


def main() -> None:
    manifest, audit_report = build_freeze_manifest_and_audit()
    verify_freeze_manifest_hashes(manifest)

    data_out = ROOT / "data/holdout_freeze_manifest_v1.json"
    rep_out = ROOT / "reports/isolation_audit_report_v1.json"
    data_out.parent.mkdir(parents=True, exist_ok=True)
    rep_out.parent.mkdir(parents=True, exist_ok=True)
    data_out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    rep_out.write_text(json.dumps(audit_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"Holdout freeze manifest & audit saved: "
        f"tier_a={len(manifest['holdout_set']['tier_a_cases'])}, "
        f"tier_b={len(manifest['holdout_set']['tier_b_cases'])}, "
        f"bundle_sha={manifest['freeze_bundle_sha256'][:12]}, "
        f"all_passed={manifest['isolation_audit_summary']['all_passed']}"
    )


if __name__ == "__main__":
    main()
