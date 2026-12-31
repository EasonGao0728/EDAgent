"""Advisory LLM judgment over a measurement report; host rules clamp every verdict.

Isolated context: the model sees only the evaluation report, never the main
conversation, credentials or generated source. Judgment changes no acceptance.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .common import read_json, require_text, write_json
from .tool_evaluation import evaluate_run, render_markdown, report_hash

SCHEMA_VERSION = "tool-judgment-v2"
CALL_LIMIT = 3
CONTEXT_LIMIT = 36000
JUDGMENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "request_id": {"type": "string"},
                    "recommendation": {"type": "string", "enum": ["accept", "retest", "reject"]},
                    "reason": {"type": "string"},
                },
                "required": ["request_id", "recommendation", "reason"],
            },
        },
        "summary": {"type": "string"},
    },
    "required": ["verdicts", "summary"],
}

SYSTEM = (
    "You are the evaluation judge for generated placement tools. "
    "Read only the supplied evaluation report. For each request recommend "
    "accept, retest or reject with a reason grounded in the reported quality, "
    "efficiency, legality rate, baseline comparison, cross-design generalization, "
    "and cost numbers (including token cost-effectiveness). "
    "The L0 metrics are snapshot proxies, not routed PPA; never claim signoff, "
    "cross-design reuse without certified retest records, or electrical correctness. "
    "Native experiment rows and L1-L3 tiered evidence, when present, are real physical "
    "evidence — flag any DRC regression or artifact hash mismatch. "
    "Your output is advisory; host rules clamp every verdict."
)


def default_model():
    return (
        os.environ.get("EDAGENT_JUDGE_MODEL")
        or os.environ.get("MACRO_AGENT_CHATGPT_MODEL")
        or "gpt-6-astra"
    )


def quota_guard():
    from .quota import ensure_quota
    return ensure_quota()


def host_recommendation(request):
    latest = request.get("latest_attempt")
    if request["status"] == "delivered":
        if latest and latest["legal"] and latest["improved"]:
            return "retest"
        return "reject"
    if request["status"] == "failed":
        return "reject"
    return "retest"


def _native_blockers(report):
    blockers = []
    for row in report.get("native_experiments") or []:
        ident = row.get("plan_id") or row.get("experiment_id") or "native"
        if row.get("artifact_verified") is False:
            blockers.append(f"artifact_hash_mismatch:{ident}")
        elif row.get("status") == "completed":
            comp = row.get("comparison") or {}
            if comp.get("experimental_improvement") is False:
                blockers.append(f"native_drc_regression:{ident}")
    return blockers


def clamp(result, report, *, require_generalization=False):
    if not isinstance(result, dict) or set(result) != {"verdicts", "summary"}:
        raise ValueError("judgment must contain exactly verdicts and summary")
    requests = {r["request_id"]: r for r in report["requests"]}
    verdicts, clamps, seen = [], [], set()
    if not isinstance(result["verdicts"], list):
        raise ValueError("verdicts must be a list")
    native_issues = _native_blockers(report)
    for verdict in result["verdicts"]:
        if not isinstance(verdict, dict) or set(verdict) != {"request_id", "recommendation", "reason"}:
            raise ValueError("invalid verdict fields")
        rid = verdict["request_id"]
        if rid not in requests:
            raise ValueError("judgment references unknown request_id")
        if rid in seen:
            raise ValueError("duplicate verdict for " + rid)
        seen.add(rid)
        if verdict["recommendation"] not in ("accept", "retest", "reject"):
            raise ValueError("invalid recommendation")
        reason = require_text(verdict["reason"], "reason", 2000)
        request = requests[rid]
        latest = request.get("latest_attempt")
        accept_ok = bool(
            request["status"] == "delivered"
            and latest
            and latest.get("legal")
            and latest.get("improved")
        )
        gen = request.get("generalization") or {}
        gen_tested = bool(gen.get("tested"))
        gen_certified = bool(gen.get("cross_design_reuse_certified"))
        scope_note = (
            "cross_design_certified"
            if gen_certified
            else ("generalization_unverified" if gen_tested else "request_snapshot_only")
        )
        base_comp = request.get("baseline_comparison") or {}
        beats_baselines = base_comp.get("beats_all_baselines")

        original = verdict["recommendation"]
        recommendation = original
        triggered = []

        if recommendation == "accept" and not accept_ok:
            recommendation = "reject" if request["status"] == "failed" else "retest"
            triggered.append("accept requires a delivered, legal and improved latest attempt")
        if recommendation == "accept" and gen_tested and not gen_certified:
            recommendation = "retest"
            triggered.append("generalization retest was attempted without certified reuse")
        if recommendation == "accept" and require_generalization and not gen_certified:
            recommendation = "retest"
            triggered.append("strict policy requires certified cross-design generalization before accept")
        if recommendation == "accept" and beats_baselines is False:
            recommendation = "retest"
            triggered.append("generated tool did not beat fixed baseline on request snapshot")
        if recommendation == "accept" and native_issues:
            recommendation = "retest"
            triggered.append("native replay evidence has unresolved blockers: " + ", ".join(native_issues[:3]))

        for rule in triggered:
            clamps.append({
                "request_id": rid,
                "from": original,
                "to": recommendation,
                "rule": rule,
            })

        verdicts.append({
            "request_id": rid,
            "recommendation": recommendation,
            "reason": reason,
            "scope_note": scope_note,
            "host_clamped": recommendation != original,
            "clamp_rules": triggered,
        })

    for rid, request in requests.items():
        if rid not in seen:
            recommendation = host_recommendation(request)
            gen = request.get("generalization") or {}
            scope_note = (
                "cross_design_certified"
                if gen.get("cross_design_reuse_certified")
                else "request_snapshot_only"
            )
            verdicts.append({
                "request_id": rid,
                "recommendation": recommendation,
                "reason": "No model verdict; deterministic host recommendation.",
                "scope_note": scope_note,
                "host_clamped": True,
                "clamp_rules": ["missing verdict filled by host"],
            })
            clamps.append({
                "request_id": rid,
                "from": None,
                "to": recommendation,
                "rule": "missing verdict filled by host",
            })

    summary = require_text(result["summary"], "summary", 4000)
    return verdicts, summary, clamps


def judge_run(run, *, provider=None, model=None, effort="high", guard=None, require_generalization=False):
    run = Path(run).resolve()
    resolved_model = model or default_model()
    report_path = run / "tool-evaluation.json"
    report = read_json(report_path) if report_path.exists() else evaluate_run(run)
    fingerprint = report_hash(report)
    judgment_path = run / "tool-judgment.json"
    judgment = read_json(judgment_path) if judgment_path.exists() else None
    if (
        judgment
        and judgment.get("report_hash") == fingerprint
        and judgment.get("status") == "completed"
        and bool(judgment.get("require_generalization", False)) == bool(require_generalization)
    ):
        return judgment
    calls = judgment["model_calls"] if judgment else 0
    if calls >= CALL_LIMIT:
        raise ValueError("judgment model-call budget exhausted")
    context = {"evaluation_report": report}
    if len(json.dumps(context, ensure_ascii=False)) > CONTEXT_LIMIT:
        raise ValueError("JUDGMENT_CONTEXT_LIMIT: narrow the evaluation scope")
    if provider is None:
        from .chatgpt_provider import ChatGPTProvider
        provider = ChatGPTProvider(model=resolved_model)
    (guard or quota_guard)()
    calls += 1
    try:
        result, usage = provider.generate(
            SYSTEM, context, JUDGMENT_SCHEMA, 7, reasoning_effort=effort
        )
        verdicts, summary, clamps = clamp(
            result, report, require_generalization=require_generalization
        )
        judgment = {
            "schema_version": SCHEMA_VERSION,
            "advisory": True,
            "status": "completed",
            "report_hash": fingerprint,
            "require_generalization": bool(require_generalization),
            "model_calls": calls,
            "model": resolved_model,
            "usage": usage,
            "verdicts": verdicts,
            "summary": summary,
            "host_clamps": clamps,
            "generated_at": time.time(),
            "limitations": "Advisory only; acceptance stays with the host evaluator. "
            + report["limitations"],
        }
    except Exception as exc:
        judgment = {
            "schema_version": SCHEMA_VERSION,
            "advisory": True,
            "status": "failed",
            "report_hash": fingerprint,
            "require_generalization": bool(require_generalization),
            "model_calls": calls,
            "error": str(exc)[:2000],
            "generated_at": time.time(),
        }
    write_json(judgment_path, judgment)
    if judgment["status"] == "completed":
        (run / "tool-evaluation.md").write_text(render_markdown(report, judgment), encoding="utf-8")
    return judgment
