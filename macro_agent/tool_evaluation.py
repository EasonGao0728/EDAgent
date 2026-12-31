"""Advisory measurement layer for generated tools and tiered EDA evidence.

Aggregates recorded Algorithm Agent artifacts, deterministic fixed-tool
baselines, native single-stage replay receipts, iEDA placement evolution
campaigns, and L1-L3 physical evidence into one quality/efficiency/cost
report. Read-only towards job and source artifacts; never runs models or
native EDA binaries. Acceptance stays with the host evaluator; this report
changes no delivery state.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import statistics
import tempfile
import time
from pathlib import Path

from .common import digest, read_json, write_json
from .evaluator import evaluate as host_evaluate
from .geometry import metrics as toy_metrics
from .placement_evaluation import assess_placement, placement_cost_summary, placement_report, proxy_ppa_fidelity, rank_fidelity

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = "tool-evaluation-v2"
VALIDATION_LEVEL = "toy_geometry_and_macro_center_proxy"
NATIVE_LEVEL = "native_single_stage_replay"
L1_LEVEL = "pin_hpwl_audit"
L2_LEVEL = "pre_route_quality_review"
L3_FULL_LEVEL = "full_backend_qualification"
PLACEMENT_LEVEL = "placement_postroute"
MIXED_LEVEL = "mixed_tiered_evidence"

LIMITATIONS = (
    "Snapshot proxy metrics only: macro-center HPWL on the request snapshot, "
    "not routed PPA. Cross-design reuse is certified only by an explicit retest "
    "record on a different design snapshot, never by the request-snapshot delivery. "
    "Advisory report; acceptance stays with the host evaluator."
)
PLACEMENT_SCOPE = (
    "Placement results use fixed single-TT post-route timing, vectorless power and "
    "LEF-based signal routing DRC. Ranking applies to this development design."
)

CASE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{2,80}$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


def _numbered(directory, pattern):
    files = []
    for path in directory.glob(pattern):
        suffix = path.stem.rsplit("-", 1)[-1]
        if suffix.isdigit():
            files.append((int(suffix), path))
    return [path for _, path in sorted(files)]


def _sum_known(values):
    known = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return round(sum(known), 4) if known else None


def _numeric_stats(values):
    known = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)]
    if not known:
        return None
    mean_v = statistics.mean(known)
    std_v = statistics.pstdev(known) if len(known) > 1 else 0.0
    return {
        "count": len(known),
        "mean": round(mean_v, 6),
        "std": round(std_v, 6),
        "min": round(min(known), 6),
        "max": round(max(known), 6),
        "median": round(statistics.median(known), 6),
    }


def _best_improvement(records):
    best = None
    for record in records or []:
        if not record.get("legal") or not record.get("improved"):
            continue
        before = (record.get("before") or {}).get("weighted_hpwl")
        after = (record.get("after") or {}).get("weighted_hpwl")
        ratio = (before - after) / before if isinstance(before, (int, float)) and before else None
        if ratio is not None and (best is None or ratio > best["improvement_ratio"]):
            best = {
                "before_weighted_hpwl": before,
                "after_weighted_hpwl": after,
                "improvement_ratio": round(ratio, 6),
            }
    return best


def _fixed_candidates(case, tool_id, target_ids, cap):
    target_set = set(target_ids)
    movable = [m for m in case.get("macros", []) if not m.get("fixed") and m.get("id") in target_set]
    count = 0
    if tool_id == "neighbor_v1":
        step = case["grid"] * 5
        for m in movable:
            for dx, dy in [(step, 0), (-step, 0), (0, step), (0, -step), (step, step), (-step, -step)]:
                if count >= cap:
                    return
                count += 1
                yield {"moves": [{"macro_id": m["id"], "x": m["x"] + dx, "y": m["y"] + dy}]}
    elif tool_id == "swap_v1":
        for i, a in enumerate(movable):
            for b in movable[i + 1:]:
                if count >= cap:
                    return
                count += 1
                yield {
                    "moves": [
                        {"macro_id": a["id"], "x": b["x"], "y": b["y"]},
                        {"macro_id": b["id"], "x": a["x"], "y": a["y"]},
                    ]
                }
    else:
        raise ValueError("unknown fixed baseline: " + str(tool_id))


def evaluate_fixed_baselines(case, target_ids, max_candidates=8):
    """Deterministic, read-only baseline evaluation on the same snapshot & budget."""
    if not isinstance(case, dict) or not target_ids:
        return None
    if case.get("adapter") == "toy":
        from .adapters.toy import validate_case
        case = validate_case(case)
    movable_ids = {m["id"] for m in case.get("macros", []) if not m.get("fixed")}
    scoped = [tid for tid in target_ids if tid in movable_ids]
    if not scoped:
        return None
    cap = max(1, int(max_candidates or 8))
    before_hpwl = toy_metrics(case)["weighted_hpwl"]
    rows = []
    best_baseline = None
    for tool_id in ("neighbor_v1", "swap_v1"):
        records = [host_evaluate(case, batch, scoped)[1]
                   for batch in _fixed_candidates(case, tool_id, scoped, cap)]
        legal = [r for r in records if r.get("legal")]
        best = _best_improvement(records)
        ratio = best["improvement_ratio"] if best else None
        after_hpwl = best["after_weighted_hpwl"] if best else before_hpwl
        row = {
            "tool_id": tool_id,
            "candidates": len(records),
            "legal_candidates": len(legal),
            "legality_rate": round(len(legal) / len(records), 4) if records else None,
            "improved": bool(best),
            "before_weighted_hpwl": before_hpwl,
            "after_weighted_hpwl": after_hpwl,
            "best_improvement_ratio": ratio,
        }
        rows.append(row)
        if ratio is not None and (best_baseline is None or ratio > best_baseline["best_improvement_ratio"]):
            best_baseline = {"tool_id": tool_id, "best_improvement_ratio": ratio}
    return {
        "scope": "same_snapshot_and_candidate_budget",
        "target_ids": scoped,
        "max_candidates": cap,
        "before_weighted_hpwl": before_hpwl,
        "baselines": rows,
        "best_baseline": best_baseline,
    }


def _attach_baseline_delta(baseline_comp, generated_ratio):
    if baseline_comp is None:
        return None
    best_base = baseline_comp.get("best_baseline")
    base_ratio = best_base["best_improvement_ratio"] if best_base else None
    delta = None
    beats_all = None
    if generated_ratio is not None and base_ratio is not None:
        delta = round(generated_ratio - base_ratio, 6)
        beats_all = generated_ratio > base_ratio + 1e-9
    elif generated_ratio is not None and base_ratio is None:
        delta = round(generated_ratio, 6)
        beats_all = generated_ratio > 0
    elif generated_ratio is None and base_ratio is not None:
        delta = round(-base_ratio, 6)
        beats_all = False
    return {
        **baseline_comp,
        "generated_best_improvement_ratio": generated_ratio,
        "delta_vs_best_baseline": delta,
        "beats_all_baselines": beats_all,
    }


def _infer_call_stages(directory, job, call_count):
    stages = {}
    for entry in job.get("history") or []:
        mc = entry.get("model_calls")
        src = entry.get("from")
        if isinstance(mc, int) and mc >= 1 and mc not in stages:
            if src == "requested":
                stages[mc] = "model_spec"
            elif src == "modeled":
                stages[mc] = "code_generation"
            elif src == "repair":
                stages[mc] = "repair"
    for idx in range(1, call_count + 1):
        if idx in stages:
            continue
        ctx_path = directory / f"context-{idx}.json"
        if ctx_path.is_file():
            try:
                ctx = read_json(ctx_path)
                sys_prompt = str(ctx.get("system") or "")
                inner = ctx.get("context") or {}
                if "ModelSpec" in sys_prompt and "Return source" not in sys_prompt:
                    stages[idx] = "model_spec"
                elif inner.get("previous_source"):
                    stages[idx] = "repair"
                else:
                    stages[idx] = "code_generation"
                continue
            except Exception:
                pass
        stages[idx] = "unspecified"
    return stages


def _summarize_generalization_by_case(retests):
    groups = {}
    order = []
    for item in retests:
        key = (item.get("case_id"), item.get("test_state_id"))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(item)
    summary = []
    for key in order:
        rows = groups[key]
        latest = rows[-1]
        ratios = []
        elapsed_vals = []
        seeds_set = set()
        for r in rows:
            stats = r.get("stats") or {}
            imp_stats = stats.get("improvement_ratio") or {}
            if isinstance(imp_stats.get("mean"), (int, float)):
                ratios.append(imp_stats["mean"])
            else:
                bi = r.get("best_improvement") or {}
                if isinstance(bi.get("improvement_ratio"), (int, float)):
                    ratios.append(bi["improvement_ratio"])
            if isinstance(r.get("elapsed_seconds"), (int, float)):
                elapsed_vals.append(r["elapsed_seconds"])
            if isinstance(r.get("seeds"), list):
                for s in r["seeds"]:
                    if isinstance(s, int):
                        seeds_set.add(s)
            elif isinstance(r.get("seed"), int):
                seeds_set.add(r["seed"])
        ratio_stats = _numeric_stats(ratios)
        elapsed_stats = _numeric_stats(elapsed_vals)
        certified_runs = sum(1 for r in rows if r.get("cross_design_reuse_certified"))
        base_comp = latest.get("baseline_comparison") or {}
        best_base = base_comp.get("best_baseline") or {}
        summary.append({
            "case_id": latest.get("case_id"),
            "test_state_id": latest.get("test_state_id"),
            "runs_count": len(rows),
            "certified_runs": certified_runs,
            "pass_rate": round(certified_runs / len(rows), 4),
            "latest_status": latest.get("status"),
            "latest_legal": bool(latest.get("legal")),
            "latest_improved": bool(latest.get("improved")),
            "latest_certified": bool(latest.get("cross_design_reuse_certified")),
            "latest_tested_at": latest.get("tested_at"),
            "best_improvement_ratio": ratio_stats["max"] if ratio_stats else None,
            "mean_improvement_ratio": ratio_stats["mean"] if ratio_stats else None,
            "std_improvement_ratio": ratio_stats["std"] if ratio_stats else None,
            "seeds_tested": sorted(seeds_set),
            "mean_sandbox_seconds": round(elapsed_stats["mean"], 4) if elapsed_stats else None,
            "missing_target_ids": latest.get("missing_target_ids") or [],
            "baseline_best_ratio": best_base.get("best_improvement_ratio"),
            "delta_vs_best_baseline": base_comp.get("delta_vs_best_baseline"),
        })
    return summary


def evaluate_request(directory):
    directory = Path(directory)
    job = read_json(directory / "job.json")
    request = job["request"]
    response_files = _numbered(directory, "response-*.json")
    stage_map = _infer_call_stages(directory, job, len(response_files))
    calls = []
    by_stage = {}
    for index, path in enumerate(response_files, start=1):
        usage = read_json(path).get("usage") or {}
        stage = stage_map.get(index, "unspecified")
        call_row = {
            "call": index,
            "stage": stage,
            "model": usage.get("model"),
            "prompt_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "total_tokens": usage.get("total_tokens"),
            "wall_seconds": usage.get("wall_seconds"),
        }
        calls.append(call_row)
        bucket = by_stage.setdefault(stage, {"calls": 0, "prompt": [], "output": [], "total": [], "wall": []})
        bucket["calls"] += 1
        bucket["prompt"].append(call_row["prompt_tokens"])
        bucket["output"].append(call_row["output_tokens"])
        bucket["total"].append(call_row["total_tokens"])
        bucket["wall"].append(call_row["wall_seconds"])
    staged_cost = {
        stage: {
            "calls": data["calls"],
            "prompt_tokens": _sum_known(data["prompt"]),
            "output_tokens": _sum_known(data["output"]),
            "total_tokens": _sum_known(data["total"]),
            "wall_seconds": _sum_known(data["wall"]),
        }
        for stage, data in by_stage.items()
    }

    attempts = []
    all_candidates = 0
    all_legal = 0
    best_overall = None
    for index, path in enumerate(_numbered(directory, "validation-*.json"), start=1):
        validation = read_json(path)
        records = validation.get("records") or []
        legal = [r for r in records if r.get("legal")]
        all_candidates += len(records)
        all_legal += len(legal)
        err_counts = {}
        for r in records:
            if not r.get("legal") and r.get("error"):
                msg = str(r["error"])[:120]
                err_counts[msg] = err_counts.get(msg, 0) + 1
        best_att = _best_improvement(records)
        if best_att and (best_overall is None or best_att["improvement_ratio"] > best_overall["improvement_ratio"]):
            best_overall = best_att
        attempts.append({
            "attempt": index,
            "execution_ok": bool(validation.get("execution_ok")),
            "legal": bool(validation.get("legal")),
            "improved": bool(validation.get("improved")),
            "candidates": len(records),
            "legal_candidates": len(legal),
            "legality_rate": round(len(legal) / len(records), 4) if records else None,
            "elapsed_seconds": validation.get("elapsed_seconds"),
            "generalization_tested": bool(validation.get("generalization_tested")),
            "best_improvement": best_att,
            "execution_error": validation.get("error"),
            "error_summary": sorted(err_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5],
        })

    latest = attempts[-1] if attempts else None
    latest_best = latest["best_improvement"] if latest else None
    latest_ratio = latest_best["improvement_ratio"] if latest_best else None
    best_ratio = best_overall["improvement_ratio"] if best_overall else None
    total_tokens = _sum_known([c["total_tokens"] for c in calls])
    tokens_per_percent = None
    if total_tokens is not None and best_ratio and best_ratio > 0:
        tokens_per_percent = round(total_tokens / (best_ratio * 100), 1)

    baseline_comparison = None
    snapshot_path = directory / "snapshot.json"
    if snapshot_path.is_file() and request.get("target_ids"):
        try:
            snapshot = read_json(snapshot_path)
            max_cand = (request.get("budget") or {}).get("max_candidates", 8)
            base_comp = evaluate_fixed_baselines(snapshot, request["target_ids"], max_candidates=max_cand)
            baseline_comparison = _attach_baseline_delta(base_comp, best_ratio)
        except Exception:
            baseline_comparison = None

    package = job.get("tool_package") or {}
    retests = []
    for path in _numbered(directory, "generalization-*.json"):
        g = read_json(path)
        records = g.get("records") or []
        legal = [r for r in records if r.get("legal")]
        best_gen = g.get("best_improvement") or _best_improvement(records)
        retests.append({
            "case_id": g.get("case_id"),
            "test_state_id": g.get("test_state_id"),
            "status": g.get("status"),
            "legal": bool(g.get("legal")),
            "improved": bool(g.get("improved")),
            "cross_design_reuse_certified": bool(g.get("cross_design_reuse_certified")),
            "elapsed_seconds": g.get("elapsed_seconds"),
            "missing_target_ids": g.get("missing_target_ids") or [],
            "tested_at": g.get("tested_at"),
            "seed": g.get("seed"),
            "seeds": g.get("seeds"),
            "stats": g.get("stats"),
            "candidates": len(records),
            "legal_candidates": len(legal),
            "legality_rate": round(len(legal) / len(records), 4) if records else None,
            "best_improvement": best_gen,
            "baseline_comparison": g.get("baseline_comparison"),
        })
    summary_by_case = _summarize_generalization_by_case(retests)

    return {
        "request_id": request["request_id"],
        "status": job["status"],
        "tool_id": package.get("tool_id"),
        "source_hash": package.get("source_hash"),
        "capability_gap": request.get("capability_gap"),
        "budget": request.get("budget"),
        "cost": {
            "model_calls": job.get("model_calls", 0),
            "code_attempts": job.get("code_attempts", 0),
            "prompt_tokens": _sum_known([c["prompt_tokens"] for c in calls]),
            "output_tokens": _sum_known([c["output_tokens"] for c in calls]),
            "total_tokens": total_tokens,
            "model_wall_seconds": _sum_known([c["wall_seconds"] for c in calls]),
            "by_stage": staged_cost,
            "calls": calls,
        },
        "efficiency": {
            "sandbox_seconds": _sum_known([a["elapsed_seconds"] for a in attempts]),
            "total_candidates": all_candidates,
            "total_legal_candidates": all_legal,
            "overall_legality_rate": round(all_legal / all_candidates, 4) if all_candidates else None,
        },
        "attempts": attempts,
        "latest_attempt": latest,
        "cost_effectiveness": {
            "best_improvement_ratio": best_ratio,
            "latest_improvement_ratio": latest_ratio,
            "tokens_per_improvement_percent": tokens_per_percent,
        },
        "baseline_comparison": baseline_comparison,
        "validation_level": VALIDATION_LEVEL,
        "generalization_tested": bool(retests) or bool(latest and latest["generalization_tested"]),
        "generalization": {
            "tested": bool(retests),
            "retests": retests,
            "summary_by_case": summary_by_case,
            "cross_design_reuse_certified": any(r["cross_design_reuse_certified"] for r in retests),
        },
    }


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sync_metadata(run):
    path = Path(run) / "receipt-sync.json"
    metadata = {}
    if not path.is_file():
        return metadata
    try:
        manifest = read_json(path)
    except Exception:
        return metadata
    tasks = manifest.get("tasks") if isinstance(manifest, dict) else None
    if not isinstance(tasks, dict):
        return metadata
    for task_id, entry in tasks.items():
        if not isinstance(entry, dict):
            continue
        for item in entry.get("items") or []:
            if isinstance(item, dict) and item.get("plan_id"):
                metadata[item["plan_id"]] = {"task_id": task_id, "case_id": entry.get("case_id")}
    return metadata


def _drc_delta_by_type(base_types, cand_types):
    if not isinstance(base_types, dict) or not isinstance(cand_types, dict):
        return None
    delta = {}
    for rule in sorted(set(base_types) | set(cand_types)):
        b_val = base_types.get(rule, 0)
        c_val = cand_types.get(rule, 0)
        if isinstance(b_val, int) and isinstance(c_val, int) and c_val != b_val:
            delta[rule] = c_val - b_val
    return delta


def _native_row(receipt, path, *, source, plan_id=None, experiment_id=None,
                case_id=None, task_id=None):
    stages = receipt.get("stages") or []
    native_sec = _sum_known([s.get("seconds") for s in stages])
    row = {
        "source": source,
        "status": receipt.get("status"),
        "scope": receipt.get("scope"),
        "factor": receipt.get("factor"),
        "baseline_reused": receipt.get("baseline_reused"),
        "production_modified": receipt.get("production_modified"),
        "sources_unchanged": receipt.get("sources_unchanged"),
        "native_seconds": native_sec,
        "stages": [
            {"stage": s.get("stage"), "seconds": s.get("seconds"), "returncode": s.get("returncode")}
            for s in stages
        ],
        "validation_level": NATIVE_LEVEL,
        "receipt_ref": str(path),
    }
    if plan_id is not None:
        row["plan_id"] = plan_id
    if experiment_id is not None:
        row["experiment_id"] = experiment_id
    if case_id is not None:
        row["case_id"] = case_id
    if task_id is not None:
        row["task_id"] = task_id
    if receipt.get("status") == "completed":
        baseline = receipt.get("baseline") or {}
        candidate = receipt.get("candidate") or {}
        base_drc = baseline.get("drc") or {}
        cand_drc = candidate.get("drc") or {}
        base_total = base_drc.get("total")
        cand_total = cand_drc.get("total")
        comparison = receipt.get("comparison") or {}
        row["baseline_drc_total"] = base_total
        row["candidate_drc_total"] = cand_total
        row["baseline_drc_by_type"] = base_drc.get("by_type")
        row["candidate_drc_by_type"] = cand_drc.get("by_type")
        if isinstance(base_total, int) and isinstance(cand_total, int):
            row["drc_delta_total"] = cand_total - base_total
            row["drc_delta_ratio"] = round((cand_total - base_total) / base_total, 4) if base_total else None
        else:
            row["drc_delta_total"] = None
            row["drc_delta_ratio"] = None
        row["drc_delta_by_type"] = _drc_delta_by_type(base_drc.get("by_type"), cand_drc.get("by_type"))
        row["regressed_rule_types"] = list(comparison.get("regressed_rule_types") or [])
        row["promotion_blockers"] = list(comparison.get("promotion_blockers") or [])
        route_budget = (candidate.get("resource_budget") or {}).get("route_seconds")
        row["route_budget_seconds"] = route_budget
        route_sec = candidate.get("seconds")
        if isinstance(route_budget, (int, float)) and route_budget > 0 and isinstance(route_sec, (int, float)):
            row["budget_utilization"] = round(route_sec / route_budget, 4)
        else:
            row["budget_utilization"] = None
        row["comparison"] = comparison
        artifact = Path(path).parent / "result" / "routed.def"
        expected = candidate.get("artifact_sha256")
        if artifact.is_file() and expected:
            row["artifact_verified"] = _sha256(artifact) == expected
            if not row["artifact_verified"]:
                row["integrity"] = "artifact_hash_mismatch"
        else:
            row["artifact_verified"] = None
            row["integrity"] = "archived_receipt_only"
    else:
        row["error"] = receipt.get("error")
    return row


def native_experiments(run):
    """Ingest reviewed native replay receipts; never launch native work."""
    rows = []
    run = Path(run)
    metadata = _sync_metadata(run)
    for path in sorted((run / "decision-experiments").glob("*/receipt.json")):
        receipt = read_json(path)
        plan_id = receipt.get("plan_id")
        meta = metadata.get(plan_id) or {}
        rows.append(_native_row(
            receipt, path, source="decision_experiment",
            plan_id=plan_id, case_id=meta.get("case_id"), task_id=meta.get("task_id"),
        ))
    for path in sorted((run / "native-experiments").glob("*/*/receipt.json")):
        receipt = read_json(path)
        rows.append(_native_row(
            receipt, path, source="archived_study",
            experiment_id=receipt.get("experiment_id"), case_id=receipt.get("case_id"),
        ))
    return rows


def _extract_l1_row(payload, path, *, fallback_case=None):
    audit = payload.get("hpwl_consistency") if isinstance(payload.get("hpwl_consistency"), dict) else payload
    if not isinstance(audit, dict):
        return None
    if not isinstance(audit.get("passed"), bool):
        return None
    if "native_dbu" not in audit and "independent_dbu" not in audit:
        return None
    meas = audit.get("measurement") if isinstance(audit.get("measurement"), dict) else {}
    case_id = (
        payload.get("case_id")
        or (payload.get("source") or {}).get("case_id")
        or audit.get("case_id")
        or fallback_case
    )
    return {
        "tier": "L1",
        "validation_level": L1_LEVEL,
        "case_id": case_id,
        "passed": audit["passed"],
        "native_dbu": audit.get("native_dbu"),
        "independent_dbu": audit.get("independent_dbu"),
        "difference_dbu": audit.get("difference_dbu"),
        "tolerance_dbu": audit.get("tolerance_dbu"),
        "hpwl_um": meas.get("hpwl_um"),
        "io_net_hpwl_dbu": meas.get("io_net_hpwl_dbu"),
        "instances": meas.get("instances"),
        "nets": meas.get("nets"),
        "standard_cell_area_um2": meas.get("standard_cell_area_um2"),
        "units": meas.get("units"),
        "scope": audit.get("scope"),
        "source_ref": str(path),
    }


def _extract_l2_row(payload, path, *, fallback_case=None):
    if not isinstance(payload, dict):
        return None
    if payload.get("schema_version") != "hold-cost-review-v1" and not isinstance(payload.get("candidates"), list):
        return None
    if not isinstance(payload.get("candidates"), list) or "status" not in payload:
        return None
    case_id = (
        payload.get("case_id")
        or (payload.get("source") or {}).get("case_id")
        or fallback_case
    )
    candidates = []
    for c in payload.get("candidates") or []:
        if not isinstance(c, dict):
            continue
        timing = c.get("timing") or {}
        meas = c.get("measurement") or {}
        candidates.append({
            "label": c.get("label"),
            "added_buffers": c.get("added_buffers"),
            "area_growth": round(c["area_growth"], 6) if isinstance(c.get("area_growth"), (int, float)) else None,
            "net_growth": round(c["net_growth"], 6) if isinstance(c.get("net_growth"), (int, float)) else None,
            "hpwl_change_um": round(c["hpwl_change_um"], 4) if isinstance(c.get("hpwl_change_um"), (int, float)) else None,
            "setup_worst_slack_ns": timing.get("max_worst_slack_ns"),
            "hold_worst_slack_ns": timing.get("min_worst_slack_ns"),
            "hold_tns_ns": timing.get("min_tns_ns"),
            "standard_cell_area_um2": meas.get("standard_cell_area_um2"),
            "eligible": bool(c.get("eligible")),
            "rejection_reasons": list(c.get("rejection_reasons") or []),
        })
    policy = payload.get("policy") or {}
    return {
        "tier": "L2",
        "validation_level": L2_LEVEL,
        "case_id": case_id,
        "status": payload.get("status"),
        "passed": bool(payload.get("passed")),
        "selected": payload.get("selected"),
        "routing_allowed": bool(payload.get("routing_allowed")),
        "signoff_clean": bool(payload.get("signoff_clean", False)),
        "production_replaced": bool(payload.get("production_replaced", False)),
        "baseline_preserved": payload.get("baseline_preserved"),
        "policy_version": policy.get("version") or payload.get("schema_version"),
        "candidate_count": len(candidates),
        "eligible_count": sum(1 for c in candidates if c["eligible"]),
        "candidates": candidates,
        "unknowns": list(payload.get("unknowns") or []),
        "source_scope": payload.get("source_scope") or (payload.get("source") or {}).get("scope"),
        "source_ref": str(path),
    }


def _extract_l3_row(payload, path, *, fallback_case=None):
    if not isinstance(payload, dict):
        return None
    # Pilot qualification format v1 (e.g. docs/pilot-s35932_nangate45_t.json)
    if isinstance(payload.get("case"), str) and isinstance(payload.get("completed"), list):
        routing = payload.get("routing") or {}
        drc_stage = payload.get("drc") or {}
        drc_info = drc_stage.get("drc") if isinstance(drc_stage.get("drc"), dict) else drc_stage
        timing = payload.get("timing") or {}
        gds = payload.get("gds_export") or {}
        readback = payload.get("routed_readback") or {}
        hashes = [
            payload.get("source_sha256"),
            routing.get("artifact_sha256"),
            drc_stage.get("artifact_sha256"),
            gds.get("artifact_sha256"),
            readback.get("artifact_sha256"),
        ]
        all_passed = all(
            bool(stage.get("passed"))
            for stage in (routing, drc_stage, timing, gds, readback)
            if stage
        )
        return {
            "tier": "L3",
            "validation_level": L3_FULL_LEVEL,
            "case_id": payload["case"],
            "method": payload.get("method") or "pilot_qualification",
            "status": "completed" if all_passed else "partial",
            "stages_completed": list(payload["completed"]),
            "stage_count": len(payload["completed"]),
            "hard_macros": payload.get("hard_macros"),
            "routing_passed": bool(routing.get("passed")),
            "routing_seconds": routing.get("seconds"),
            "drc_passed": bool(drc_stage.get("passed")),
            "drc_violations": drc_info.get("violation_count"),
            "drc_quality_clean": bool(drc_info.get("quality_clean", False)),
            "signoff_clean": bool(drc_info.get("signoff_clean", False)),
            "timing_passed": bool(timing.get("passed")),
            "gds_passed": bool(gds.get("passed")),
            "gds_bytes": gds.get("bytes"),
            "routed_readback_passed": bool(readback.get("passed")),
            "routed_readback_semantic_match": bool(readback.get("semantic_match")),
            "source_sha256": payload.get("source_sha256"),
            "artifact_hashes_present": all(isinstance(h, str) and bool(SHA256_RE.fullmatch(h)) for h in hashes if h is not None) and any(hashes),
            "source_ref": str(path),
        }
    # Pilot qualification format v2 (e.g. docs/pilot-tinyram.json)
    if isinstance(payload.get("case_id"), str) and isinstance(payload.get("completed_after_import"), list):
        stages = list(payload["completed_after_import"])
        hashes = [
            payload.get("original_netlist_sha256"),
            payload.get("final_def_sha256"),
            payload.get("final_gds_sha256"),
            payload.get("router_sha256"),
        ]
        readback_ok = bool(payload.get("routed_readback_equal"))
        return {
            "tier": "L3",
            "validation_level": L3_FULL_LEVEL,
            "case_id": payload["case_id"],
            "method": "macro_pilot_qualification",
            "status": "completed" if readback_ok and "routed_readback" in stages else "partial",
            "stages_completed": stages,
            "stage_count": len(stages),
            "hard_macros": payload.get("hard_macros"),
            "routing_passed": "routing" in stages,
            "routing_seconds": payload.get("native_routing_seconds"),
            "drc_passed": "drc" in stages,
            "drc_violations": payload.get("native_drc_count"),
            "drc_quality_clean": bool(payload.get("physical_quality_passed", False)),
            "signoff_clean": bool(payload.get("signoff_clean", False)),
            "timing_passed": "timing" in stages,
            "gds_passed": "gds_export" in stages and bool(payload.get("final_gds_sha256")),
            "gds_bytes": payload.get("gds_bytes"),
            "routed_readback_passed": readback_ok,
            "routed_readback_semantic_match": readback_ok,
            "source_sha256": payload.get("original_netlist_sha256"),
            "artifact_hashes_present": all(isinstance(h, str) and bool(SHA256_RE.fullmatch(h)) for h in hashes if h is not None) and any(hashes),
            "source_ref": str(path),
        }
    # Full-backend task.json format
    contract = payload.get("contract") if isinstance(payload.get("contract"), dict) else None
    results = payload.get("results") if isinstance(payload.get("results"), dict) else None
    if contract and results and contract.get("goal") == "full_backend":
        routing = results.get("routing") or {}
        drc_stage = results.get("drc") or {}
        drc_gate = drc_stage.get("drc_gate") or drc_stage.get("drc") or {}
        timing = results.get("timing") or {}
        gds = results.get("gds_export") or {}
        readback = results.get("routed_readback") or {}
        completed = [k for k, v in results.items() if isinstance(v, dict) and v.get("passed") is True]
        return {
            "tier": "L3",
            "validation_level": L3_FULL_LEVEL,
            "case_id": contract.get("case_id") or fallback_case,
            "method": "full_backend_task",
            "status": payload.get("status") or "unknown",
            "stages_completed": completed,
            "stage_count": len(completed),
            "hard_macros": contract.get("hard_macros"),
            "routing_passed": bool(routing.get("passed")),
            "routing_seconds": routing.get("seconds"),
            "drc_passed": bool(drc_stage.get("passed")),
            "drc_violations": drc_gate.get("violation_count"),
            "drc_quality_clean": bool(drc_gate.get("quality_clean", False)),
            "signoff_clean": bool(drc_gate.get("signoff_clean", False)),
            "timing_passed": bool(timing.get("passed")),
            "gds_passed": bool(gds.get("passed")),
            "gds_bytes": gds.get("bytes"),
            "routed_readback_passed": bool(readback.get("passed")),
            "routed_readback_semantic_match": bool(readback.get("semantic_match")),
            "source_sha256": (payload.get("final_def") or {}).get("sha256"),
            "artifact_hashes_present": bool((payload.get("final_def") or {}).get("sha256")),
            "source_ref": str(path),
        }
    return None


def _unwrap_imported(raw):
    if isinstance(raw, dict) and raw.get("schema_version") == "tiered-evidence-v1" and isinstance(raw.get("payload"), dict):
        return raw["payload"], raw.get("case_id")
    return raw, None


def tiered_evidence(run):
    """Ingest L1 (pin HPWL audit), L2 (pre-route quality gate), and L3 (full-backend) receipts."""
    run = Path(run)
    l1_rows, l2_rows, l3_rows = [], [], []
    seen_l1 = set()

    l1_candidates = [
        run / "quality-review-evidence.json",
        run / "hpwl-audit.json",
        run / "result" / "hpwl-audit.json",
        run / "quality-review.json",
        *sorted((run / "tiered-evidence").glob("l1-*.json")),
    ]
    for path in l1_candidates:
        if not path.is_file():
            continue
        try:
            raw, fallback_case = _unwrap_imported(read_json(path))
        except Exception:
            continue
        row = _extract_l1_row(raw, path, fallback_case=fallback_case)
        if row:
            sig = (row["case_id"], row["native_dbu"], row["independent_dbu"], row["passed"])
            if sig not in seen_l1:
                seen_l1.add(sig)
                l1_rows.append(row)

    l2_candidates = [
        run / "quality-review.json",
        run / "result" / "hold-review.json",
        *sorted((run / "tiered-evidence").glob("l2-*.json")),
    ]
    seen_l2 = set()
    for path in l2_candidates:
        if not path.is_file():
            continue
        try:
            raw, fallback_case = _unwrap_imported(read_json(path))
        except Exception:
            continue
        row = _extract_l2_row(raw, path, fallback_case=fallback_case)
        if row:
            sig = (row["case_id"], row["status"], row["selected"], row["candidate_count"])
            if sig not in seen_l2:
                seen_l2.add(sig)
                l2_rows.append(row)

    l3_candidates = [
        *sorted((run / "qualification").glob("*.json")),
        *sorted((run / "tiered-evidence").glob("l3-*.json")),
        *sorted(run.glob("pilot-*.json")),
        run / "task.json",
    ]
    seen_l3 = set()
    for path in l3_candidates:
        if not path.is_file():
            continue
        try:
            raw, fallback_case = _unwrap_imported(read_json(path))
        except Exception:
            continue
        row = _extract_l3_row(raw, path, fallback_case=fallback_case)
        if row:
            sig = (row["case_id"], row["source_sha256"], row["drc_violations"], row["stage_count"])
            if sig not in seen_l3:
                seen_l3.add(sig)
                l3_rows.append(row)

    return {
        "l1_pin_audits": l1_rows,
        "l2_quality_reviews": l2_rows,
        "l3_full_backend": l3_rows,
    }


def dispatch_reports(run):
    """Ingest read-only full-flow / layout dispatch reports from a run directory."""
    run = Path(run)
    candidates = [run / "dispatch-report.json", *sorted(run.glob("dispatch-*/dispatch-report.json"))]
    rows = []
    seen = set()
    for path in candidates:
        if not path.is_file():
            continue
        try:
            raw = read_json(path)
        except Exception:
            continue
        if not isinstance(raw, dict) or not isinstance(raw.get("plan"), dict) or not isinstance(raw.get("values"), dict):
            continue
        rid = raw.get("id") or path.parent.name
        if rid in seen:
            continue
        seen.add(rid)
        plan = raw["plan"]
        vals = raw["values"]
        ref = raw.get("reference") or plan.get("baseline") or {}
        deltas = {}
        for key in ("native_hpwl_um", "def_hpwl_um", "wire_um", "power_mw", "setup_wns", "hold_tns", "drc_count", "score"):
            if isinstance(vals.get(key), (int, float)) and isinstance(ref.get(key), (int, float)):
                deltas[key] = round(vals[key] - ref[key], 6)
        rows.append({
            "id": rid,
            "case_id": plan.get("case"),
            "family": plan.get("family"),
            "stages": len(plan.get("stages") or []),
            "values": {
                k: vals.get(k)
                for k in ("native_hpwl_um", "def_hpwl_um", "wire_um", "power_mw", "setup_wns", "setup_tns",
                          "hold_wns", "hold_tns", "cell_area_um2", "drc_count", "flow_s", "score")
                if vals.get(k) is not None
            },
            "deltas_vs_reference": deltas,
            "scope": raw.get("scope"),
            "source_ref": str(path),
        })
    return rows


def evolution_reports(run):
    """Ingest read-only placement evolution campaigns with cost ledger and proxy fidelity."""
    run = Path(run)
    candidates = [run / "evolution.json", *sorted(run.glob("evolution-*/evolution.json"))]
    rows = []
    seen = set()
    for path in candidates:
        if not path.is_file():
            continue
        try:
            raw = read_json(path)
        except Exception:
            continue
        if not isinstance(raw, dict) or not isinstance(raw.get("trials"), list) or not isinstance(raw.get("case"), dict):
            continue
        eid = raw.get("id") or path.parent.name
        if eid in seen:
            continue
        seen.add(eid)
        trials = raw["trials"]
        completed = [t for t in trials if isinstance(t, dict) and t.get("status") == "completed"]
        # Collect token usage from trial.usage and short-term reflection entries when present
        token_entries = []
        for t in trials:
            if isinstance(t, dict) and isinstance(t.get("usage"), dict):
                token_entries.append(t["usage"])
        for s in raw.get("short") or []:
            if isinstance(s, dict) and isinstance(s.get("usage"), dict):
                token_entries.append(s["usage"])
        total_tokens = _sum_known([
            u.get("total_tokens")
            if u.get("total_tokens") is not None
            else (
                u["prompt_tokens"] + u["output_tokens"]
                if isinstance(u.get("prompt_tokens"), (int, float)) and isinstance(u.get("output_tokens"), (int, float))
                else None
            )
            for u in token_entries
        ])
        prompt_tokens = _sum_known([u.get("prompt_tokens") for u in token_entries])
        output_tokens = _sum_known([u.get("output_tokens") for u in token_entries])
        flow_seconds = _sum_known([(t.get("values") or {}).get("flow_s") for t in completed])
        base_score = completed[0].get("score") if completed else None
        elite_slot = raw.get("elite")
        elite_trial = next((t for t in completed if t.get("slot") == elite_slot), None)
        if elite_trial is None and completed:
            scored = [t for t in completed if isinstance(t.get("score"), (int, float))]
            elite_trial = min(scored, key=lambda t: t["score"]) if scored else None
        best_score = elite_trial.get("score") if elite_trial else None
        qor_gain = (
            round((base_score - best_score) / base_score, 6)
            if isinstance(base_score, (int, float)) and base_score > 0 and isinstance(best_score, (int, float))
            else None
        )
        tokens_per_1pct = (
            round(total_tokens / (qor_gain * 100.0), 1)
            if total_tokens is not None and qor_gain is not None and qor_gain > 0
            else None
        )
        sec_per_1pct = (
            round(flow_seconds / (qor_gain * 100.0), 2)
            if flow_seconds is not None and qor_gain is not None and qor_gain > 0
            else None
        )
        # Proxy-vs-target fidelity across completed trials
        proxy_fidelity = None
        if len(completed) >= 2:
            hpwls = [(t.get("values") or {}).get("native_hpwl_um") for t in completed]
            scores = [t.get("score") for t in completed]
            wires = [(t.get("values") or {}).get("wire_um") for t in completed]
            comps = []
            for t_name, t_vals in (("qor_score", scores), ("wire_um", wires)):
                st = rank_fidelity(hpwls, t_vals)
                if st["status"] == "computed":
                    comps.append({"proxy_metric": "native_hpwl_um", "target_metric": t_name, "direction": "lower_is_better", **st})
            if comps:
                proxy_fidelity = {
                    "schema_version": "proxy-ppa-fidelity-v1",
                    "status": "computed",
                    "candidate_count": len(completed),
                    "comparisons": comps,
                }
        rows.append({
            "id": eid,
            "case_id": raw["case"].get("id"),
            "family": raw["case"].get("family"),
            "proposer": (raw.get("params") or {}).get("proposer"),
            "status": raw.get("status"),
            "rounds_requested": (raw.get("params") or {}).get("rounds"),
            "trials_total": len(trials),
            "trials_completed": len(completed),
            "elite": elite_slot,
            "cost_summary": {
                "proposal_calls": len(token_entries),
                "prompt_tokens": prompt_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total_tokens,
                "total_native_seconds": flow_seconds,
                "baseline_score": base_score,
                "best_score": best_score,
                "best_qor_gain_ratio": qor_gain,
                "tokens_per_1pct_qor_gain": tokens_per_1pct,
                "native_seconds_per_1pct_qor_gain": sec_per_1pct,
            },
            "proxy_fidelity": proxy_fidelity,
            "source_ref": str(path),
        })
    return rows


def import_tiered_evidence(run, tier, source_path, *, case_id=None, root=ROOT):
    """Register an archived verified L1/L2/L3 JSON receipt into a local run."""
    tier_norm = str(tier).strip().lower()
    if tier_norm not in ("l1", "l2", "l3"):
        raise ValueError("tier must be one of l1, l2, l3")
    runs_dir = (Path(root) / "runs").resolve()
    run = Path(run).resolve()
    if not run.is_dir():
        raise ValueError("run directory does not exist: " + str(run))
    if run == runs_dir or not run.is_relative_to(runs_dir):
        raise ValueError("run must be under project runs directory")
    if case_id is not None and not CASE_ID_RE.fullmatch(case_id):
        raise ValueError("invalid case_id")
    src = Path(source_path).resolve()
    if not src.is_file():
        raise ValueError("source evidence file does not exist: " + str(src))
    raw_bytes = src.read_bytes()
    try:
        payload = read_json(src)
    except Exception as exc:
        raise ValueError("source evidence is not valid JSON") from exc

    extractor = {"l1": _extract_l1_row, "l2": _extract_l2_row, "l3": _extract_l3_row}[tier_norm]
    parsed = extractor(payload, src, fallback_case=case_id)
    if parsed is None:
        raise ValueError(f"source file does not satisfy {tier_norm.upper()} evidence schema")

    resolved_case = case_id or parsed.get("case_id") or src.stem
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{resolved_case}-{src.stem}")[:80].strip("_")
    dest = run / "tiered-evidence" / f"{tier_norm}-{slug}.json"
    wrapper = {
        "schema_version": "tiered-evidence-v1",
        "tier": tier_norm.upper(),
        "case_id": resolved_case,
        "source_name": src.name,
        "source_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "payload": payload,
    }
    if dest.is_file():
        existing = read_json(dest)
        if digest(existing) != digest(wrapper):
            raise ValueError("TIERED_EVIDENCE_CONFLICT: existing local evidence differs")
        report = evaluate_run(run)
        return {
            "outcome": "up_to_date",
            "tier": tier_norm.upper(),
            "case_id": resolved_case,
            "destination": str(dest),
            "totals": report["totals"],
        }
    write_json(dest, wrapper)
    report = evaluate_run(run)
    return {
        "outcome": "imported",
        "tier": tier_norm.upper(),
        "case_id": resolved_case,
        "destination": str(dest),
        "totals": report["totals"],
    }


def _resolve_validation_scope(requests, native, tiered, placement=None, dispatch=None, evolution=None):
    levels = []
    notes = []
    has_l0 = bool(requests)
    has_l1 = bool(tiered["l1_pin_audits"])
    has_l2 = bool(tiered["l2_quality_reviews"])
    has_l3_replay = bool(native)
    has_l3_full = bool(tiered["l3_full_backend"])
    has_placement = placement is not None
    has_dispatch = bool(dispatch)
    has_evolution = bool(evolution)

    if has_l0:
        levels.append("L0_toy_macro_center_proxy")
        notes.append(
            "L0 snapshot proxy metrics are macro-center HPWL on the request snapshot, not routed PPA; "
            "cross-design reuse is certified only by an explicit retest record on a different design snapshot."
        )
    if has_l1:
        levels.append("L1_pin_hpwl_audit")
        notes.append("L1 integer-DBU pin HPWL checks placement wirelength consistency, not routed length or congestion.")
    if has_l2:
        levels.append("L2_pre_route_quality_review")
        notes.append("L2 pre-route quality review uses diagnostic no-SPEF STA and cost gates; post-route congestion/DRC remain unknown.")
    if has_l3_replay:
        levels.append("L3_native_single_stage_replay")
        notes.append("L3 native replay covers a frozen single-stage neighborhood, not a full-chip signoff claim.")
    if has_l3_full:
        levels.append("L3_full_backend_qualification")
        notes.append("L3 full-backend qualification records native DRC, timing diagnostics, GDS and DEF readback; diagnostic timing is not signoff.")
    if has_placement:
        levels.append("L3_placement_postroute")
        notes.append(PLACEMENT_SCOPE)
    if has_dispatch:
        levels.append("L3_stage_dispatch")
        notes.append("L3 stage dispatch reports reflect frozen tool selections and protocol scopes; compare DRC under matching checkers.")
    if has_evolution:
        levels.append("L3_placement_evolution")
        notes.append("Placement evolution scores are normalized to each task's selected seed under its measurement protocol.")

    active_kinds = sum([has_l0, has_l1, has_l2, has_l3_replay, has_l3_full, has_placement, has_dispatch, has_evolution])
    if active_kinds == 0:
        primary = VALIDATION_LEVEL
        limitations = LIMITATIONS
    elif active_kinds == 1:
        if has_l0:
            primary = VALIDATION_LEVEL
            limitations = LIMITATIONS
        elif has_placement:
            primary = PLACEMENT_LEVEL
            limitations = PLACEMENT_SCOPE
        elif has_l3_replay:
            primary = NATIVE_LEVEL
            limitations = " ".join(notes) + " Advisory report; acceptance stays with the host evaluator."
        elif has_l3_full:
            primary = L3_FULL_LEVEL
            limitations = " ".join(notes) + " Advisory report; acceptance stays with the host evaluator."
        elif has_dispatch:
            primary = "stage_dispatch"
            limitations = " ".join(notes) + " Advisory report; acceptance stays with the host evaluator."
        elif has_evolution:
            primary = "placement_evolution"
            limitations = " ".join(notes) + " Advisory report; acceptance stays with the host evaluator."
        elif has_l2:
            primary = L2_LEVEL
            limitations = " ".join(notes) + " Advisory report; acceptance stays with the host evaluator."
        else:
            primary = L1_LEVEL
            limitations = " ".join(notes) + " Advisory report; acceptance stays with the host evaluator."
    else:
        primary = PLACEMENT_LEVEL if has_placement and not (has_l1 or has_l2 or has_l3_full or has_dispatch or has_evolution) else MIXED_LEVEL
        limitations = " ".join(notes) + " Advisory report; acceptance stays with the host evaluator."

    return primary, levels, limitations


def _fmt(value, percent=False, signed=False):
    if value is None:
        return "n/a"
    if percent:
        return f"{value * 100:+.2f}%" if signed else f"{value * 100:.2f}%"
    if signed and isinstance(value, (int, float)):
        return f"{value:+}"
    return str(value)


def render_markdown(report, judgment=None):
    levels = report.get("validation_levels") or [report["validation_level"]]
    t = report["totals"]
    lines = [
        "# Generated tool evaluation",
        "",
        f"- Schema: `{report['schema_version']}` (advisory, no acceptance authority)",
        f"- Validation level: `{report['validation_level']}` (tiers: {', '.join(f'`{x}`' for x in levels) if levels else 'none'})",
        f"- Requests: {t['requests']} (delivered {t['delivered']}, failed {t['failed']})",
        f"- Total tokens: {_fmt(t['total_tokens'])}",
        f"- Tiered physical evidence: L1 audits {t.get('l1_audits', 0)}, L2 reviews {t.get('l2_reviews', 0)}, "
        f"L3 native replays {t['native_experiments']}, L3 full-backend {t.get('l3_qualifications', 0)}",
        "",
        "| Request | Status | Model calls | Code attempts | Tokens | Sandbox s | Legal rate | Best improvement | Vs baseline | Tokens / 1% improvement |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in report["requests"]:
        bc = r.get("baseline_comparison") or {}
        delta = bc.get("delta_vs_best_baseline")
        lines.append(
            "| {rid} | {status} | {mc} | {ca} | {tok} | {sec} | {leg} | {imp} | {dlt} | {tpp} |".format(
                rid=r["request_id"],
                status=r["status"],
                mc=r["cost"]["model_calls"],
                ca=r["cost"]["code_attempts"],
                tok=_fmt(r["cost"]["total_tokens"]),
                sec=_fmt(r["efficiency"]["sandbox_seconds"]),
                leg=_fmt(r["efficiency"].get("overall_legality_rate"), percent=True),
                imp=_fmt(r["cost_effectiveness"]["best_improvement_ratio"], percent=True),
                dlt=_fmt(delta, percent=True, signed=True),
                tpp=_fmt(r["cost_effectiveness"]["tokens_per_improvement_percent"]),
            )
        )

    baseline_rows = [(r["request_id"], r["baseline_comparison"]) for r in report["requests"] if r.get("baseline_comparison")]
    if baseline_rows:
        lines += [
            "",
            "## Same-snapshot fixed baseline comparison",
            "",
            "Deterministic fixed operators (`neighbor_v1`, `swap_v1`) scored by the trusted host evaluator on the exact same frozen snapshot, `target_ids`, and candidate budget.",
            "",
            "| Request | Operator | Candidates | Legal rate | Best improvement | Beats best baseline |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for rid, bc in baseline_rows:
            lines.append(
                "| {rid} | generated_tool | — | — | {imp} | {beats} |".format(
                    rid=rid,
                    imp=_fmt(bc.get("generated_best_improvement_ratio"), percent=True),
                    beats=_fmt(bc.get("beats_all_baselines")),
                )
            )
            for b in bc.get("baselines") or []:
                lines.append(
                    "| {rid} | `{tool}` | {cand} | {leg} | {imp} | baseline |".format(
                        rid=rid,
                        tool=b["tool_id"],
                        cand=b["candidates"],
                        leg=_fmt(b.get("legality_rate"), percent=True),
                        imp=_fmt(b.get("best_improvement_ratio"), percent=True),
                    )
                )

    lines += ["", "## Cross-design generalization retest", ""]
    summaries = [(r["request_id"], s) for r in report["requests"] for s in (r["generalization"].get("summary_by_case") or [])]
    if summaries:
        lines += [
            "Advisory retest of delivered tools on different design snapshots (deduplicated by case & snapshot hash); "
            "the main design is never modified. Certification is per retest record.",
            "",
            "| Request | Case | Runs (cert) | Seeds | Latest status | Certified | Best / Mean±Std HPWL | Mean sandbox s | Notes |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for rid, s in summaries:
            if s["best_improvement_ratio"] is not None:
                imp_str = f"{s['best_improvement_ratio'] * 100:.2f}% / {s['mean_improvement_ratio'] * 100:.2f}%±{s['std_improvement_ratio'] * 100:.2f}%"
            else:
                imp_str = "n/a"
            seeds_str = ",".join(str(x) for x in s["seeds_tested"]) if s["seeds_tested"] else "7"
            notes = (
                "missing: " + ", ".join(s["missing_target_ids"])
                if s["missing_target_ids"]
                else (
                    f"vs baseline {_fmt(s.get('delta_vs_best_baseline'), percent=True, signed=True)}"
                    if s.get("delta_vs_best_baseline") is not None
                    else "—"
                )
            )
            lines.append(
                f"| {rid} | {s['case_id']} | {s['runs_count']} ({s['certified_runs']}) | {seeds_str} | "
                f"{s['latest_status']} | {s['latest_certified']} | {imp_str} | {_fmt(s['mean_sandbox_seconds'])} | {notes} |"
            )
    else:
        lines.append("No cross-design retest records; delivery alone is not a reuse claim.")

    lines += ["", "## Native single-stage replay evidence", ""]
    native = report.get("native_experiments") or []
    if native:
        lines += [
            "Real iEDA metrics from reviewed experiment receipts; baseline reused, "
            "production untouched. Scope is the frozen experiment neighborhood, not the full chip.",
            "",
            "| Case | Plan / experiment | Status | Baseline DRC | Candidate DRC | Delta | Regressed rules | Native s | Improved | Artifact hash |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for n in native:
            comparison = n.get("comparison") or {}
            verified = n.get("artifact_verified")
            hash_state = ("verified" if verified else "MISMATCH") if verified is not None else "archived only"
            delta_str = _fmt(n.get("drc_delta_total"), signed=True)
            if n.get("drc_delta_ratio") is not None:
                delta_str += f" ({n['drc_delta_ratio'] * 100:+.1f}%)"
            regressed = ", ".join(n.get("regressed_rule_types") or []) or "none"
            lines.append(
                "| {case} | {plan} | {status} | {base} | {cand} | {delta} | {reg} | {sec} | {imp} | {hash} |".format(
                    case=_fmt(n.get("case_id")),
                    plan=n.get("plan_id") or n.get("experiment_id"),
                    status=n["status"],
                    base=_fmt(n.get("baseline_drc_total")),
                    cand=_fmt(n.get("candidate_drc_total")),
                    delta=delta_str,
                    reg=regressed,
                    sec=_fmt(n.get("native_seconds")),
                    imp=_fmt(comparison.get("experimental_improvement")),
                    hash=hash_state,
                )
            )
    else:
        lines.append("No native experiment receipts in this run.")

    tiered = report.get("tiered_evidence") or {}
    l1_rows = tiered.get("l1_pin_audits") or []
    l2_rows = tiered.get("l2_quality_reviews") or []
    l3_rows = tiered.get("l3_full_backend") or []
    if l1_rows or l2_rows or l3_rows:
        lines += ["", "## Tiered physical evidence (L1–L3)", ""]
        if l1_rows:
            lines += [
                "### L1 · Integer-DBU pin HPWL consistency audit",
                "",
                "| Case | Passed | Native DBU | Independent DBU | Diff DBU | HPWL (µm) | Instances | Nets |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
            for row in l1_rows:
                hpwl_um = f"{row['hpwl_um']:.3f}" if isinstance(row.get("hpwl_um"), (int, float)) else "n/a"
                lines.append(
                    f"| {_fmt(row.get('case_id'))} | {row['passed']} | {_fmt(row.get('native_dbu'))} | "
                    f"{_fmt(row.get('independent_dbu'))} | {_fmt(row.get('difference_dbu'))} | {hpwl_um} | "
                    f"{_fmt(row.get('instances'))} | {_fmt(row.get('nets'))} |"
                )
            lines.append("")
        if l2_rows:
            lines += [
                "### L2 · Pre-route timing & cost quality review",
                "",
                "| Case | Status | Passed | Selected | Routing allowed | Eligible / Candidates | Policy |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
            for row in l2_rows:
                lines.append(
                    f"| {_fmt(row.get('case_id'))} | {_fmt(row.get('status'))} | {row['passed']} | "
                    f"{_fmt(row.get('selected'))} | {row['routing_allowed']} | "
                    f"{row['eligible_count']} / {row['candidate_count']} | {_fmt(row.get('policy_version'))} |"
                )
            lines.append("")
        if l3_rows:
            lines += [
                "### L3 · Full-backend qualification",
                "",
                "| Case | Status | Macros | Stages | Route s | DRC violations | GDS bytes | DEF readback match | Hashes |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
            for row in l3_rows:
                lines.append(
                    f"| {_fmt(row.get('case_id'))} | {_fmt(row.get('status'))} | {_fmt(row.get('hard_macros'))} | "
                    f"{row['stage_count']} | {_fmt(row.get('routing_seconds'))} | {_fmt(row.get('drc_violations'))} | "
                    f"{_fmt(row.get('gds_bytes'))} | {row['routed_readback_semantic_match']} | "
                    f"{'present' if row.get('artifact_hashes_present') else 'missing'} |"
                )

    if judgment and judgment.get("status") == "completed":
        lines += [
            "",
            "## Advisory LLM judgment",
            "",
            f"Model: `{judgment.get('model')}` · advisory only, host rules clamped every verdict.",
            "",
            "| Request | Recommendation | Scope | Host clamped | Reason |",
            "| --- | --- | --- | --- | --- |",
        ]
        for v in judgment["verdicts"]:
            lines.append(
                f"| {v['request_id']} | {v['recommendation']} | {v.get('scope_note', '—')} | "
                f"{'yes' if v.get('host_clamped') else 'no'} | {v['reason']} |"
            )
        if judgment.get("host_clamps"):
            lines += ["", "Host clamp audit:"]
            for c in judgment["host_clamps"]:
                lines.append(f"- `{c.get('request_id')}`: `{c.get('from')}` → `{c.get('to')}` ({c.get('rule')})")
        lines += ["", judgment["summary"]]

    placement = report.get("placement")
    if placement:
        from .workbench_metrics import FIELDS, SRAM_SCOPE, candidate_metrics
        lines += [
            "",
            "## iEDA 布局测评",
            "",
            f"案例 `{placement['case']}`，按当前布线后协议重排的研发首选为 `{placement['best']}`。",
            "",
            SRAM_SCOPE,
            "",
            "| 候选 | iPL / DEF HPWL µm | 功耗 mW | Setup WNS / TNS ns | Hold WNS / TNS ns | 实例面积 µm² | 实布线 µm | 布线 DRC | 综合分 | 测后首选 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
        for c in placement["candidates"]:
            m = candidate_metrics(c)
            lines.append(
                f"| {c['slot']} | {m.get('native_hpwl_um', '未测')} / {m.get('def_hpwl_um', '未测')} | "
                f"{m['power_mw']:.5f} | {m['setup_wns']} / {m['setup_tns']} | "
                f"{m['hold_wns']} / {m['hold_tns']} | {m['cell_area_um2']:.4f} | "
                f"{m['wire_um']} | {m['drc_count']} | {c['score']:.7f} | {c['selection']['after']} |"
            )
        leader = next((c for c in placement["candidates"] if c["slot"] == placement["best"]), None)
        if leader:
            lines += ["", "### 研发首选的完整指标", "", "| 类别 | 指标 | 实测 | 单位 |", "|---|---|---:|---|"]
            result = candidate_metrics(leader)
            for key, name, unit, group in FIELDS:
                value = result.get(key)
                lines.append(f"| {group} | {name} | {value if value is not None else '未测'} | {unit} |")
        cost = placement.get("cost_summary")
        if cost:
            lines += [
                "",
                "### 布局演化性价比账本",
                "",
                "| 候选数 | 提案调用 | 总 Token | 宏/标准单元原生耗时 (s) | 最佳 QoR 增益 | 每 1% 增益 Token | 每 1% 增益原生耗时 (s) |",
                "|---:|---:|---:|---:|---:|---:|---:|",
                f"| {cost['candidate_count']} | {cost['proposal_calls']} | {_fmt(cost.get('total_tokens'))} | "
                f"{_fmt(cost.get('total_native_seconds'))} | {_fmt(cost.get('best_qor_gain_ratio'), percent=True)} | "
                f"{_fmt(cost.get('tokens_per_1pct_qor_gain'))} | {_fmt(cost.get('native_seconds_per_1pct_qor_gain'))} |",
            ]
        fidelity = placement.get("proxy_fidelity") or {}
        if fidelity.get("comparisons"):
            lines += [
                "",
                "### 代理指标 vs 布线后 PPA 排序保真度",
                "",
                "| 代理指标 | 布线后目标 | N | Spearman ρ | Kendall τ-b | Top-1 命中 | Top-3 命中率 |",
                "|---|---|---:|---:|---:|---|---:|",
            ]
            for row in fidelity["comparisons"]:
                lines.append(
                    f"| `{row['proxy_metric']}` | `{row['target_metric']}` | {row['n']} | "
                    f"{_fmt(row.get('spearman_rho'))} | {_fmt(row.get('kendall_tau_b'))} | "
                    f"{_fmt(row.get('top_1_match'))} | {_fmt(row.get('top_3_hit_rate'), percent=True)} |"
                )

    dispatch_rows = report.get("dispatch_runs") or []
    if dispatch_rows:
        lines += [
            "",
            "## Full-flow / stage dispatch reports",
            "",
            "| Dispatch ID | Case | Family | Stages | HPWL (µm) | Wire (µm) | DRC | Flow s | Score |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for d in dispatch_rows:
            v = d.get("values") or {}
            lines.append(
                f"| {d['id']} | {_fmt(d.get('case_id'))} | {_fmt(d.get('family'))} | {d.get('stages', 0)} | "
                f"{_fmt(v.get('native_hpwl_um'))} | {_fmt(v.get('wire_um'))} | {_fmt(v.get('drc_count'))} | "
                f"{_fmt(v.get('flow_s'))} | {_fmt(v.get('score'))} |"
            )

    evo_rows = report.get("evolution_runs") or []
    if evo_rows:
        lines += [
            "",
            "## Placement evolution cost & fidelity summary",
            "",
            "| Evolution ID | Case | Proposer | Status | Trials | Elite | QoR gain | Total tokens | Native s | Tokens / 1% |",
            "| --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: |",
        ]
        for e in evo_rows:
            cs = e.get("cost_summary") or {}
            lines.append(
                f"| {e['id']} | {_fmt(e.get('case_id'))} | {_fmt(e.get('proposer'))} | {_fmt(e.get('status'))} | "
                f"{e.get('trials_completed', 0)}/{e.get('trials_total', 0)} | {_fmt(e.get('elite'))} | "
                f"{_fmt(cs.get('best_qor_gain_ratio'), percent=True)} | {_fmt(cs.get('total_tokens'))} | "
                f"{_fmt(cs.get('total_native_seconds'))} | {_fmt(cs.get('tokens_per_1pct_qor_gain'))} |"
            )

    lines += ["", "## Limitations", "", report["limitations"], ""]
    return "\n".join(lines)


def evaluate_run(run):
    run = Path(run).resolve()
    if not run.is_dir():
        raise ValueError("run directory does not exist: " + str(run))
    requests = [
        evaluate_request(p.parent)
        for p in sorted((run / "algorithm").glob("req_*/job.json"))
    ]
    native = native_experiments(run)
    tiered = tiered_evidence(run)
    placement = placement_report(run)
    dispatch = dispatch_reports(run)
    evolution = evolution_reports(run)
    primary_level, levels, limitations = _resolve_validation_scope(
        requests, native, tiered, placement, dispatch, evolution
    )
    totals = {
        "requests": len(requests),
        "delivered": sum(r["status"] == "delivered" for r in requests),
        "failed": sum(r["status"] == "failed" for r in requests),
        "model_calls": sum(r["cost"]["model_calls"] for r in requests),
        "code_attempts": sum(r["cost"]["code_attempts"] for r in requests),
        "total_tokens": _sum_known([r["cost"]["total_tokens"] for r in requests]),
        "native_experiments": len(native),
        "l1_audits": len(tiered["l1_pin_audits"]),
        "l2_reviews": len(tiered["l2_quality_reviews"]),
        "l3_qualifications": len(tiered["l3_full_backend"]),
        "dispatch_runs": len(dispatch),
        "evolution_runs": len(evolution),
    }
    report = {
        "schema_version": SCHEMA_VERSION,
        "advisory": True,
        "generated_at": time.time(),
        "run": str(run),
        "validation_level": primary_level,
        "validation_levels": levels,
        "totals": totals,
        "requests": requests,
        "native_experiments": native,
        "tiered_evidence": tiered,
        "dispatch_runs": dispatch,
        "evolution_runs": evolution,
        "limitations": limitations,
    }
    if placement is not None:
        report["placement"] = placement
        report["totals"]["placement_candidates"] = len(placement["candidates"])
    judgment_path = run / "tool-judgment.json"
    judgment = None
    if judgment_path.exists():
        stored = read_json(judgment_path)
        if stored.get("report_hash") == report_hash(report):
            judgment = stored
    # Overlapping desktop refreshes must not share a temporary filename or
    # expose a partially written report to the run list.
    with tempfile.TemporaryDirectory(dir=run) as tmp:
        for name, content in (
            ("tool-evaluation.md", render_markdown(report, judgment)),
            ("tool-evaluation.json", json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"),
        ):
            file = Path(tmp) / name
            file.write_text(content, encoding="utf-8")
            file.replace(run / name)
    return report


def report_hash(report):
    return digest({k: v for k, v in report.items() if k != "generated_at"})
