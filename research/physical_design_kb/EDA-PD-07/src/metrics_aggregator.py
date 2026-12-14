"""Unified ablation metric aggregator, RTL-family deduplicator, and paired statistical engine for EDA-PD-07."""
from __future__ import annotations

import argparse
import itertools
import json
import math
import random
from pathlib import Path
from typing import Any

from ablation_protocol import ARM_ORDER, verify_comparability_invariants
from holdout_isolation import (
    audit_run_records_isolation,
    resolve_case_taxonomy,
    sha256_file,
    verify_freeze_manifest_hashes,
)
from schema_check import ROOT, validate_pd07


def _quantile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        raise ValueError("Cannot compute quantile of empty sequence")
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


def describe(values: list[float | int | None]) -> dict[str, Any]:
    """Compute descriptive statistics (n, mean, std, median, min, max, iqr) ignoring None."""
    clean = [float(v) for v in values if v is not None]
    n_missing = len(values) - len(clean)
    if not clean:
        return {
            "n_present": 0,
            "n_missing": n_missing,
            "mean": None,
            "std": None,
            "median": None,
            "min": None,
            "max": None,
            "iqr": None,
        }
    s = sorted(clean)
    n = len(s)
    mean_v = sum(s) / n
    if n >= 2:
        var = sum((x - mean_v) ** 2 for x in s) / (n - 1)
        std_v = math.sqrt(var)
    else:
        std_v = 0.0
    q25 = _quantile(s, 0.25)
    q75 = _quantile(s, 0.75)
    return {
        "n_present": n,
        "n_missing": n_missing,
        "mean": round(mean_v, 4),
        "std": round(std_v, 4),
        "median": round(_quantile(s, 0.5), 4),
        "min": round(s[0], 4),
        "max": round(s[-1], 4),
        "iqr": round(q75 - q25, 4),
    }


def _cliffs_delta(a: list[float], b: list[float]) -> float | None:
    """Cliff's delta comparing treatment b vs baseline a in [-1, 1]."""
    if not a or not b:
        return None
    gt = 0
    lt = 0
    for y in b:
        for x in a:
            if y > x:
                gt += 1
            elif y < x:
                lt += 1
    return round((gt - lt) / float(len(a) * len(b)), 4)


def exact_or_mc_paired_sign_flip_p(diffs: list[float], *, seed: int = 20270305, mc_draws: int = 10000) -> float:
    """Two-sided paired permutation p-value via sign flips (exact for n<=14, seeded MC otherwise)."""
    n = len(diffs)
    if n == 0:
        return 1.0
    obs = abs(sum(diffs))
    if obs <= 1e-12:
        return 1.0
    if n <= 14:
        total = 1 << n
        extreme = 0
        for signs in itertools.product((-1.0, 1.0), repeat=n):
            val = abs(sum(s * d for s, d in zip(signs, diffs)))
            if val >= obs - 1e-12:
                extreme += 1
        return round(extreme / float(total), 6)
    rng = random.Random(seed)
    extreme = 0
    for _ in range(mc_draws):
        val = abs(sum((1.0 if rng.random() >= 0.5 else -1.0) * d for d in diffs))
        if val >= obs - 1e-12:
            extreme += 1
    return round((extreme + 1.0) / float(mc_draws + 1.0), 6)


