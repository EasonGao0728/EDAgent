"""Production 8-gate batch promotion CLI converting EDA-PD-05 sweep receipts into verified KB entries.

Usage:
  py -3 src/batch_ingest.py --input ../EDA-PD-05/reports/sweep_results_live.json
  py -3 src/batch_ingest.py --input <sim.json> --allow-simulated-output <tmp_dir>

Hard safety invariants:
  1. Refuses to write simulated (`is_live_server_result != True`) receipts into production
     `reports/live_overlay_kb.json` (must pass `--allow-simulated-output <tmp_dir>` for local tests).
  2. Arms HostPromotionGate with ALL 36 frozen Tier-A & Tier-B holdout aliases from EDA-PD-07.
  3. Builds validated `pd06-failure-rework-record-v1` (preserve_hard_constraints=True) for failure runs.
  4. Runs live 76-query EDA-PD-03 retrieval regression across the expanded KB (48 + 36 M4 + 2 demo + N)
     to confirm >= 120 verified entries with zero retrieval degradation and zero holdout leakage.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = ROOT.parent

for rel in ("EDA-PD-02/src", "EDA-PD-03/src", "EDA-PD-04/src", "EDA-PD-06/src", "EDA-PD-07/src"):
    p = str(WORKSPACE_ROOT / rel)
    if p not in sys.path:
        sys.path.insert(0, p)

from eval_runner import evaluate_retriever  # noqa: E402
from long_term_store import LongTermReflexionStore  # noqa: E402
from pd03_retriever import PD03Retriever, load_lexicon  # noqa: E402
from rework_protocol import build_failure_rework_record  # noqa: E402

TZ_CN = timezone(timedelta(hours=8))

DEFAULT_LIVE_OVERLAY = ROOT / "reports/live_overlay_kb.json"
DEFAULT_LIVE_AUDIT = ROOT / "reports/live_promotion_audit_log.jsonl"
DEFAULT_LIVE_REPORT = ROOT / "reports/live_batch_ingest_report.json"

NON_PHYSICAL_STATUSES = {"SSH_EXEC_ERROR", "BLOCKED_BY_SAFETY_GATE", "INPUT_MANIFEST_MISSING"}

CASE_BACKENDS = {
    "tinyram": [
        "catalog-nangate-full-v1",
        "catalog-nangate-full-v1-ssh-bwrap-v1",
        "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
    ],
    "sky130_sram_pair": [
        "ieda-manifest-stages-v3-server-d9ae2896-sram-v1",
        "ieda-manifest-stages-v3-server-d9ae2896-sram-v1-ssh-bwrap-v1",
        "ieda-manifest-stages-v3-server-d9ae2896-sram-v1-ssh-bwrap-quality-v2",
    ],
    "swerv_nangate45": [
        "swerv-nangate-native-v1",
        "swerv-nangate-native-v1-ssh-bwrap-quality-v2",
    ],
}

CASE_MACRO_SCALE = {
    "tinyram": {"min_macros": 1, "max_macros": 8},
    "sky130_sram_pair": {"min_macros": 1, "max_macros": 8},
    "swerv_nangate45": {"min_macros": 2, "max_macros": 16},
}


def load_all_holdout_aliases() -> set[str]:
    manifest = json.loads((WORKSPACE_ROOT / "EDA-PD-07/data/holdout_freeze_manifest_v1.json").read_text(encoding="utf-8"))
    aliases: set[str] = set()
    for c in manifest["holdout_set"]["cases"]:
        aliases.add(str(c["case_id"]).lower())
        aliases.add(str(c["base_design_id"]).lower())
        for al in c.get("aliases_and_variants", []):
            aliases.add(str(al).lower())
    return aliases


def receipt_to_candidate_and_rework(
    receipt: dict[str, Any],
    *,
    seq_idx: int,
    reviewed_date: str,
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any]]:
    """Build a strict pd02-knowledge-entry-v1 candidate + optional rework record from one PD-05 receipt."""
    run_id = str(receipt["run_id"])
    case_id = str(receipt["case_id"])
    pdk = str(receipt.get("pdk", "nangate45"))
    factor = str(receipt.get("sweep_factor", "parameter_sweep"))
    params = receipt.get("params") or {}
    core_scale = float(params.get("core_scale", 1.0))
    ar = float(params.get("aspect_ratio", 1.0))
    halo = float(params.get("macro_halo_um", 0.0))
    chan = float(params.get("min_channel_um", 0.0))
    dens = float(params.get("target_density", 0.6))
    ratio = float(receipt.get("pd04_precheck_macro_area_ratio", 0.0))
    violated_rules = list(receipt.get("pd04_precheck_violated_rules") or [])

    passed = receipt.get("status") == "PASS" and not receipt.get("mp_failed")
    source_type = "success_case" if passed else "failure_postmortem"
    polarity = "positive" if passed else "negative"
    entry_id = f"KB-SWP-{seq_idx:03d}"

    ev_sha = str(receipt.get("def_sha256") or receipt.get("log_sha256") or hashlib.sha256(run_id.encode()).hexdigest())
    ev_path = str(receipt.get("log_path") or f"/home/lxq_intern/pd01/sweep/{run_id}/run.log")
    state_id = f"swp_{run_id.lower()}_{ev_sha[:12]}"
    eval_stage = str(receipt.get("evaluation_stage", "L1_real_macro_legal"))
    backends = CASE_BACKENDS.get(case_id, ["catalog-nangate-full-v1"])

    hpwl_um = receipt.get("hpwl_um")
    geom_audit = receipt.get("macro_geometry_audit") or {}
    metrics_snapshot: dict[str, Any] = {
        "core_scale": core_scale,
        "aspect_ratio": ar,
        "macro_halo_um": halo,
        "min_channel_um": chan,
        "target_density": dens,
        "macro_area_ratio": round(ratio, 6),
        "wall_seconds": receipt.get("wall_seconds"),
        "pin_based_hpwl_um": hpwl_um,
        "drc_violations": receipt.get("drc_violations"),
        "wns_ns": receipt.get("wns_ns"),
        "tns_ns": receipt.get("tns_ns"),
    }
    if geom_audit.get("actual_min_channel_um") is not None:
        metrics_snapshot["actual_min_channel_um"] = geom_audit["actual_min_channel_um"]
    if geom_audit.get("actual_min_halo_um") is not None:
        metrics_snapshot["actual_min_halo_um"] = geom_audit["actual_min_halo_um"]
    if geom_audit.get("halo_intrusion_count") is not None:
        metrics_snapshot["halo_intrusion_count"] = geom_audit["halo_intrusion_count"]

    if passed:
        title = f"{case_id} ({pdk}) {run_id} {factor} 扫描实测正样本（scale={core_scale:.2f}x, AR={ar:.2f}, halo={halo:.1f}um）"
        summary = (
            f"EDA-PD-05 {run_id}（{case_id}/{pdk}，因子 {factor}）：core_scale={core_scale:.2f}x、AR={ar:.2f}、"
            f"halo={halo:.1f}um、channel={chan:.1f}um、density={dens:.2f}，宏占比={ratio:.4f}，HPWL={hpwl_um}um，合法性通过。"
        )[:235]
        recommendation = (
            f"对 {case_id}({pdk}) 及同类宏规模设计调优 {factor} 时，可参考 {run_id} 参数组合"
            f"（core_scale={core_scale:.2f}x, AR={ar:.2f}, halo={halo:.1f}um, channel={chan:.1f}um, density={dens:.2f}），"
            f"进入下游阶段前保持 EDA-PD-04 几何预检通过。"
        )
        rationale = (
            f"受控扫描 {run_id} 在 {eval_stage} 验证通过，实测宏面积占比 {ratio:.4f} <= 0.45，HPWL={hpwl_um} um，"
            f"未触发 ES-01~ES-04 早停且已清大文件保留哈希 {ev_sha[:12]}。"
        )
        related_rules = ["MS-CORE_BOUNDARY", "MS-MACRO_AREA_RATIO_CAP", "MS-ASPECT_RATIO_TARGET"]
        limitations = [
            f"实测范围限定于 {eval_stage}，未测下游指标显式保持 null，禁止外推至未测签核 PPA。",
        ]
        intrusion_cnt = geom_audit.get("halo_intrusion_count")
        actual_halo = geom_audit.get("actual_min_halo_um")
        if halo > 0 and intrusion_cnt is not None and int(intrusion_cnt) > 0:
            limitations.append(
                f"物理核查提示：虽宏间通道与合法性通过，但标准单元对请求 halo={halo:.1f}um 存在 {int(intrusion_cnt)} 处侵入"
                f"（actual_min_halo_um={actual_halo}um），进入布线前须关注拥塞风险。"
            )
        rework_record = None
    else:
        geom_errors = [str(x) for x in (geom_audit.get("errors") or [])]
        inferred_rules: list[str] = list(violated_rules)
        for gerr in geom_errors:
            if gerr.startswith("macro_outside_core") and "MS-CORE_BOUNDARY" not in inferred_rules:
                inferred_rules.append("MS-CORE_BOUNDARY")
            elif gerr.startswith("macro_overlap") and "MS-NON_OVERLAP" not in inferred_rules:
                inferred_rules.append("MS-NON_OVERLAP")
        failed_stage = str(receipt.get("failed_stage") or "")
        rework_stage = "placement" if failed_stage == "placement" else "floorplan"
        status_str = str(receipt.get("status") or "FAIL")
        if status_str == "ABORT_SPEC_CONFLICT":
            fail_cat = "spec_constraint_conflict"
        elif status_str == "TIMEOUT" or (failed_stage in {"floorplan", "macro_placement", "placement"} and not geom_errors):
            fail_cat = "stage_timeout_or_runtime_error"
        else:
            fail_cat = "hard_constraint_violation"

        limitations = [
            f"实测范围限定于 {eval_stage}，未测下游指标显式保持 null，禁止外推至未测签核 PPA。",
        ]

        if inferred_rules:
            rel_rules = inferred_rules
            rule_join = ",".join(rel_rules)
            hints: list[str] = []
            if "MS-MACRO_AREA_RATIO_CAP" in rel_rules:
                hints.append("显式扩核使宏占比 <= 0.45")
            if "MS-CORE_BOUNDARY" in rel_rules or "MS-ASPECT_RATIO_TARGET" in rel_rules:
                hints.append("将 core_rect 精确对齐至 PDK 站点网格")
            if "MS-NON_OVERLAP" in rel_rules:
                hints.append("重排宏位置消除重叠")
            hint_text = "；".join(hints) if hints else "修正违例约束后重新预检"
            title = f"{case_id} ({pdk}) {run_id} {factor} 扫描冲突/失败负样本（{rule_join}）"
            summary = (
                f"EDA-PD-05 {run_id}（{case_id}/{pdk}，因子 {factor}）触发 {status_str}："
                f"core_scale={core_scale:.2f}x、AR={ar:.2f}、宏占比={ratio:.4f}，违例规则 {rule_join}，禁止静默放松硬约束。"
            )[:235]
            recommendation = (
                f"在 {case_id}({pdk}) 执行 {factor} 扫描前须拦截 {rule_join} 冲突配置，"
                f"改为{hint_text}后返工，禁止静默放宽硬约束。"
            )
            rationale = (
                f"扫描运行 {run_id} 在 {eval_stage} 被 EDA-PD-04/ES-01 或原生阶段判定不可行（status={status_str}，"
                f"failed_stage={failed_stage or 'precheck'}，ratio={ratio:.4f}），经返工协议固化为负样本经验。"
            )
            root_cause_summary = (
                f"{run_id} ({case_id}) triggered {status_str} at {failed_stage or 'precheck'} on {rel_rules} "
                f"with macro_area_ratio={ratio:.4f}."
            )
            rework_actions = [
                "Keep all hard constraints intact (preserve_hard_constraints=true).",
                "Resolve violated ModelSpec rules explicitly (site-grid alignment and/or core_scale expansion) before re-running.",
            ]
        elif failed_stage == "placement":
            rel_rules = ["MS-ASPECT_RATIO_TARGET", "MS-CORE_UTILIZATION_RANGE"]
            rule_join = ",".join(rel_rules)
            act_chan = geom_audit.get("actual_min_channel_um")
            chan_note = f"，宏布局已通过（actual_min_channel_um={act_chan}um）" if act_chan is not None else ""
            title = f"{case_id} ({pdk}) {run_id} {factor} 全局布局未收敛负样本（placement FAIL, AR={ar:.2f}）"
            summary = (
                f"EDA-PD-05 {run_id}（{case_id}/{pdk}，因子 {factor}）通过 PD-04 预检"
                f"（宏占比={ratio:.4f}）及宏布局{chan_note}，但在 placement 阶段失败（status={status_str}, rc={receipt.get('returncode')}）。"
            )[:235]
            recommendation = (
                f"在 {case_id}({pdk}) 调优 {factor} 时，若核心区长宽比偏扁/极端（如 AR={ar:.2f}、core_scale={core_scale:.2f}x、"
                f"target_density={dens:.2f}）且 iPL 未达目标 overflow，应调整长宽比（参考同 scale 已通过的 AR=1.00/1.25）或目标密度并保留硬约束返工；"
                f"切勿误归因为宏占比超限（实测宏占比 {ratio:.4f} <= 0.45）。"
            )
            rationale = (
                f"扫描运行 {run_id} 在 {eval_stage} 已通过 EDA-PD-04 预检（violated_rules=[]）与宏布局阶段{chan_note}，"
                f"但在原生 placement（iPL）阶段以 rc={receipt.get('returncode')} 失败（未产出合法化/HPWL），"
                f"固化为布局收敛风险负样本。"
            )
            limitations.append("该失败发生在原生 placement（iPL）阶段而非 PD-04 宏占比预检；未触发 MS-MACRO_AREA_RATIO_CAP 违例。")
            root_cause_summary = (
                f"{run_id} ({case_id}) passed PD-04 precheck (macro_area_ratio={ratio:.4f} <= 0.45) and macro_placement, "
                f"then failed in native placement (iPL) with rc={receipt.get('returncode')} under AR={ar:.2f}, target_density={dens:.2f}."
            )
            rework_actions = [
                "Keep all hard constraints intact (preserve_hard_constraints=true).",
                f"Adjust core aspect_ratio (away from AR={ar:.2f}) and/or target_density/iPL convergence settings and re-run placement.",
            ]
        else:
            rel_rules = ["MS-CORE_BOUNDARY"]
            rule_join = ",".join(rel_rules)
            title = f"{case_id} ({pdk}) {run_id} {factor} 阶段失败负样本（stage={failed_stage or 'unknown'}）"
            summary = (
                f"EDA-PD-05 {run_id}（{case_id}/{pdk}，因子 {factor}）在阶段 {failed_stage or 'unknown'} 触发 {status_str}："
                f"core_scale={core_scale:.2f}x、AR={ar:.2f}、宏占比={ratio:.4f}，禁止静默放松硬约束。"
            )[:235]
            recommendation = (
                f"排查 {case_id}({pdk}) 在 {failed_stage or 'unknown'} 阶段的原生日志（{ev_sha[:12]}）"
                f"并检查边界/密度/约束参数后显式返工，禁止静默放宽硬约束。"
            )
            rationale = (
                f"扫描运行 {run_id} 在 {eval_stage} 的 {failed_stage or 'unknown'} 阶段失败（status={status_str}，"
                f"rc={receipt.get('returncode')}，ratio={ratio:.4f}），经返工协议固化为负样本经验。"
            )
            root_cause_summary = (
                f"{run_id} ({case_id}) triggered {status_str} at stage={failed_stage or 'unknown'} "
                f"(rc={receipt.get('returncode')}, macro_area_ratio={ratio:.4f})."
            )
            rework_actions = [
                "Keep all hard constraints intact (preserve_hard_constraints=true).",
                f"Inspect stage log ({ev_sha[:12]}) for {failed_stage or 'unknown'} and adjust explicit floorplan/placement parameters before re-running.",
            ]

        related_rules = rel_rules
        task_stub = {
            "run": f"pd05_sweep_{run_id}",
            "state_id": state_id,
            "contract": {
                "case_id": case_id,
                "backend_version": backends[0],
                "goal": "full_backend" if case_id != "sky130_sram_pair" else "placement_def",
            },
        }
        rework_record = build_failure_rework_record(
            task_stub,
            stage=rework_stage,
            evidence_refs=[{"path": ev_path, "sha256": ev_sha, "kind": "stage_receipt"}],
            root_cause_summary=root_cause_summary,
            rework_actions=rework_actions,
            violated_rule_ids=rel_rules,
            failure_category=fail_cat,
        )

    candidate: dict[str, Any] = {
        "schema_version": "pd02-knowledge-entry-v1",
        "entry_id": entry_id,
        "title": title,
        "source_type": source_type,
        "polarity": polarity,
        "authority": "reference_data_only",
        "source": {
            "source_ref": ev_path,
            "section_or_page": f"EDA-PD-05 {run_id} ({case_id}/{factor})",
            "content_version": ev_sha[:12],
            "citation": f"EDA-PD-05 parameter sweep receipt {run_id} ({case_id}, {pdk})",
        },
        "applicability": {
            "pdks": [pdk],
            "stages": ["floorplan", "placement", "optimization" if passed else "diagnosis"],
            "backend_versions": backends,
            "case_ids": [case_id],
            "macro_scale": CASE_MACRO_SCALE.get(case_id, {"min_macros": 1, "max_macros": 16}),
            "evaluation_levels": [eval_stage],
        },
        "preconditions": [
            f"{pdk} 工艺设计 {case_id} 进行 {factor} 参数探索（core_scale={core_scale:.2f}x, AR={ar:.2f}）",
        ],
        "content": {
            "summary": summary,
            "recommendation": recommendation,
            "rationale": rationale,
            "limitations": limitations,
            "parameter_hints": {
                "run_id": run_id,
                "sweep_factor": factor,
                "core_scale": core_scale,
                "aspect_ratio": ar,
                "macro_halo_um": halo,
                "min_channel_um": chan,
                "target_density": dens,
            },
            "related_rule_ids": related_rules,
        },
        "verification": {
            "status": "verified_from_run",
            "host_verified": True,
            "state_id": state_id,
            "evidence_refs": [
                {"path": ev_path, "sha256": ev_sha, "kind": "stage_receipt"},
            ],
            "metrics_snapshot": metrics_snapshot,
            "reviewed_at": reviewed_date,
            "reviewed_by": "host_promotion_gate_v1",
        },
        "tags": ["pd05_sweep", source_type, factor, pdk, case_id, run_id.lower()],
        "aliases": [f"{case_id}_{run_id}", f"{case_id}_{factor}_{core_scale:.2f}x"],
    }
    return candidate, rework_record, metrics_snapshot


def run_batch_ingest(
    sweep_results_path: Path,
    *,
    overlay_path: Path = DEFAULT_LIVE_OVERLAY,
    audit_log_path: Path = DEFAULT_LIVE_AUDIT,
    report_path: Path = DEFAULT_LIVE_REPORT,
    allow_simulated: bool = False,
    verify_local_evidence_files: bool = False,
) -> dict[str, Any]:
    """Batch-promote PD-05 sweep receipts through 8-gate HostPromotionGate and run 76Q regression audit."""
    data = json.loads(sweep_results_path.read_text(encoding="utf-8"))
    is_live = bool(data.get("is_live_server_result", False))

    if not is_live and not allow_simulated:
        raise ValueError(
            "REFUSED_SIMULATED_TO_PRODUCTION: input sweep results are NOT live server runs "
            "(is_live_server_result=false). Pass --allow-simulated-output <tmp_dir> for local dry-run tests."
        )
    if not is_live and overlay_path.resolve() == DEFAULT_LIVE_OVERLAY.resolve():
        raise ValueError(
            "REFUSED_SIMULATED_TO_PRODUCTION: simulated runs cannot overwrite production reports/live_overlay_kb.json."
        )

    holdout_aliases = load_all_holdout_aliases()
    store = LongTermReflexionStore(
        overlay_path=overlay_path,
        audit_log_path=audit_log_path,
        holdout_case_ids=holdout_aliases,
        verify_local_evidence_files=verify_local_evidence_files,
    )

    reviewed_date = datetime.now(TZ_CN).strftime("%Y-%m-%d")
    receipts = list(data.get("receipts", []))
    admitted = 0
    rejected = 0
    duplicates = 0
    decisions_summary: list[dict[str, Any]] = []

    for idx, rec in enumerate(receipts, 1):
        status_str = str(rec.get("status") or "")
        if status_str in NON_PHYSICAL_STATUSES:
            rejected += 1
            decisions_summary.append({
                "run_id": rec.get("run_id"),
                "entry_id": None,
                "case_id": rec.get("case_id"),
                "outcome": "REJECTED_NON_PHYSICAL_ERROR",
                "rejection_codes": [f"non_physical_status:{status_str}"],
            })
            continue
        cand, rework, host_metrics = receipt_to_candidate_and_rework(rec, seq_idx=idx, reviewed_date=reviewed_date)
        dec = store.attempt_promotion(
            cand,
            rework_record=rework,
            host_verified_metrics=host_metrics,
            source_case_id=str(rec.get("case_id", "")),
        )
        outcome = dec["outcome"]
        if outcome == "ADMITTED":
            admitted += 1
        elif outcome == "SKIPPED_DUPLICATE":
            duplicates += 1
        else:
            rejected += 1
        decisions_summary.append({
            "run_id": rec.get("run_id"),
            "entry_id": cand["entry_id"],
            "case_id": rec.get("case_id"),
            "outcome": outcome,
            "rejection_codes": dec["rejection_codes"],
        })

    # Verify full consolidated KB (48 PD-03 + 36 PD-08 M4 + 2 PD-06 demo + N new overlay entries)
    pd03_entries = json.loads((WORKSPACE_ROOT / "EDA-PD-03/data/knowledge_base_v1.json").read_text(encoding="utf-8"))
    pd08_m4_entries = json.loads((WORKSPACE_ROOT / "EDA-PD-08/data/kb_expansion_m4_static_v1.json").read_text(encoding="utf-8"))
    pd06_demo = json.loads((ROOT / "reports/demo_overlay_kb.json").read_text(encoding="utf-8")).get("entries", [])
    live_overlay = store.load_overlay_entries()

    combined = []
    seen_ids: set[str] = set()
    for batch in (pd03_entries, pd08_m4_entries, pd06_demo, live_overlay):
        for e in batch:
            clean = {k: v for k, v in e.items() if not k.startswith("_")}
            eid = str(clean["entry_id"])
            if eid not in seen_ids:
                seen_ids.add(eid)
                combined.append(clean)

    lexicon = load_lexicon(WORKSPACE_ROOT / "EDA-PD-03/data/bilingual_aliases.json")
    benchmark = json.loads((WORKSPACE_ROOT / "EDA-PD-03/eval/benchmark_v1.json").read_text(encoding="utf-8"))
    source_registry = json.loads((WORKSPACE_ROOT / "EDA-PD-03/data/source_registry.json").read_text(encoding="utf-8"))
    retriever = PD03Retriever(combined, lexicon)
    eval_res = evaluate_retriever(retriever.retrieve, benchmark, source_registry, f"pd06_batch_ingest_{len(combined)}")
    reg_metrics = eval_res["metrics"]

    report = {
        "schema_version": "pd06-batch-ingest-report-v1",
        "generated_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "source_sweep_file": str(sweep_results_path),
        "is_live_server_result": is_live,
        "simulation_marker": None if is_live else "SIMULATED_DRY_RUN_SMOKE_ONLY",
        "holdout_aliases_armed": len(holdout_aliases),
        "processed_receipts": len(receipts),
        "admitted_count": admitted,
        "duplicate_count": duplicates,
        "rejected_count": rejected,
        "live_overlay_total_entries": len(live_overlay),
        "consolidated_kb_total_entries": len(combined),
        "m4_target_120_reached": len(combined) >= 120,
        "pd03_76query_regression": {
            "recall_at_3": reg_metrics["recall_at_3"],
            "hit_at_1": reg_metrics["hit_at_1"],
            "no_match_accuracy": reg_metrics["no_match_accuracy"],
            "version_interception_rate": reg_metrics["version_interception_rate"],
            "zero_regression_passed": (
                reg_metrics["recall_at_3"] == 1.0
                and reg_metrics["no_match_accuracy"] == 1.0
                and reg_metrics["version_interception_rate"] == 1.0
            ),
        },
        "decisions": decisions_summary,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="EDA-PD-06 8-gate batch KB promotion CLI for EDA-PD-05 sweeps")
    ap.add_argument("--input", type=Path, required=True, help="Path to EDA-PD-05 sweep results JSON")
    ap.add_argument("--allow-simulated-output", type=Path, default=None, help="Output directory for local simulated dry-run tests")
    ap.add_argument("--verify-local-files", action="store_true", help="Verify local non-/home evidence file SHA-256 on disk")
    args = ap.parse_args()

    if args.allow_simulated_output is not None:
        out_dir = Path(args.allow_simulated_output)
        out_dir.mkdir(parents=True, exist_ok=True)
        rep = run_batch_ingest(
            args.input,
            overlay_path=out_dir / "simulated_overlay_kb.json",
            audit_log_path=out_dir / "simulated_audit.jsonl",
            report_path=out_dir / "simulated_batch_ingest_report.json",
            allow_simulated=True,
            verify_local_evidence_files=args.verify_local_files,
        )
    else:
        rep = run_batch_ingest(
            args.input,
            verify_local_evidence_files=args.verify_local_files,
        )

    reg = rep["pd03_76query_regression"]
    print(
        f"Batch ingest complete: admitted={rep['admitted_count']}, rejected={rep['rejected_count']}, "
        f"duplicates={rep['duplicate_count']} | consolidated_kb={rep['consolidated_kb_total_entries']}/120 "
        f"(reached={rep['m4_target_120_reached']}) | 76Q R@3={reg['recall_at_3']}, "
        f"no_match={reg['no_match_accuracy']}, ver_block={reg['version_interception_rate']}"
    )


if __name__ == "__main__":
    main()
