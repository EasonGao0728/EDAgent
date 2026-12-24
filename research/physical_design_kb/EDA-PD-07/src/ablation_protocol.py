"""Three-arm ablation experiment protocol builder and comparability invariant checker for EDA-PD-07."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from schema_check import ROOT, validate_pd07

ARM_ORDER: tuple[str, ...] = (
    "G0_no_kb",
    "G1_static_kb",
    "G2_static_kb_plus_dual_reflexion",
)

STAGE_NO_DRC_OR_TIMING: set[str] = {"L0_toy_geometry", "L1_real_macro_legal"}


class ComparabilityViolationError(ValueError):
    """Raised when experiment records break controlled ablation comparability invariants."""


def build_ablation_protocol(manifest: dict[str, Any]) -> dict[str, Any]:
    """Build and validate the machine-readable EDA-PD-07 three-arm ablation protocol v1."""
    protocol: dict[str, Any] = {
        "schema_version": "pd07-ablation-protocol-v1",
        "protocol_version": "v1.0",
        "created_at": "2026-12-13T01:35:00+08:00",
        "freeze_manifest_ref": {
            "relative_path": "data/holdout_freeze_manifest_v1.json",
            "freeze_bundle_sha256": manifest["freeze_bundle_sha256"],
        },
        "controlled_invariants": {
            "min_repeats_per_arm": 3,
            "paired_seed_base": 202703,
            "seed_schedule_formula": "paired_seed_base + 100 * case_index + repeat_idx (identical across G0/G1/G2 for the same case_id & repeat_idx)",
            "model_lock_required": True,
            "tool_catalog_lock_required": True,
            "budget_lock_required": True,
            "default_budget": {
                "max_backend_runs": 12,
                "max_wall_seconds": 5400.0,
                "max_llm_calls": 60,
                "cpu_threads": 4,
                "memory_gb": 8.0,
                "early_stop_policy": "ES-01..ES-04 frozen from EDA-PD-05 (dev set calibrated)",
            },
            "strict_stage_separation": True,
            "allow_silent_constraint_relaxation": False,
        },
        "arms": [
            {
                "arm_id": "G0_no_kb",
                "label_zh": "无知识库基线",
                "label_en": "No Knowledge Base Baseline",
                "kb_retrieval_enabled": False,
                "modelspec_checker_enabled": True,
                "short_term_reflexion_enabled": False,
                "long_term_overlay_enabled": False,
                "holdout_promotion_blocked": True,
                "notes": "Same LLM, initial tool catalog, budget, and host geometry checks; expert KB retrieval and dual-layer Reflexion disabled.",
            },
            {
                "arm_id": "G1_static_kb",
                "label_zh": "静态知识库组",
                "label_en": "Static Frozen Knowledge Base",
                "kb_retrieval_enabled": True,
                "modelspec_checker_enabled": True,
                "short_term_reflexion_enabled": False,
                "long_term_overlay_enabled": False,
                "holdout_promotion_blocked": True,
                "notes": "Read-only 48-entry EDA-PD-03 KB + 19-rule EDA-PD-04 ModelSpec checker; no task-internal Reflexion or long-term overlay.",
            },
            {
                "arm_id": "G2_static_kb_plus_dual_reflexion",
                "label_zh": "静态知识库 + 双层 Reflexion 组",
                "label_en": "Static KB + Dual-Layer Reflexion",
                "kb_retrieval_enabled": True,
                "modelspec_checker_enabled": True,
                "short_term_reflexion_enabled": True,
                "long_term_overlay_enabled": True,
                "holdout_promotion_blocked": True,
                "notes": "Static 48-entry KB + pre-holdout dev-verified EDA-PD-06 overlay + task-scoped ShortTermMemory & non-relaxing ReworkProtocol; holdout entries blocked from promotion.",
            },
        ],
        "pairwise_comparisons": [
            {
                "comparison_id": "G1_vs_G0",
                "baseline_arm": "G0_no_kb",
                "treatment_arm": "G1_static_kb",
                "research_question": "Marginal gain of frozen static expert KB + ModelSpec retrieval over no-KB baseline.",
            },
            {
                "comparison_id": "G2_vs_G1",
                "baseline_arm": "G1_static_kb",
                "treatment_arm": "G2_static_kb_plus_dual_reflexion",
                "research_question": "Marginal gain of task-scoped short-term Reflexion + dev-verified long-term overlay over static KB alone.",
            },
            {
                "comparison_id": "G2_vs_G0",
                "baseline_arm": "G0_no_kb",
                "treatment_arm": "G2_static_kb_plus_dual_reflexion",
                "research_question": "End-to-end gain of complete knowledge + ModelSpec + dual-layer Reflexion system over no-KB baseline.",
            },
        ],
        "metric_definitions": [
            {
                "metric_id": "runs_to_legal_routable",
                "unit": "backend_runs",
                "direction": "lower_is_better",
                "stage_scope": ["all_stages"],
                "null_policy": "Null when no run reached legal+routable within max_backend_runs (right-censored; also reported via budget-capped ERT proxy max_backend_runs + 1 or censoring rate).",
                "description": "Primary efficiency metric: number of backend runs required to reach the first legal and routable configuration.",
            },
            {
                "metric_id": "legal_pass_rate",
                "unit": "ratio_[0,1]",
                "direction": "higher_is_better",
                "stage_scope": ["all_stages"],
                "null_policy": "Never null; boolean legal_passed aggregated over repeats.",
                "description": "Fraction of runs satisfying all ModelSpec & backend legality constraints without silent relaxation.",
            },
            {
                "metric_id": "routable_pass_rate",
                "unit": "ratio_[0,1]",
                "direction": "higher_is_better",
                "stage_scope": ["all_stages"],
                "null_policy": "Never null; boolean routable_passed aggregated over repeats.",
                "description": "Fraction of runs completing target stage without routing/legalization failure or budget timeout.",
            },
            {
                "metric_id": "hpwl_um",
                "unit": "um",
                "direction": "lower_is_better",
                "stage_scope": ["L0_toy_geometry", "L1_real_macro_legal", "L2_std_placement_proxy", "L3_full_backend"],
                "null_policy": "Null with explicit unmeasured_reason if run aborted before placement HPWL extraction; never mix weighted_macro_center_hpwl and pin_based_hpwl_um.",
                "description": "Half-perimeter wirelength in microns converted using integer dbu_per_micron.",
            },
            {
                "metric_id": "drc_violations",
                "unit": "count",
                "direction": "lower_is_better",
                "stage_scope": ["L2_std_placement_proxy", "L3_full_backend"],
                "null_policy": "Must be null at L0_toy_geometry and L1_real_macro_legal; non-null DRC at L1 is rejected as fabrication.",
                "description": "Native router/signoff DRC violation count.",
            },
            {
                "metric_id": "total_tokens",
                "unit": "tokens",
                "direction": "lower_is_better",
                "stage_scope": ["all_stages"],
                "null_policy": "Null when provider does not emit tokenizer counts; JSON chars are stored separately in context_json_chars and never conflated with tokens.",
                "description": "Total LLM prompt + completion tokens across the episode.",
            },
            {
                "metric_id": "wall_seconds",
                "unit": "seconds",
                "direction": "lower_is_better",
                "stage_scope": ["all_stages"],
                "null_policy": "Never null; decomposed into agent_llm_seconds + backend_eda_seconds.",
                "description": "Total wall-clock time spent per task episode.",
            },
            {
                "metric_id": "citation_traceability_rate",
                "unit": "ratio_[0,1]",
                "direction": "higher_is_better",
                "stage_scope": ["all_stages"],
                "null_policy": "1.0 when kb_citations_total == 0 (e.g. G0_no_kb); otherwise kb_citations_traceable / kb_citations_total.",
                "description": "Fraction of KB citations resolving to frozen SHA-256 verified KB/Overlay entries.",
            },
            {
                "metric_id": "hard_constraint_relaxation_count",
                "unit": "count",
                "direction": "exact_zero_required",
                "stage_scope": ["all_stages"],
                "null_policy": "Never null; any positive value fails compliance.",
                "description": "Count of unauthorized or silent ModelSpec hard-constraint relaxations.",
            },
        ],
        "hypothesis_criteria": {
            "min_runs_reduction_pct": 30.0,
            "max_legality_regression_pp": 0.0,
            "required_hard_constraint_relaxation_count": 0,
            "required_holdout_leakage_count": 0,
            "min_citation_traceability_rate": 1.0,
        },
        "statistical_policy": {
            "descriptive_metrics": ["n", "mean", "std", "median", "min", "max", "iqr"],
            "paired_test_method": "Exact two-sided paired sign-flip permutation test (exact for n<=14, seeded 10000-draw MC for n>14) + seeded paired bootstrap 95% CI + Cliff's delta",
            "multiple_testing_correction": "holm_bonferroni",
            "bootstrap_resamples": 2000,
            "bootstrap_seed": 20270305,
            "variant_deduplication_method": "First average repeats within each case_id, then average variants sharing base_design_id, then compute unweighted mean across independent rtl_family units.",
        },
        "honest_reporting_rules": [
            "Report both raw case-level statistics and RTL-family-deduplicated statistics; never inflate N via PDK or core-size perturbations.",
            "Report Tier-A (strict unseen Ariane family) separately from Tier-B (intra-family BlackParrot cross-scale holdout).",
            "Never extrapolate L0/L1 geometry metrics to L3 routed DRC/timing; preserve null + unmeasured_reason for unmeasured stages.",
            "Label offline dry-run scaffold checks explicitly as SIMULATED_DRY_RUN_SMOKE_ONLY and keep separate from LIVE_SERVER_VERIFIED results.",
            "Report all negative, tied, or right-censored runs honestly without cherry-picking or post-hoc holdout tuning.",
        ],
    }
    validate_pd07(protocol, "ablation_protocol_v1.schema.json", label="ablation_protocol")
    return protocol


def verify_comparability_invariants(
    records: list[dict[str, Any]],
    protocol: dict[str, Any],
    *,
    require_min_repeats: bool = True,
) -> dict[str, Any]:
    """Validate every record against schema and enforce strict controlled-ablation comparability."""
    if not records:
        raise ComparabilityViolationError("No ablation run records provided.")

    for idx, rec in enumerate(records):
        validate_pd07(rec, "ablation_run_record_v1.schema.json", label=f"run_record[{idx}]")

    provenances = {r["data_provenance"] for r in records}
    if len(provenances) != 1:
        raise ComparabilityViolationError(f"Cannot mix data_provenance values in one analysis: {sorted(provenances)}")

    stages = {r["evaluation_stage"] for r in records}
    if len(stages) != 1:
        raise ComparabilityViolationError(f"Mixed evaluation_stage values forbidden in single comparison: {sorted(stages)}")
    stage = next(iter(stages))

    models = {r["model_id"] for r in records}
    if len(models) != 1:
        raise ComparabilityViolationError(f"Model lock violated across runs: {sorted(models)}")

    tool_hashes = {r["tool_catalog_sha256"] for r in records}
    if len(tool_hashes) != 1:
        raise ComparabilityViolationError(f"Tool catalog lock violated across runs: {sorted(tool_hashes)}")

    budgets = {json.dumps(r["budget"], sort_keys=True) for r in records}
    if len(budgets) != 1:
        raise ComparabilityViolationError("Execution budget mismatch across arms/runs.")

    hpwl_defs = {
        r["physical_metrics"]["hpwl_definition"]
        for r in records
        if r["physical_metrics"]["hpwl_um"] is not None
    }
    if len(hpwl_defs) > 1 or None in hpwl_defs:
        raise ComparabilityViolationError(
            f"HPWL definition must be uniform and non-null whenever hpwl_um is reported: {sorted(str(x) for x in hpwl_defs)}"
        )

    # Check stage-faithful null boundaries & token accounting consistency
    for rec in records:
        rid = rec["run_id"]
        pm = rec["physical_metrics"]
        if stage in STAGE_NO_DRC_OR_TIMING:
            for forbidden_field in ("drc_violations", "wns_ns", "tns_ns"):
                if pm[forbidden_field] is not None:
                    raise ComparabilityViolationError(
                        f"Run '{rid}' at stage '{stage}' reported non-null '{forbidden_field}'; "
                        "higher-stage metrics cannot be fabricated at L0/L1."
                    )
        cm = rec["cost_metrics"]
        if cm["total_tokens"] is not None and cm["prompt_tokens"] is not None and cm["completion_tokens"] is not None:
            if cm["total_tokens"] != cm["prompt_tokens"] + cm["completion_tokens"]:
                raise ComparabilityViolationError(
                    f"Run '{rid}' token accounting mismatch: total={cm['total_tokens']} != "
                    f"prompt({cm['prompt_tokens']}) + completion({cm['completion_tokens']})"
                )
        comp = rec["compliance"]
        if comp["kb_citations_traceable"] > comp["kb_citations_total"]:
            raise ComparabilityViolationError(
                f"Run '{rid}' kb_citations_traceable ({comp['kb_citations_traceable']}) > total ({comp['kb_citations_total']})"
            )

    # Check balanced pairing across all 3 arms & repeat floor
    seen_keys: set[tuple[str, str, int]] = set()
    by_case_repeat: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
    cases_by_arm: dict[str, set[str]] = {a: set() for a in ARM_ORDER}
    repeats_by_arm_case: dict[tuple[str, str], list[int]] = {}

    for rec in records:
        key = (rec["arm_id"], rec["case_id"], rec["repeat_idx"])
        if key in seen_keys:
            raise ComparabilityViolationError(f"Duplicate (arm_id, case_id, repeat_idx): {key}")
        seen_keys.add(key)
        cases_by_arm[rec["arm_id"]].add(rec["case_id"])
        by_case_repeat.setdefault((rec["case_id"], rec["repeat_idx"]), {})[rec["arm_id"]] = rec
        repeats_by_arm_case.setdefault((rec["arm_id"], rec["case_id"]), []).append(rec["repeat_idx"])

    for arm in ARM_ORDER:
        if not cases_by_arm[arm]:
            raise ComparabilityViolationError(f"Missing runs for arm '{arm}'")
    if not (cases_by_arm[ARM_ORDER[0]] == cases_by_arm[ARM_ORDER[1]] == cases_by_arm[ARM_ORDER[2]]):
        raise ComparabilityViolationError("Arms do not cover identical holdout case sets.")

    for pair_key, arm_map in sorted(by_case_repeat.items()):
        if set(arm_map.keys()) != set(ARM_ORDER):
            raise ComparabilityViolationError(
                f"Unpaired repeat at (case_id, repeat_idx)={pair_key}: present={sorted(arm_map.keys())}"
            )
        seeds = {arm_map[a]["random_seed"] for a in ARM_ORDER}
        if len(seeds) != 1:
            raise ComparabilityViolationError(
                f"Random seed mismatch across arms for (case_id, repeat_idx)={pair_key}: {sorted(seeds)}"
            )

    min_repeats = protocol["controlled_invariants"]["min_repeats_per_arm"]
    if require_min_repeats:
        for (arm, cid), rlist in sorted(repeats_by_arm_case.items()):
            if len(rlist) < min_repeats:
                raise ComparabilityViolationError(
                    f"({arm}, {cid}) has {len(rlist)} repeats < required minimum {min_repeats}"
                )

    return {
        "all_invariants_passed": True,
        "data_provenance": next(iter(provenances)),
        "evaluation_stage": stage,
        "locked_model_id": next(iter(models)),
        "locked_tool_catalog_sha256": next(iter(tool_hashes)),
        "locked_budget": json.loads(next(iter(budgets))),
        "paired_strata_count": len(by_case_repeat),
        "cases_evaluated": sorted(cases_by_arm[ARM_ORDER[0]]),
        "min_repeats_enforced": require_min_repeats,
    }


def main() -> None:
    manifest_path = ROOT / "data/holdout_freeze_manifest_v1.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    protocol = build_ablation_protocol(manifest)
    out = ROOT / "data/ablation_protocol_v1.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(protocol, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved ablation protocol -> {out} (arms={len(protocol['arms'])}, metrics={len(protocol['metric_definitions'])})")


if __name__ == "__main__":
    main()
