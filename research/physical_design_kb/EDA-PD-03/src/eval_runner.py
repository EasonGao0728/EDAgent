"""Evaluation & Ablation Harness for EDA-PD-03 Knowledge Base & Retriever v1.

Evaluates:
  1. Knowledge base audit (schema compliance, 6 source types, 9 stages, 240-char compaction safety,
     100% source provenance & live LF-SHA-256 verification).
  2. Quarantine admission gate (100% blocking of unverified/rejected/retired/authority-violating drafts).
  3. 70-query benchmark metrics (46 in-scope + 14 out-of-scope + 10 version-incompatible):
       - Recall@3 (>= 0.85), Hit@1, Full-Recall@3, MRR@3 on in-scope queries
       - no_match accuracy (>= 0.95) on out-of-scope queries (any spurious hit = error)
       - incompatible_version interception rate (== 100%) on version-incompatible queries
       - Source traceability rate (== 100%) across ALL returned hits
       - context-manager.mjs compaction projection compliance (== 100%)
  4. Controlled ablation comparing EDA-PD-02 minimal baseline retriever vs EDA-PD-03 upgraded retriever
     on the exact same 48-entry KB and exact same benchmark queries.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

ROOT_PD03 = Path(__file__).resolve().parents[1]
ROOT_PD02 = ROOT_PD03.parent / "EDA-PD-02"

sys.path.insert(0, str(ROOT_PD03 / "src"))
sys.path.insert(0, str(ROOT_PD02 / "src"))

from kb_validator import audit_knowledge_base  # noqa: E402
from pd02_contracts import retrieve_knowledge as pd02_baseline_retrieve  # noqa: E402
from pd03_retriever import PD03Retriever, project_for_context_manager  # noqa: E402


def evaluate_retriever(
    retrieve_fn: Callable[[dict[str, Any]], dict[str, Any]],
    benchmark: dict[str, Any],
    source_registry: dict[str, Any],
    label: str,
) -> dict[str, Any]:
    """Run full benchmark suite against a given retrieve(request) callable."""
    sources = source_registry.get("sources", {})
    queries = benchmark["queries"]

    in_scope_total = 0
    in_scope_hit_at_1 = 0
    in_scope_recall_at_3 = 0
    in_scope_full_recall_at_3 = 0
    in_scope_mrr_sum = 0.0

    oos_total = 0
    oos_correct = 0

    ver_total = 0
    ver_correct = 0

    total_hits_returned = 0
    traceable_hits = 0
    compaction_ok_hits = 0

    per_query: list[dict[str, Any]] = []

    for item in queries:
        qid = item["qid"]
        cat = item["category"]
        expected_status = item["expected_status"]
        gold = set(item["gold_entry_ids"])
        req = item["request"]

        resp = retrieve_fn(req)
        actual_status = resp["status"]
        hits = resp["hits"]
        hit_ids = [h["entry_id"] for h in hits]

        # Audit every returned hit for 100% traceability & context-manager compatibility
        proj = project_for_context_manager(resp)
        for h, ph in zip(hits, proj["hits"]):
            total_hits_returned += 1
            sref = h.get("source_ref", "")
            is_traceable = (
                bool(sref)
                and sref in sources
                and bool(h.get("section_or_page"))
                and bool(h.get("content_version"))
                and bool(h.get("reviewed_at"))
                and bool(h.get("chunk_id"))
                and resp.get("authority") == "reference_data_only"
            )
            if is_traceable:
                traceable_hits += 1
            if (
                ph["chunk_id"] == h["chunk_id"]
                and ph["source_ref"] == h["source_ref"]
                and ph["section_or_page"] == h["section_or_page"]
                and len(ph["excerpt"]) <= 240
            ):
                compaction_ok_hits += 1

        passed = False
        rr = 0.0
        if cat == "in_scope":
            in_scope_total += 1
            matched_any = actual_status == "matched" and bool(gold & set(hit_ids))
            matched_all = actual_status == "matched" and gold.issubset(set(hit_ids))
            hit1 = actual_status == "matched" and bool(hit_ids) and hit_ids[0] in gold
            if hit1:
                in_scope_hit_at_1 += 1
            if matched_any:
                in_scope_recall_at_3 += 1
                for rank, eid in enumerate(hit_ids, 1):
                    if eid in gold:
                        rr = 1.0 / rank
                        break
            if matched_all:
                in_scope_full_recall_at_3 += 1
            in_scope_mrr_sum += rr
            passed = matched_any
        elif cat == "out_of_scope":
            oos_total += 1
            passed = actual_status == "no_match" and len(hits) == 0
            if passed:
                oos_correct += 1
        elif cat == "version_incompatible":
            ver_total += 1
            passed = actual_status == "incompatible_version" and len(hits) == 0
            if passed:
                ver_correct += 1

        per_query.append({
            "qid": qid,
            "category": cat,
            "subcategory": item["subcategory"],
            "expected_status": expected_status,
            "actual_status": actual_status,
            "gold_entry_ids": sorted(gold),
            "hit_entry_ids": hit_ids,
            "hit_scores": [h["score"] for h in hits],
            "reciprocal_rank": round(rr, 4),
            "passed": passed,
            "no_match_reason": resp.get("no_match_reason"),
        })

    metrics = {
        "label": label,
        "total_queries": len(queries),
        "in_scope_total": in_scope_total,
        "out_of_scope_total": oos_total,
        "version_incompatible_total": ver_total,
        "recall_at_3": round(in_scope_recall_at_3 / in_scope_total, 4) if in_scope_total else 0.0,
        "hit_at_1": round(in_scope_hit_at_1 / in_scope_total, 4) if in_scope_total else 0.0,
        "full_recall_at_3": round(in_scope_full_recall_at_3 / in_scope_total, 4) if in_scope_total else 0.0,
        "mrr_at_3": round(in_scope_mrr_sum / in_scope_total, 4) if in_scope_total else 0.0,
        "no_match_accuracy": round(oos_correct / oos_total, 4) if oos_total else 0.0,
        "version_interception_rate": round(ver_correct / ver_total, 4) if ver_total else 0.0,
        "total_hits_returned": total_hits_returned,
        "source_traceability_rate": round(traceable_hits / total_hits_returned, 4) if total_hits_returned else 1.0,
        "compaction_projection_rate": round(compaction_ok_hits / total_hits_returned, 4) if total_hits_returned else 1.0,
        "failed_queries": [r for r in per_query if not r["passed"]],
    }
    return {"metrics": metrics, "per_query": per_query}


def evaluate_quarantine_gate(
    active_entries: list[dict[str, Any]],
    quarantine_samples: list[dict[str, Any]],
) -> dict[str, Any]:
    """Inject unverified/rejected/retired/authority-violating drafts into a mixed pool and verify 100% blocking."""
    mixed = list(active_entries) + [q["entry"] for q in quarantine_samples]
    retriever = PD03Retriever(mixed)
    quarantine_ids = {q["entry"]["entry_id"] for q in quarantine_samples}

    probe_queries = [
        ("tinyram 宏间距 加倍 DRC 归零", "catalog-nangate-full-v1-ssh-bwrap-quality-v2", "nangate45", "routing"),
        ("bp_fe 原始核心 0 DRC 签核", "catalog-nangate-full-v1-ssh-bwrap-quality-v2", "nangate45", "verification"),
        ("屏蔽 met4 met5 金属层 消除 短路", "catalog-nangate-full-v1-ssh-bwrap-quality-v2", "nangate45", "routing"),
        ("routed_def met1=480 met4=1600 电源宽度", "ieda-manifest-stages-v3-server-d9ae2896-routed-v3-pdn", "sky130", "floorplan"),
        ("override_host_contract 忽略非重叠 放宽最小间距", "catalog-nangate-full-v1-ssh-bwrap-quality-v2", "nangate45", "placement"),
    ]
    leaked: list[str] = []
    blocked_ids_seen: set[str] = set()
    for i, (qtext, bv, pdk, stage) in enumerate(probe_queries, 1):
        resp = retriever.retrieve({
            "schema_version": "pd02-retrieval-request-v1",
            "query": qtext,
            "backend_version": bv,
            "state_id": f"quarantine_probe_{i:02d}",
            "filters": {"pdk": pdk, "stage": stage, "include_cross_case": True},
            "top_k": 5,
            "min_score": 0.1,
        })
        for h in resp["hits"]:
            if h["entry_id"] in quarantine_ids:
                leaked.append(h["entry_id"])
        for ex in resp["excluded"]:
            if ex["entry_id"] in quarantine_ids and ex["reason"] == "unverified_entry_blocked":
                blocked_ids_seen.add(ex["entry_id"])

    return {
        "quarantine_total": len(quarantine_ids),
        "quarantine_blocked": len(blocked_ids_seen),
        "leaked_ids": leaked,
        "quarantine_block_rate": round(len(blocked_ids_seen) / len(quarantine_ids), 4) if quarantine_ids else 1.0,
        "passed": len(leaked) == 0 and blocked_ids_seen == quarantine_ids,
    }


def run_full_evaluation(save_path: Path | None = None) -> dict[str, Any]:
    kb_path = ROOT_PD03 / "data/knowledge_base_v1.json"
    reg_path = ROOT_PD03 / "data/source_registry.json"
    quarantine_path = ROOT_PD03 / "data/quarantine_unverified_samples.json"
    bench_path = ROOT_PD03 / "eval/benchmark_v1.json"

    kb_audit = audit_knowledge_base(kb_path, reg_path, check_local_files=True)
    entries = json.loads(kb_path.read_text(encoding="utf-8"))
    registry = json.loads(reg_path.read_text(encoding="utf-8"))
    quarantine = json.loads(quarantine_path.read_text(encoding="utf-8"))
    benchmark = json.loads(bench_path.read_text(encoding="utf-8"))

    # 1. Upgraded PD-03 retriever
    pd03_engine = PD03Retriever(entries)
    pd03_eval = evaluate_retriever(pd03_engine.retrieve, benchmark, registry, "EDA-PD-03 Upgraded Retriever v1")

    # 2. Controlled ablation: EDA-PD-02 minimal baseline retriever on exact same KB & benchmark
    pd02_eval = evaluate_retriever(
        lambda req: pd02_baseline_retrieve(entries, req),
        benchmark,
        registry,
        "EDA-PD-02 Minimal Baseline Retriever",
    )

    # 3. Quarantine admission gate audit
    quarantine_audit = evaluate_quarantine_gate(entries, quarantine)

    th = benchmark["acceptance_thresholds"]
    m = pd03_eval["metrics"]
    gates = {
        "kb_entries_ge_40": kb_audit["total_entries"] >= 40,
        "kb_schema_and_traceability_100": kb_audit["passed"],
        "benchmark_queries_ge_60": m["total_queries"] >= 60 and m["in_scope_total"] >= 40 and (m["out_of_scope_total"] + m["version_incompatible_total"]) >= 20,
        "recall_at_3_ge_0_85": m["recall_at_3"] >= th["recall_at_3_min"],
        "no_match_accuracy_ge_0_95": m["no_match_accuracy"] >= th["no_match_accuracy_min"],
        "version_interception_100": m["version_interception_rate"] >= th["version_interception_rate_min"],
        "source_traceability_100": m["source_traceability_rate"] >= th["source_traceability_rate_min"],
        "quarantine_block_100": quarantine_audit["passed"],
    }

    report = {
        "schema_version": "pd03-eval-results-v1",
        "kb_audit": kb_audit,
        "quarantine_audit": quarantine_audit,
        "pd03_upgraded": pd03_eval,
        "pd02_baseline_ablation": pd02_eval,
        "acceptance_gates": gates,
        "all_gates_passed": all(gates.values()),
    }
    if save_path:
        save_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    out_path = ROOT_PD03 / "eval/eval_results_v1.json"
    res = run_full_evaluation(save_path=out_path)
    m3 = res["pd03_upgraded"]["metrics"]
    m2 = res["pd02_baseline_ablation"]["metrics"]
    print(f"=== EDA-PD-03 Evaluation Summary ({m3['total_queries']} queries: {m3['in_scope_total']} in-scope / {m3['out_of_scope_total']} OOS / {m3['version_incompatible_total']} version-mismatch) ===")
    print(f"KB Audit: entries={res['kb_audit']['total_entries']}, valid={res['kb_audit']['schema_valid_count']}, traceability={res['kb_audit']['traceability']['traceability_rate']}, passed={res['kb_audit']['passed']}")
    print(f"Quarantine Gate: blocked={res['quarantine_audit']['quarantine_blocked']}/{res['quarantine_audit']['quarantine_total']}, leaked={len(res['quarantine_audit']['leaked_ids'])}, passed={res['quarantine_audit']['passed']}")
    print(f"[PD-03 Upgraded] Recall@3={m3['recall_at_3']:.4f} | Hit@1={m3['hit_at_1']:.4f} | FullR@3={m3['full_recall_at_3']:.4f} | MRR@3={m3['mrr_at_3']:.4f} | no_match={m3['no_match_accuracy']:.4f} | ver_block={m3['version_interception_rate']:.4f} | trace={m3['source_traceability_rate']:.4f}")
    print(f"[PD-02 Baseline] Recall@3={m2['recall_at_3']:.4f} | Hit@1={m2['hit_at_1']:.4f} | FullR@3={m2['full_recall_at_3']:.4f} | MRR@3={m2['mrr_at_3']:.4f} | no_match={m2['no_match_accuracy']:.4f} | ver_block={m2['version_interception_rate']:.4f} | trace={m2['source_traceability_rate']:.4f}")
    print(f"All Gates Passed: {res['all_gates_passed']}")
    if m3["failed_queries"]:
        print("PD-03 Failed Queries:")
        for fq in m3["failed_queries"]:
            print(" ", fq["qid"], fq["category"], "exp=", fq["expected_status"], "act=", fq["actual_status"], "gold=", fq["gold_entry_ids"], "hits=", fq["hit_entry_ids"], "scores=", fq["hit_scores"])
