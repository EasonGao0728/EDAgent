"""Advisory measurement layer for generated tools.

Aggregates recorded Algorithm Agent artifacts into a quality/efficiency/cost
report. Read-only towards job artifacts; never runs models or generated code.
Acceptance stays with the host evaluator; this report changes no delivery state.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
import time
from pathlib import Path

from .common import digest, read_json

from .placement_evaluation import assess_placement, placement_report

SCHEMA_VERSION = "tool-evaluation-v1"
VALIDATION_LEVEL = "toy_geometry_and_macro_center_proxy"
NATIVE_LEVEL = "native_single_stage_replay"
LIMITATIONS = ("Snapshot proxy metrics only: macro-center HPWL on the request snapshot, "
               "not routed PPA. Cross-design reuse is certified only by an explicit retest "
               "record on a different design snapshot, never by the request-snapshot delivery. "
               "Advisory report; acceptance stays with the host evaluator.")


def _replace_report(source, target):
    """Keep the atomic rename when a concurrent Windows refresh holds the target."""
    for attempt in range(5):
        try:
            source.replace(target)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 4:
                raise
            time.sleep(0.005 * 2**attempt)


def _numbered(directory, pattern):
    files = []
    for path in directory.glob(pattern):
        suffix = path.stem.rsplit("-", 1)[-1]
        if suffix.isdigit():
            files.append((int(suffix), path))
    return [path for _, path in sorted(files)]


def _sum_known(values):
    known = [v for v in values if isinstance(v, (int, float))]
    return round(sum(known), 4) if known else None


def _best_improvement(records):
    best = None
    for record in records:
        if not record.get("legal") or not record.get("improved"):
            continue
        before = record["before"]["weighted_hpwl"]
        after = record["after"]["weighted_hpwl"]
        ratio = (before - after) / before if before else None
        if ratio is not None and (best is None or ratio > best["improvement_ratio"]):
            best = {"before_weighted_hpwl": before, "after_weighted_hpwl": after,
                    "improvement_ratio": round(ratio, 6)}
    return best


def evaluate_request(directory):
    directory = Path(directory)
    job = read_json(directory / "job.json")
    request = job["request"]
    calls = []
    for index, path in enumerate(_numbered(directory, "response-*.json"), start=1):
        usage = read_json(path).get("usage") or {}
        calls.append({"call": index, "model": usage.get("model"),
                      "prompt_tokens": usage.get("prompt_tokens"),
                      "output_tokens": usage.get("output_tokens"),
                      "total_tokens": usage.get("total_tokens"),
                      "wall_seconds": usage.get("wall_seconds")})
    attempts = []
    for index, path in enumerate(_numbered(directory, "validation-*.json"), start=1):
        validation = read_json(path)
        records = validation.get("records") or []
        legal = [r for r in records if r.get("legal")]
        attempts.append({"attempt": index,
                         "execution_ok": bool(validation.get("execution_ok")),
                         "legal": bool(validation.get("legal")),
                         "improved": bool(validation.get("improved")),
                         "candidates": len(records),
                         "legal_candidates": len(legal),
                         "elapsed_seconds": validation.get("elapsed_seconds"),
                         "generalization_tested": bool(validation.get("generalization_tested")),
                         "best_improvement": _best_improvement(records)})
    latest = attempts[-1] if attempts else None
    best = latest["best_improvement"] if latest else None
    best_ratio = best["improvement_ratio"] if best else None
    total_tokens = _sum_known([c["total_tokens"] for c in calls])
    tokens_per_percent = None
    if total_tokens is not None and best_ratio and best_ratio > 0:
        tokens_per_percent = round(total_tokens / (best_ratio * 100), 1)
    package = job.get("tool_package") or {}
    retests = []
    for path in _numbered(directory, "generalization-*.json"):
        g = read_json(path)
        retests.append({"case_id": g.get("case_id"), "test_state_id": g.get("test_state_id"),
                        "status": g.get("status"), "legal": bool(g.get("legal")),
                        "improved": bool(g.get("improved")),
                        "cross_design_reuse_certified": bool(g.get("cross_design_reuse_certified")),
                        "elapsed_seconds": g.get("elapsed_seconds"),
                        "missing_target_ids": g.get("missing_target_ids") or []})
    return {"request_id": request["request_id"],
            "status": job["status"],
            "tool_id": package.get("tool_id"),
            "source_hash": package.get("source_hash"),
            "capability_gap": request.get("capability_gap"),
            "budget": request.get("budget"),
            "cost": {"model_calls": job.get("model_calls", 0),
                     "code_attempts": job.get("code_attempts", 0),
                     "prompt_tokens": _sum_known([c["prompt_tokens"] for c in calls]),
                     "output_tokens": _sum_known([c["output_tokens"] for c in calls]),
                     "total_tokens": total_tokens,
                     "model_wall_seconds": _sum_known([c["wall_seconds"] for c in calls]),
                     "calls": calls},
            "efficiency": {"sandbox_seconds": _sum_known([a["elapsed_seconds"] for a in attempts])},
            "attempts": attempts,
            "latest_attempt": latest,
            "cost_effectiveness": {"best_improvement_ratio": best_ratio,
                                   "tokens_per_improvement_percent": tokens_per_percent},
            "validation_level": VALIDATION_LEVEL,
            "generalization_tested": bool(retests) or bool(latest and latest["generalization_tested"]),
            "generalization": {"tested": bool(retests), "retests": retests,
                               "cross_design_reuse_certified": any(r["cross_design_reuse_certified"] for r in retests)}}


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def native_experiments(run):
    """Ingest reviewed single-stage replay receipts; never launch native work."""
    rows = []
    for path in sorted((Path(run) / "decision-experiments").glob("*/receipt.json")):
        receipt = read_json(path)
        stages = receipt.get("stages") or []
        row = {"plan_id": receipt.get("plan_id"),
               "status": receipt.get("status"),
               "scope": receipt.get("scope"),
               "factor": receipt.get("factor"),
               "baseline_reused": receipt.get("baseline_reused"),
               "production_modified": receipt.get("production_modified"),
               "sources_unchanged": receipt.get("sources_unchanged"),
               "native_seconds": _sum_known([s.get("seconds") for s in stages]),
               "stages": [{"stage": s.get("stage"), "seconds": s.get("seconds"),
                           "returncode": s.get("returncode")} for s in stages],
               "validation_level": NATIVE_LEVEL,
               "receipt_ref": str(path)}
        if receipt.get("status") == "completed":
            baseline = receipt.get("baseline") or {}
            candidate = receipt.get("candidate") or {}
            row["baseline_drc_total"] = (baseline.get("drc") or {}).get("total")
            row["candidate_drc_total"] = (candidate.get("drc") or {}).get("total")
            row["comparison"] = receipt.get("comparison")
            artifact = path.parent / "result" / "routed.def"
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
        rows.append(row)
    return rows


def _fmt(value, percent=False):
    if value is None:
        return "n/a"
    if percent:
        return f"{value * 100:.2f}%"
    return str(value)


def render_markdown(report, judgment=None):
    lines = ["# Generated tool evaluation", "",
             f"- Schema: `{report['schema_version']}` (advisory, no acceptance authority)",
             f"- Validation level: `{report['validation_level']}`",
             f"- Requests: {report['totals']['requests']} "
             f"(delivered {report['totals']['delivered']}, failed {report['totals']['failed']})",
             f"- Total tokens: {_fmt(report['totals']['total_tokens'])}", "",
             "| Request | Status | Model calls | Code attempts | Tokens | Sandbox s | Best improvement | Tokens / 1% improvement |",
             "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in report["requests"]:
        lines.append("| {rid} | {status} | {mc} | {ca} | {tok} | {sec} | {imp} | {tpp} |".format(
            rid=r["request_id"], status=r["status"],
            mc=r["cost"]["model_calls"], ca=r["cost"]["code_attempts"],
            tok=_fmt(r["cost"]["total_tokens"]), sec=_fmt(r["efficiency"]["sandbox_seconds"]),
            imp=_fmt(r["cost_effectiveness"]["best_improvement_ratio"], percent=True),
            tpp=_fmt(r["cost_effectiveness"]["tokens_per_improvement_percent"])))
    lines += ["", "## Native single-stage replay evidence", ""]
    native = report.get("native_experiments") or []
    if native:
        lines += ["Real iEDA metrics from reviewed experiment receipts; baseline reused, "
                  "production untouched. Scope is the frozen experiment neighborhood, not the full chip.", "",
                  "| Plan | Status | Baseline DRC | Candidate DRC | Native s | Improved | Artifact hash |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for n in native:
            comparison = n.get("comparison") or {}
            verified = n.get("artifact_verified")
            hash_state = ("verified" if verified else "MISMATCH") if verified is not None else "archived only"
            lines.append("| {plan} | {status} | {base} | {cand} | {sec} | {imp} | {hash} |".format(
                plan=n["plan_id"], status=n["status"],
                base=_fmt(n.get("baseline_drc_total")), cand=_fmt(n.get("candidate_drc_total")),
                sec=_fmt(n.get("native_seconds")),
                imp=_fmt(comparison.get("experimental_improvement")), hash=hash_state))
    else:
        lines.append("No native experiment receipts in this run.")
    lines += ["", "## Cross-design generalization retest", ""]
    retests = [(r["request_id"], g) for r in report["requests"] for g in r["generalization"]["retests"]]
    if retests:
        lines += ["Advisory retest of delivered tools on a different design snapshot; "
                  "the main design is never modified. Certification is per retest record.", "",
                  "| Request | Case | Status | Legal | Improved | Certified | Sandbox s |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for rid, g in retests:
            lines.append("| {rid} | {case} | {status} | {legal} | {imp} | {cert} | {sec} |".format(
                rid=rid, case=g["case_id"], status=g["status"], legal=g["legal"],
                imp=g["improved"], cert=g["cross_design_reuse_certified"],
                sec=_fmt(g["elapsed_seconds"])))
    else:
        lines.append("No cross-design retest records; delivery alone is not a reuse claim.")
    if judgment and judgment.get("status") == "completed":
        lines += ["", "## Advisory LLM judgment", "",
                  f"Model: `{judgment.get('model')}` · advisory only, host rules clamped every verdict.", "",
                  "| Request | Recommendation | Host clamped | Reason |",
                  "| --- | --- | --- | --- |"]
        for v in judgment["verdicts"]:
            lines.append(f"| {v['request_id']} | {v['recommendation']} | "
                         f"{'yes' if v.get('host_clamped') else 'no'} | {v['reason']} |")
        lines += ["", judgment["summary"]]
    placement = report.get("placement")
    if placement:
        from .workbench_metrics import FIELDS, SRAM_SCOPE, candidate_metrics
        lines += ["", "## iEDA 布局测评", "",
                  f"案例 `{placement['case']}`，按当前布线后协议重排的研发首选为 `{placement['best']}`。", "", SRAM_SCOPE,
                  "", "| 候选 | iPL / DEF HPWL µm | 功耗 mW | Setup WNS / TNS ns | Hold WNS / TNS ns | 实例面积 µm² | 实布线 µm | 布线 DRC | 综合分 | 测后首选 |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
        for c in placement["candidates"]:
            m = candidate_metrics(c)
            lines.append(f"| {c['slot']} | {m.get('native_hpwl_um','未测')} / {m.get('def_hpwl_um','未测')} | "
                         f"{m['power_mw']:.5f} | {m['setup_wns']} / {m['setup_tns']} | "
                         f"{m['hold_wns']} / {m['hold_tns']} | {m['cell_area_um2']:.4f} | "
                         f"{m['wire_um']} | {m['drc_count']} | {c['score']:.7f} | {c['selection']['after']} |")
        leader = next((c for c in placement["candidates"] if c["slot"] == placement["best"]), None)
        if leader:
            lines += ["", "### 研发首选的完整指标", "", "| 类别 | 指标 | 实测 | 单位 |", "|---|---|---:|---|"]
            result = candidate_metrics(leader)
            for key, name, unit, group in FIELDS:
                value = result.get(key)
                lines.append(f"| {group} | {name} | {value if value is not None else '未测'} | {unit} |")
    lines += ["", "## Limitations", "", report["limitations"], ""]
    return "\n".join(lines)


def evaluate_run(run):
    run = Path(run).resolve()
    if not run.is_dir():
        raise ValueError("run directory does not exist: " + str(run))
    requests = [evaluate_request(p.parent)
                for p in sorted((run / "algorithm").glob("req_*/job.json"))]
    native = native_experiments(run)
    report = {"schema_version": SCHEMA_VERSION,
              "advisory": True,
              "generated_at": time.time(),
              "run": str(run),
              "validation_level": VALIDATION_LEVEL,
              "totals": {"requests": len(requests),
                         "delivered": sum(r["status"] == "delivered" for r in requests),
                         "failed": sum(r["status"] == "failed" for r in requests),
                         "model_calls": sum(r["cost"]["model_calls"] for r in requests),
                         "code_attempts": sum(r["cost"]["code_attempts"] for r in requests),
                         "total_tokens": _sum_known([r["cost"]["total_tokens"] for r in requests]),
                         "native_experiments": len(native)},
              "requests": requests,
              "native_experiments": native,
              "limitations": LIMITATIONS}
    placement = placement_report(run)
    if placement is not None:
        report["placement"] = placement
        report["validation_level"] = "placement_postroute"
        report["totals"]["placement_candidates"] = len(placement["candidates"])
        scope = "Placement results use fixed single-TT post-route timing, vectorless power and LEF-based signal routing DRC. Ranking applies to this development design."
        report["limitations"] = (LIMITATIONS+" "+scope) if requests or native else scope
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
            _replace_report(file, run / name)
    return report


def report_hash(report):
    return digest({k: v for k, v in report.items() if k != "generated_at"})
