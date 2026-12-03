"""Advisory LLM judgment over a measurement report; host rules clamp every verdict.

Isolated context: the model sees only the evaluation report, never the main
conversation, credentials or generated source. Judgment changes no acceptance.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .common import read_json, require_text, write_json
from .tool_evaluation import evaluate_run, render_markdown, report_hash

SCHEMA_VERSION = "tool-judgment-v1"
CALL_LIMIT = 3
CONTEXT_LIMIT = 36000
JUDGMENT_SCHEMA = {"type": "object", "additionalProperties": False, "properties": {
    "verdicts": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "properties": {
            "request_id": {"type": "string"},
            "recommendation": {"type": "string", "enum": ["accept", "retest", "reject"]},
            "reason": {"type": "string"}},
        "required": ["request_id", "recommendation", "reason"]}},
    "summary": {"type": "string"}},
    "required": ["verdicts", "summary"]}

SYSTEM = ("You are the evaluation judge for generated placement tools. "
          "Read only the supplied evaluation report. For each request recommend "
          "accept, retest or reject with a reason grounded in the reported quality, "
          "efficiency and cost numbers, including token cost-effectiveness. "
          "The metrics are snapshot proxies, not routed PPA; never claim signoff, "
          "cross-design reuse or electrical correctness. Native experiment rows, "
          "when present, are real single-stage DRC evidence on a frozen neighborhood. "
          "Your output is advisory; host rules clamp every verdict.")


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


def clamp(result, report):
    if not isinstance(result, dict) or set(result) != {"verdicts", "summary"}:
        raise ValueError("judgment must contain exactly verdicts and summary")
    requests = {r["request_id"]: r for r in report["requests"]}
    verdicts, clamps, seen = [], [], set()
    if not isinstance(result["verdicts"], list):
        raise ValueError("verdicts must be a list")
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
        accept_ok = (request["status"] == "delivered" and latest
                     and latest["legal"] and latest["improved"])
        recommendation = verdict["recommendation"]
        if recommendation == "accept" and not accept_ok:
            recommendation = "reject" if request["status"] == "failed" else "retest"
            clamps.append({"request_id": rid, "from": "accept", "to": recommendation,
                           "rule": "accept requires a delivered, legal and improved latest attempt"})
        verdicts.append({"request_id": rid, "recommendation": recommendation,
                         "reason": reason, "host_clamped": recommendation != verdict["recommendation"]})
    for rid, request in requests.items():
        if rid not in seen:
            recommendation = host_recommendation(request)
            verdicts.append({"request_id": rid, "recommendation": recommendation,
                             "reason": "No model verdict; deterministic host recommendation.",
                             "host_clamped": True})
            clamps.append({"request_id": rid, "from": None, "to": recommendation,
                           "rule": "missing verdict filled by host"})
    summary = require_text(result["summary"], "summary", 4000)
    return verdicts, summary, clamps


def judge_run(run, *, provider=None, model="gpt-6.1-sol", effort="high", guard=None):
    run = Path(run).resolve()
    report_path = run / "tool-evaluation.json"
    report = read_json(report_path) if report_path.exists() else evaluate_run(run)
    fingerprint = report_hash(report)
    judgment_path = run / "tool-judgment.json"
    judgment = read_json(judgment_path) if judgment_path.exists() else None
    if judgment and judgment["report_hash"] == fingerprint and judgment["status"] == "completed":
        return judgment
    calls = judgment["model_calls"] if judgment else 0
    if calls >= CALL_LIMIT:
        raise ValueError("judgment model-call budget exhausted")
    context = {"evaluation_report": report}
    if len(json.dumps(context, ensure_ascii=False)) > CONTEXT_LIMIT:
        raise ValueError("JUDGMENT_CONTEXT_LIMIT: narrow the evaluation scope")
    if provider is None:
        from .chatgpt_provider import ChatGPTProvider
        provider = ChatGPTProvider(model=model)
    (guard or quota_guard)()
    calls += 1
    try:
        result, usage = provider.generate(SYSTEM, context, JUDGMENT_SCHEMA, 7,
                                          reasoning_effort=effort)
        verdicts, summary, clamps = clamp(result, report)
        judgment = {"schema_version": SCHEMA_VERSION, "advisory": True, "status": "completed",
                    "report_hash": fingerprint, "model_calls": calls, "model": model,
                    "usage": usage, "verdicts": verdicts, "summary": summary,
                    "host_clamps": clamps, "generated_at": time.time(),
                    "limitations": "Advisory only; acceptance stays with the host evaluator. "
                                   + report["limitations"]}
    except Exception as exc:
        judgment = {"schema_version": SCHEMA_VERSION, "advisory": True, "status": "failed",
                    "report_hash": fingerprint, "model_calls": calls,
                    "error": str(exc)[:2000], "generated_at": time.time()}
    write_json(judgment_path, judgment)
    if judgment["status"] == "completed":
        (run / "tool-evaluation.md").write_text(render_markdown(report, judgment), encoding="utf-8")
    return judgment