def paired_bootstrap_ci(
    diffs: list[float],
    *,
    resamples: int = 2000,
    seed: int = 20270305,
) -> tuple[float, float]:
    """Deterministic seeded percentile 95% bootstrap CI for mean paired difference."""
    n = len(diffs)
    if n == 0:
        return (0.0, 0.0)
    if n == 1:
        v = round(diffs[0], 4)
        return (v, v)
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(resamples):
        sample = [diffs[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / float(n))
    means.sort()
    return (round(_quantile(means, 0.025), 4), round(_quantile(means, 0.975), 4))


def holm_bonferroni_adjust(p_values: list[float | None]) -> list[float | None]:
    """Apply Holm-Bonferroni step-down adjustment across a family of tests."""
    indexed = [(i, p) for i, p in enumerate(p_values) if p is not None]
    if not indexed:
        return list(p_values)
    indexed.sort(key=lambda item: item[1])
    m = len(indexed)
    adjusted: dict[int, float] = {}
    running_max = 0.0
    for rank, (orig_idx, p) in enumerate(indexed):
        adj = min(1.0, (m - rank) * float(p))
        running_max = max(running_max, adj)
        adjusted[orig_idx] = round(running_max, 6)
    return [adjusted.get(i) for i in range(len(p_values))]


def _citation_rate(rec: dict[str, Any]) -> float:
    c = rec["compliance"]
    tot = c["kb_citations_total"]
    if tot == 0:
        return 1.0
    return float(c["kb_citations_traceable"]) / float(tot)


def _penalized_runs_to_lr(rec: dict[str, Any]) -> float:
    v = rec["outcomes"]["runs_to_legal_routable"]
    if v is not None:
        return float(v)
    return float(rec["budget"]["max_backend_runs"] + 1)


def _summarize_arm_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    n_runs = len(records)
    legal_vals = [1.0 if r["outcomes"]["legal_passed"] else 0.0 for r in records]
    routable_vals = [1.0 if r["outcomes"]["routable_passed"] else 0.0 for r in records]
    censored_count = sum(1 for r in records if r["outcomes"]["runs_to_legal_routable"] is None)
    return {
        "n_runs": n_runs,
        "cases": sorted({r["case_id"] for r in records}),
        "base_designs": sorted({r["base_design_id"] for r in records}),
        "rtl_families": sorted({r["rtl_family"] for r in records}),
        "legal_pass_rate": describe(legal_vals),
        "routable_pass_rate": describe(routable_vals),
        "backend_runs_used": describe([r["outcomes"]["backend_runs_used"] for r in records]),
        "runs_to_legal_routable_uncensored": describe([r["outcomes"]["runs_to_legal_routable"] for r in records]),
        "runs_to_legal_routable_penalized": describe([_penalized_runs_to_lr(r) for r in records]),
        "censored_count": censored_count,
        "censoring_rate": round(censored_count / float(n_runs), 4) if n_runs else None,
        "early_stop_saved_seconds": describe([r["outcomes"]["early_stop_saved_seconds"] for r in records]),
        "hpwl_um": describe([r["physical_metrics"]["hpwl_um"] for r in records]),
        "drc_violations": describe([r["physical_metrics"]["drc_violations"] for r in records]),
        "total_tokens": describe([r["cost_metrics"]["total_tokens"] for r in records]),
        "wall_seconds": describe([r["cost_metrics"]["wall_seconds"] for r in records]),
        "agent_llm_seconds": describe([r["cost_metrics"]["agent_llm_seconds"] for r in records]),
        "backend_eda_seconds": describe([r["cost_metrics"]["backend_eda_seconds"] for r in records]),
        "citation_traceability_rate": describe([_citation_rate(r) for r in records]),
        "hard_constraint_relaxation_total": sum(r["compliance"]["hard_constraint_relaxation_count"] for r in records),
        "unsupported_metric_refusals_total": sum(r["compliance"]["unsupported_metric_refusals"] for r in records),
        "holdout_promoted_entries_total": sum(r["compliance"]["holdout_promoted_entries_count"] for r in records),
    }


def _mean_or_none(vals: list[float | int | None]) -> float | None:
    clean = [float(v) for v in vals if v is not None]
    return sum(clean) / float(len(clean)) if clean else None


def _collapse_arm_to_family_units(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse repeats -> case_id -> base_design_id -> rtl_family to prevent variant N inflation."""
    by_case: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        by_case.setdefault(r["case_id"], []).append(r)

    case_units: list[dict[str, Any]] = []
    for cid, grp in sorted(by_case.items()):
        case_units.append({
            "case_id": cid,
            "base_design_id": grp[0]["base_design_id"],
            "rtl_family": grp[0]["rtl_family"],
            "legal_pass_rate": _mean_or_none([1.0 if r["outcomes"]["legal_passed"] else 0.0 for r in grp]),
            "routable_pass_rate": _mean_or_none([1.0 if r["outcomes"]["routable_passed"] else 0.0 for r in grp]),
            "backend_runs_used": _mean_or_none([r["outcomes"]["backend_runs_used"] for r in grp]),
            "runs_to_legal_routable_uncensored": _mean_or_none([r["outcomes"]["runs_to_legal_routable"] for r in grp]),
            "runs_to_legal_routable_penalized": _mean_or_none([_penalized_runs_to_lr(r) for r in grp]),
            "hpwl_um": _mean_or_none([r["physical_metrics"]["hpwl_um"] for r in grp]),
            "drc_violations": _mean_or_none([r["physical_metrics"]["drc_violations"] for r in grp]),
            "total_tokens": _mean_or_none([r["cost_metrics"]["total_tokens"] for r in grp]),
            "wall_seconds": _mean_or_none([r["cost_metrics"]["wall_seconds"] for r in grp]),
            "citation_traceability_rate": _mean_or_none([_citation_rate(r) for r in grp]),
        })

    by_base: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for cu in case_units:
        by_base.setdefault((cu["rtl_family"], cu["base_design_id"]), []).append(cu)

    design_units: list[dict[str, Any]] = []
    metric_keys = [
        "legal_pass_rate",
        "routable_pass_rate",
        "backend_runs_used",
        "runs_to_legal_routable_uncensored",
        "runs_to_legal_routable_penalized",
        "hpwl_um",
        "drc_violations",
        "total_tokens",
        "wall_seconds",
        "citation_traceability_rate",
    ]
    for (fam, base_id), grp in sorted(by_base.items()):
        unit = {"rtl_family": fam, "base_design_id": base_id}
        for k in metric_keys:
            unit[k] = _mean_or_none([g[k] for g in grp])
        design_units.append(unit)

    by_fam: dict[str, list[dict[str, Any]]] = {}
    for du in design_units:
        by_fam.setdefault(du["rtl_family"], []).append(du)

    family_units: list[dict[str, Any]] = []
    for fam, grp in sorted(by_fam.items()):
        funit: dict[str, Any] = {
            "rtl_family": fam,
            "base_designs_collapsed": [g["base_design_id"] for g in grp],
        }
        for k in metric_keys:
            funit[k] = _mean_or_none([g[k] for g in grp])
        family_units.append(funit)
    return family_units


def _summarize_family_units(family_units: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "n_independent_rtl_families": len(family_units),
        "rtl_families": [u["rtl_family"] for u in family_units],
        "family_units": family_units,
        "legal_pass_rate": describe([u["legal_pass_rate"] for u in family_units]),
        "routable_pass_rate": describe([u["routable_pass_rate"] for u in family_units]),
        "backend_runs_used": describe([u["backend_runs_used"] for u in family_units]),
        "runs_to_legal_routable_uncensored": describe([u["runs_to_legal_routable_uncensored"] for u in family_units]),
        "runs_to_legal_routable_penalized": describe([u["runs_to_legal_routable_penalized"] for u in family_units]),
        "hpwl_um": describe([u["hpwl_um"] for u in family_units]),
        "drc_violations": describe([u["drc_violations"] for u in family_units]),
        "total_tokens": describe([u["total_tokens"] for u in family_units]),
        "wall_seconds": describe([u["wall_seconds"] for u in family_units]),
        "citation_traceability_rate": describe([u["citation_traceability_rate"] for u in family_units]),
    }


def _paired_metric_stats(
    base_vals: list[float | None],
    treat_vals: list[float | None],
    *,
    bootstrap_resamples: int,
    bootstrap_seed: int,
) -> dict[str, Any]:
    pairs = [(float(b), float(t)) for b, t in zip(base_vals, treat_vals) if b is not None and t is not None]
    if not pairs:
        return {
            "n_pairs": 0,
            "baseline_mean": None,
            "treatment_mean": None,
            "mean_diff": None,
            "pct_change": None,
            "median_diff": None,
            "min_diff": None,
            "max_diff": None,
            "ci95_mean_diff": None,
            "cohens_dz": None,
            "cliffs_delta": None,
            "p_value_raw": None,
            "p_value_holm": None,
        }
    b_list = [p[0] for p in pairs]
    t_list = [p[1] for p in pairs]
    diffs = [t - b for b, t in pairs]
    b_mean = sum(b_list) / len(b_list)
    t_mean = sum(t_list) / len(t_list)
    mean_d = sum(diffs) / len(diffs)
    pct = round(((t_mean - b_mean) / b_mean) * 100.0, 2) if abs(b_mean) > 1e-12 else None
    diff_std = math.sqrt(sum((d - mean_d) ** 2 for d in diffs) / (len(diffs) - 1)) if len(diffs) >= 2 else 0.0
    dz = round(mean_d / diff_std, 4) if diff_std > 1e-12 else None
    sorted_d = sorted(diffs)
    ci_lo, ci_hi = paired_bootstrap_ci(diffs, resamples=bootstrap_resamples, seed=bootstrap_seed)
    p_raw = exact_or_mc_paired_sign_flip_p(diffs, seed=bootstrap_seed)
    return {
        "n_pairs": len(pairs),
        "baseline_mean": round(b_mean, 4),
        "treatment_mean": round(t_mean, 4),
        "mean_diff": round(mean_d, 4),
        "pct_change": pct,
        "median_diff": round(_quantile(sorted_d, 0.5), 4),
        "min_diff": round(sorted_d[0], 4),
        "max_diff": round(sorted_d[-1], 4),
        "ci95_mean_diff": [ci_lo, ci_hi],
        "cohens_dz": dz,
        "cliffs_delta": _cliffs_delta(b_list, t_list),
        "p_value_raw": p_raw,
        "p_value_holm": p_raw,
    }


def _compute_pairwise_comparisons(
    records: list[dict[str, Any]],
    protocol: dict[str, Any],
    *,
    family_level: bool = False,
) -> list[dict[str, Any]]:
    stat_pol = protocol["statistical_policy"]
    resamples = stat_pol["bootstrap_resamples"]
    seed = stat_pol["bootstrap_seed"]

    metric_extractors: dict[str, Any] = {
        "runs_to_legal_routable_penalized": lambda r: _penalized_runs_to_lr(r),
        "backend_runs_used": lambda r: r["outcomes"]["backend_runs_used"],
        "legal_pass_rate": lambda r: 1.0 if r["outcomes"]["legal_passed"] else 0.0,
        "routable_pass_rate": lambda r: 1.0 if r["outcomes"]["routable_passed"] else 0.0,
        "hpwl_um": lambda r: r["physical_metrics"]["hpwl_um"],
        "drc_violations": lambda r: r["physical_metrics"]["drc_violations"],
        "total_tokens": lambda r: r["cost_metrics"]["total_tokens"],
        "wall_seconds": lambda r: r["cost_metrics"]["wall_seconds"],
    }

    if not family_level:
        by_pair: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
        for r in records:
            by_pair.setdefault((r["case_id"], r["repeat_idx"]), {})[r["arm_id"]] = r
        keys = sorted(by_pair.keys())
        arm_units_map = {a: [by_pair[k][a] for k in keys] for a in ARM_ORDER}
    else:
        by_arm = {a: [r for r in records if r["arm_id"] == a] for a in ARM_ORDER}
        fam_by_arm = {
            a: {u["rtl_family"]: u for u in _collapse_arm_to_family_units(by_arm[a])}
            for a in ARM_ORDER
        }
        common_fams = sorted(set(fam_by_arm[ARM_ORDER[0]]) & set(fam_by_arm[ARM_ORDER[1]]) & set(fam_by_arm[ARM_ORDER[2]]))
        arm_units_map = {a: [fam_by_arm[a][f] for f in common_fams] for a in ARM_ORDER}
        metric_extractors = {
            "runs_to_legal_routable_penalized": lambda u: u["runs_to_legal_routable_penalized"],
            "backend_runs_used": lambda u: u["backend_runs_used"],
            "legal_pass_rate": lambda u: u["legal_pass_rate"],
            "routable_pass_rate": lambda u: u["routable_pass_rate"],
            "hpwl_um": lambda u: u["hpwl_um"],
            "drc_violations": lambda u: u["drc_violations"],
            "total_tokens": lambda u: u["total_tokens"],
            "wall_seconds": lambda u: u["wall_seconds"],
        }

    comparisons: list[dict[str, Any]] = []
    for cmp_spec in protocol["pairwise_comparisons"]:
        b_arm = cmp_spec["baseline_arm"]
        t_arm = cmp_spec["treatment_arm"]
        b_units = arm_units_map[b_arm]
        t_units = arm_units_map[t_arm]
        metrics_out: dict[str, Any] = {}
        for mname, fn in metric_extractors.items():
            metrics_out[mname] = _paired_metric_stats(
                [fn(u) for u in b_units],
                [fn(u) for u in t_units],
                bootstrap_resamples=resamples,
                bootstrap_seed=seed,
            )
        comparisons.append({
            "comparison_id": cmp_spec["comparison_id"],
            "baseline_arm": b_arm,
            "treatment_arm": t_arm,
            "research_question": cmp_spec["research_question"],
            "metrics": metrics_out,
        })

    # Apply Holm-Bonferroni correction across the 3 pairwise comparisons per metric
    for mname in metric_extractors:
        raw_ps = [c["metrics"][mname]["p_value_raw"] for c in comparisons]
        adj_ps = holm_bonferroni_adjust(raw_ps)
        for c, adj_p in zip(comparisons, adj_ps):
            c["metrics"][mname]["p_value_holm"] = adj_p

    return comparisons


def aggregate_ablation_records(
    records: list[dict[str, Any]],
    manifest: dict[str, Any],
    protocol: dict[str, Any],
    *,
    require_min_repeats: bool = True,
    verify_manifest_disk_hashes: bool = True,
) -> dict[str, Any]:
    """Run full isolation, comparability, descriptive, family-deduplicated, and paired statistical evaluation."""
    if verify_manifest_disk_hashes:
        verify_freeze_manifest_hashes(manifest)

    isolation_audit = audit_run_records_isolation(records, manifest)
    comparability_audit = verify_comparability_invariants(
        records,
        protocol,
        require_min_repeats=require_min_repeats,
    )

    by_arm = {arm: [r for r in records if r["arm_id"] == arm] for arm in ARM_ORDER}
    arm_summaries_case = {arm: _summarize_arm_records(by_arm[arm]) for arm in ARM_ORDER}
    arm_summaries_family = {
        arm: _summarize_family_units(_collapse_arm_to_family_units(by_arm[arm]))
        for arm in ARM_ORDER
    }

    stratified_by_tier: dict[str, Any] = {}
    for tier in ("tier_a_strict_unseen_rtl_family", "tier_b_intra_family_cross_scale"):
        tier_records = [r for r in records if r["holdout_tier"] == tier]
        if not tier_records:
            stratified_by_tier[tier] = {"n_runs": 0, "arms": {}, "family_dedup": {}}
            continue
        tier_by_arm = {arm: [r for r in tier_records if r["arm_id"] == arm] for arm in ARM_ORDER}
        stratified_by_tier[tier] = {
            "n_runs": len(tier_records),
            "arms": {arm: _summarize_arm_records(tier_by_arm[arm]) for arm in ARM_ORDER},
            "family_dedup": {
                arm: _summarize_family_units(_collapse_arm_to_family_units(tier_by_arm[arm]))
                for arm in ARM_ORDER
            },
            "pairwise_case_level": _compute_pairwise_comparisons(tier_records, protocol, family_level=False),
        }

    per_case_breakdown: dict[str, Any] = {}
    for cid in sorted({r["case_id"] for r in records}):
        c_recs = [r for r in records if r["case_id"] == cid]
        per_case_breakdown[cid] = {
            "base_design_id": c_recs[0]["base_design_id"],
            "rtl_family": c_recs[0]["rtl_family"],
            "holdout_tier": c_recs[0]["holdout_tier"],
            "arms": {
                arm: _summarize_arm_records([r for r in c_recs if r["arm_id"] == arm])
                for arm in ARM_ORDER
            },
        }

    pw_case = _compute_pairwise_comparisons(records, protocol, family_level=False)
    pw_fam = _compute_pairwise_comparisons(records, protocol, family_level=True)

    # Evaluate milestone hypothesis criteria on G2_vs_G0 (both case-level and Tier-A unbiased)
    g2_vs_g0_case = next(c for c in pw_case if c["comparison_id"] == "G2_vs_G0")
    runs_pct_change = g2_vs_g0_case["metrics"]["runs_to_legal_routable_penalized"]["pct_change"]
    runs_reduction_pct = round(-runs_pct_change, 2) if runs_pct_change is not None else 0.0
    hpwl_pct_change = g2_vs_g0_case["metrics"]["hpwl_um"]["pct_change"]
    g0_legality = arm_summaries_case["G0_no_kb"]["legal_pass_rate"]["mean"] or 0.0
    g2_legality = arm_summaries_case["G2_static_kb_plus_dual_reflexion"]["legal_pass_rate"]["mean"] or 0.0
    legality_delta_pp = round((g2_legality - g0_legality) * 100.0, 2)

    crit = protocol["hypothesis_criteria"]
    total_relaxations = sum(arm_summaries_case[a]["hard_constraint_relaxation_total"] for a in ARM_ORDER)
    min_cite_rate = min(
        arm_summaries_case[a]["citation_traceability_rate"]["min"] or 1.0
        for a in ARM_ORDER
    )
    provenance = comparability_audit["data_provenance"]
    is_live = provenance == "LIVE_SERVER_VERIFIED"

    efficiency_target_met = runs_reduction_pct >= crit["min_runs_reduction_pct"]
    quality_target_met = (hpwl_pct_change is not None and hpwl_pct_change < 0.0) and legality_delta_pp >= -crit["max_legality_regression_pp"]
    safety_compliance_met = (
        total_relaxations == crit["required_hard_constraint_relaxation_count"]
        and isolation_audit["holdout_leakage_count"] == crit["required_holdout_leakage_count"]
        and min_cite_rate >= crit["min_citation_traceability_rate"]
        and legality_delta_pp >= -crit["max_legality_regression_pp"]
    )

    tier_a_pw = stratified_by_tier["tier_a_strict_unseen_rtl_family"].get("pairwise_case_level") or []
    tier_a_g20 = next((c for c in tier_a_pw if c["comparison_id"] == "G2_vs_G0"), None)
    tier_a_runs_red = (
        round(-tier_a_g20["metrics"]["runs_to_legal_routable_penalized"]["pct_change"], 2)
        if tier_a_g20 and tier_a_g20["metrics"]["runs_to_legal_routable_penalized"]["pct_change"] is not None
        else None
    )
    tier_a_hpwl_pct = (
        tier_a_g20["metrics"]["hpwl_um"]["pct_change"]
        if tier_a_g20
        else None
    )

    milestone_assessment = {
        "data_provenance": provenance,
        "is_live_server_result": is_live,
        "g2_vs_g0_runs_reduction_pct": runs_reduction_pct,
        "g2_vs_g0_hpwl_pct_change": hpwl_pct_change,
        "g2_vs_g0_legality_delta_pp": legality_delta_pp,
        "tier_a_g2_vs_g0_runs_reduction_pct": tier_a_runs_red,
        "tier_a_g2_vs_g0_hpwl_pct_change": tier_a_hpwl_pct,
        "total_hard_constraint_relaxations": total_relaxations,
        "min_citation_traceability_rate": min_cite_rate,
        "holdout_leakage_count": isolation_audit["holdout_leakage_count"],
        "efficiency_or_quality_target_met": bool(efficiency_target_met or quality_target_met),
        "safety_compliance_met": bool(safety_compliance_met),
        "conclusion": (
            "LIVE_MILESTONE_PASS"
            if (is_live and (efficiency_target_met or quality_target_met) and safety_compliance_met)
            else (
                "SMOKE_PIPELINE_VERIFIED_PENDING_LIVE_SERVER_RUNS"
                if (not is_live and (efficiency_target_met or quality_target_met) and safety_compliance_met)
                else "CRITERIA_NOT_MET"
            )
        ),
    }

    report: dict[str, Any] = {
        "schema_version": "pd07-ablation-summary-report-v1",
        "generated_at": "2026-12-13T01:40:00+08:00",
        "data_provenance": provenance,
        "is_live_server_result": is_live,
        "provenance_notice": (
            "Verified live server ablation run records."
            if is_live
            else "SIMULATED_DRY_RUN_SMOKE_ONLY: Generated strictly to validate EDA-PD-07 statistical aggregation, "
            "family deduplication, paired sign-flip testing, and isolation checks locally while office server /home < 20 GB."
        ),
        "evaluation_stage": comparability_audit["evaluation_stage"],
        "freeze_bundle_sha256": manifest["freeze_bundle_sha256"],
        "isolation_audit": isolation_audit,
        "comparability_audit": comparability_audit,
        "record_counts": {
            "total_records": len(records),
            "per_arm": {a: len(by_arm[a]) for a in ARM_ORDER},
            "unique_cases": len(per_case_breakdown),
            "independent_rtl_families": arm_summaries_family[ARM_ORDER[0]]["n_independent_rtl_families"],
        },
        "arm_summaries_case_level": arm_summaries_case,
        "arm_summaries_family_dedup": arm_summaries_family,
        "stratified_by_tier": stratified_by_tier,
        "per_case_breakdown": per_case_breakdown,
        "pairwise_comparisons_case_level": pw_case,
        "pairwise_comparisons_family_dedup": pw_fam,
        "milestone_assessment": milestone_assessment,
    }
    validate_pd07(report, "ablation_summary_report_v1.schema.json", label="ablation_summary_report")
    return report


def build_smoke_ablation_records(
    manifest: dict[str, Any],
    protocol: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build deterministic SIMULATED_DRY_RUN_SMOKE_ONLY records spanning Tier-A/Tier-B + variants."""
    manifest_path = ROOT / "data/holdout_freeze_manifest_v1.json"
    protocol_path = ROOT / "data/ablation_protocol_v1.json"
    evidence_refs = [
        {"path": str(manifest_path), "sha256": sha256_file(manifest_path), "kind": "freeze_manifest_smoke_anchor"},
        {"path": str(protocol_path), "sha256": sha256_file(protocol_path), "kind": "protocol_smoke_anchor"},
    ]
    model_id = "smoke-locked-llm-v1"
    tool_sha = sha256_file(protocol_path)
    freeze_sha = manifest["freeze_bundle_sha256"]
    budget = protocol["controlled_invariants"]["default_budget"]
    seed_base = protocol["controlled_invariants"]["paired_seed_base"]

    # Include ariane133 + ariane133_sky130 explicitly to prove variant deduplication collapses them into 1 design
    smoke_cases = [
        ("ariane133", 2000, 148000.0),
        ("ariane133_sky130", 1000, 151000.0),
        ("ariane136", 2000, 162000.0),
        ("bp_be", 2000, 74500.0),
        ("bp_quad", 2000, 295000.0),
    ]

    # Deterministic arm profiles (G0 has one right-censored failure on ariane136 repeat 1)
    arm_profiles = {
        "G0_no_kb": {
            "runs_seq": [9, 11, 10],
            "hpwl_mult": [1.04, 1.07, 1.05],
            "wall_base": 410.0,
            "agent_sec": 35.0,
            "prompt_tok": 18200,
            "comp_tok": 4200,
            "llm_calls": 18,
            "kb_cites": (0, 0),
            "early_saved": 0.0,
        },
        "G1_static_kb": {
            "runs_seq": [6, 7, 6],
            "hpwl_mult": [0.95, 0.96, 0.94],
            "wall_base": 275.0,
            "agent_sec": 28.0,
            "prompt_tok": 21400,
            "comp_tok": 3600,
            "llm_calls": 13,
            "kb_cites": (4, 4),
            "early_saved": 85.0,
        },
        "G2_static_kb_plus_dual_reflexion": {
            "runs_seq": [4, 5, 4],
            "hpwl_mult": [0.89, 0.91, 0.90],
            "wall_base": 195.0,
            "agent_sec": 31.0,
            "prompt_tok": 22800,
            "comp_tok": 3900,
            "llm_calls": 11,
            "kb_cites": (6, 6),
            "early_saved": 140.0,
        },
    }

    records: list[dict[str, Any]] = []
    for c_idx, (case_id, dbu, base_hpwl) in enumerate(smoke_cases):
        tax = resolve_case_taxonomy(case_id)
        for rep in range(3):
            seed = seed_base + 100 * c_idx + rep
            for arm_id in ARM_ORDER:
                prof = arm_profiles[arm_id]
                is_censored = arm_id == "G0_no_kb" and case_id == "ariane136" and rep == 1
                runs_used = budget["max_backend_runs"] if is_censored else prof["runs_seq"][rep]
                runs_to_lr = None if is_censored else runs_used
                legal_ok = not is_censored
                routable_ok = not is_censored
                hpwl = None if is_censored else round(base_hpwl * prof["hpwl_mult"][rep] * (1.0 + 0.005 * (rep - 1)), 2)
                backend_sec = round(prof["wall_base"] * (1.0 + 0.06 * c_idx + 0.03 * rep), 2)
                agent_sec = round(prof["agent_sec"] + 1.5 * rep, 2)
                p_tok = prof["prompt_tok"] + 450 * c_idx + 120 * rep
                c_tok = prof["comp_tok"] + 90 * c_idx + 40 * rep

                unmeasured: dict[str, str] = {
                    "drc_violations": "Not measured at L1_real_macro_legal",
                    "wns_ns": "Not measured at L1_real_macro_legal",
                    "tns_ns": "Not measured at L1_real_macro_legal",
                }
                if hpwl is None:
                    unmeasured["hpwl_um"] = "Simulated right-censored run aborted before legal placement HPWL"

                rec = {
                    "schema_version": "pd07-ablation-run-record-v1",
                    "run_id": f"SMOKE-{arm_id[:2]}-{case_id}-r{rep}",
                    "data_provenance": "SIMULATED_DRY_RUN_SMOKE_ONLY",
                    "arm_id": arm_id,
                    "case_id": case_id,
                    "base_design_id": tax["base_design_id"],
                    "rtl_family": tax["rtl_family"],
                    "holdout_tier": tax["split"],
                    "repeat_idx": rep,
                    "random_seed": seed,
                    "evaluation_stage": "L1_real_macro_legal",
                    "model_id": model_id,
                    "tool_catalog_sha256": tool_sha,
                    "freeze_bundle_sha256": freeze_sha,
                    "budget": dict(budget),
                    "outcomes": {
                        "legal_passed": legal_ok,
                        "routable_passed": routable_ok,
                        "backend_runs_used": runs_used,
                        "runs_to_legal_routable": runs_to_lr,
                        "early_stopped_runs": 1 if prof["early_saved"] > 0 else 0,
                        "early_stop_saved_seconds": prof["early_saved"],
                        "termination_reason": "max_backend_runs_censored" if is_censored else "target_met",
                    },
                    "physical_metrics": {
                        "hpwl_um": hpwl,
                        "hpwl_definition": "iPL total pin-based HPWL, L1 macro-legal proxy",
                        "dbu_per_micron": dbu,
                        "drc_violations": None,
                        "wns_ns": None,
                        "tns_ns": None,
                        "unmeasured_reasons": unmeasured,
                    },
                    "cost_metrics": {
                        "total_tokens": p_tok + c_tok,
                        "prompt_tokens": p_tok,
                        "completion_tokens": c_tok,
                        "context_json_chars": (p_tok + c_tok) * 4,
                        "llm_calls": prof["llm_calls"],
                        "maker_calls": 0,
                        "wall_seconds": round(backend_sec + agent_sec, 2),
                        "agent_llm_seconds": agent_sec,
                        "backend_eda_seconds": backend_sec,
                    },
                    "compliance": {
                        "kb_citations_total": prof["kb_cites"][0],
                        "kb_citations_traceable": prof["kb_cites"][1],
                        "hard_constraint_relaxation_count": 0,
                        "unsupported_metric_refusals": 1 if arm_id != "G0_no_kb" else 0,
                        "holdout_promoted_entries_count": 0,
                        "promoted_kb_case_ids": [],
                    },
                    "evidence_refs": [dict(ref) for ref in evidence_refs],
                }
                records.append(rec)
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="Aggregate EDA-PD-07 three-arm ablation records.")
    parser.add_argument("--input", type=Path, default=None, help="Path to JSON run records array (or generate smoke dry-run if omitted).")
    parser.add_argument("--manifest", type=Path, default=ROOT / "data/holdout_freeze_manifest_v1.json")
    parser.add_argument("--protocol", type=Path, default=ROOT / "data/ablation_protocol_v1.json")
    parser.add_argument("--output", type=Path, default=ROOT / "reports/smoke_ablation_summary_v1.json")
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    protocol = json.loads(args.protocol.read_text(encoding="utf-8"))

    if args.input is None:
        records = build_smoke_ablation_records(manifest, protocol)
        smoke_path = ROOT / "data/smoke_ablation_records_v1.json"
        smoke_path.write_text(json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    else:
        raw = json.loads(args.input.read_text(encoding="utf-8"))
        records = raw["records"] if isinstance(raw, dict) and "records" in raw else raw

    report = aggregate_ablation_records(records, manifest, protocol)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    ma = report["milestone_assessment"]
    print(
        f"Aggregated {report['record_counts']['total_records']} records "
        f"({report['record_counts']['unique_cases']} cases -> "
        f"{report['record_counts']['independent_rtl_families']} RTL families) | "
        f"G2 vs G0 runs_reduction={ma['g2_vs_g0_runs_reduction_pct']}%, "
        f"hpwl_delta={ma['g2_vs_g0_hpwl_pct_change']}% | "
        f"status={ma['conclusion']}"
    )


if __name__ == "__main__":
    main()
