#!/usr/bin/env python3
"""Zero-LLM real-server deterministic holdout evaluation for EDA-PD-07.

Runs strictly honest, non-LLM, bwrap-isolated iEDA L1_real_macro_legal + iPL trials
across all 5 ready holdout cases (smallest-to-largest):
  Tier-B (intra-family BlackParrot): bp_be -> bp_multi -> bp
  Tier-A (strict unseen Ariane):     ariane133 -> ariane136

Tests 4 frozen, dev-derived parameter policies (NO holdout tuning, NO LLM login required):
  D0_default       : core_scale=1.00, aspect_ratio=1.00, target_density=0.60 (uninformed baseline)
  D1_static_kb     : core_scale=1.20, aspect_ratio=1.00, target_density=0.60 (PD-03/04 headroom heuristic)
  D2_dev_overlay   : core_scale=1.30, aspect_ratio=1.00, target_density=0.60 (PD-05/06 dev-verified balanced point)
  D3_es03b_stress  : core_scale=1.30, aspect_ratio=0.80, target_density=0.50 (exact SWP-031 dev failure regime -> OOD ES-03b test)

Hard honesty rules:
  1. Always tagged data_provenance = "LIVE_SERVER_DETERMINISTIC_NO_LLM" (is_llm_ablation = False).
  2. Never writes to reports/live_ablation_summary_v1.json (reserved strictly for LLM G0/G1/G2 runs).
  3. Always preserves drc_violations = None, wns_ns = None, tns_ns = None at L1_real_macro_legal.
  4. Never weakens server safety gates (disk >= 20 GB, pd01 <= 450 MB, active_ieda_procs == 0).
  5. Checkpoints every completed trial and refreshes reports incrementally for full resumability.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from live_ablation_driver import DEFAULT_LIVE_SUMMARY, invoke_remote_worker  # noqa: E402

TZ_CN = timezone(timedelta(hours=8))

# Ordered smallest -> largest so Tier-B fast evidence lands first and Tier-A follows cleanly.
DEFAULT_HOLDOUT_ORDER: list[str] = ["bp_be", "bp_multi", "bp", "ariane133", "ariane136"]
TIER_MAP: dict[str, tuple[str, str]] = {
    "ariane133": ("tier_a_strict_unseen_rtl_family", "ariane"),
    "ariane136": ("tier_a_strict_unseen_rtl_family", "ariane"),
    "bp_be": ("tier_b_intra_family_cross_scale", "blackparrot"),
    "bp_multi": ("tier_b_intra_family_cross_scale", "blackparrot"),
    "bp": ("tier_b_intra_family_cross_scale", "blackparrot"),
}

POLICY_MATRIX: list[dict[str, Any]] = [
    {
        "policy_id": "D0_default",
        "label_zh": "默认基线参数（无知识库）",
        "source_ref": "uninformed_default",
        "params": {"core_scale": 1.00, "aspect_ratio": 1.00, "target_density": 0.60, "macro_channel_um": 0.0},
    },
    {
        "policy_id": "D1_static_kb",
        "label_zh": "静态规则扩核（PD-03/04）",
        "source_ref": "EDA-PD-03/04 frozen macro-headroom heuristic",
        "params": {"core_scale": 1.20, "aspect_ratio": 1.00, "target_density": 0.60, "macro_channel_um": 0.0},
    },
    {
        "policy_id": "D2_dev_overlay",
        "label_zh": "开发集经验推荐（PD-05/06）",
        "source_ref": "EDA-PD-05/06 dev-verified balanced point (aspect_ratio=1.0, avoiding SWP-031)",
        "params": {"core_scale": 1.30, "aspect_ratio": 1.00, "target_density": 0.60, "macro_channel_um": 0.0},
    },
    {
        "policy_id": "D3_es03b_stress",
        "label_zh": "SWP-031 发散风险盲测（ES-03b OOD 验证）",
        "source_ref": "EDA-PD-05 SWP-031 exact failure point transferred blind to holdout families",
        "params": {"core_scale": 1.30, "aspect_ratio": 0.80, "target_density": 0.50, "macro_channel_um": 0.0},
    },
]

DEFAULT_JSON_OUT = ROOT / "reports/live_deterministic_holdout_v1.json"
DEFAULT_MD_OUT = ROOT / "reports/EDA-PD-07_零LLM真机留出集对照与ES03b泛化验证报告.md"


def build_trial_plan(cases: list[str] | None = None, policies: list[str] | None = None, *, cpu_threads: int = 4) -> list[dict[str, Any]]:
    selected_cases = cases or list(DEFAULT_HOLDOUT_ORDER)
    for cid in selected_cases:
        if cid not in TIER_MAP:
            raise ValueError(f"REFUSED_NON_READY_OR_NON_HOLDOUT_CASE: {cid!r}")
    selected_policies = [p for p in POLICY_MATRIX if not policies or p["policy_id"] in set(policies)]
    if not selected_policies:
        raise ValueError("No policies selected.")
    threads = max(1, min(4, int(cpu_threads)))
    plan: list[dict[str, Any]] = []
    for cid in selected_cases:
        tier, family = TIER_MAP[cid]
        for pol in selected_policies:
            plan.append({
                "trial_id": f"DET-{cid}-{pol['policy_id']}",
                "case_id": cid,
                "holdout_tier": tier,
                "rtl_family": family,
                "policy_id": pol["policy_id"],
                "label_zh": pol["label_zh"],
                "source_ref": pol["source_ref"],
                "params": dict(pol["params"]),
                "budget": {"cpu_threads": threads, "memory_gb": 8.0},
                "stage_timeout_seconds": 600,
                "placement_timeout_seconds": 1800,
                "run_placement": True,
            })
    return plan


def summarize_results(trials: list[dict[str, Any]], *, planned_count: int) -> dict[str, Any]:
    """Compute tier-separated policy metrics & OOD ES-03b confusion matrix with zero metric conflation."""
    by_policy: dict[str, dict[str, Any]] = {}
    for pol in POLICY_MATRIX:
        pid = pol["policy_id"]
        sub = [t for t in trials if t["policy_id"] == pid]
        if not sub:
            continue
        passed = [t for t in sub if t.get("status") == "PASS"]
        hpwls = [t["hpwl_microns"] for t in passed if t.get("hpwl_microns") is not None]
        ch_vals = [
            (t.get("macro_check") or {}).get("actual_min_channel_um")
            for t in sub
            if (t.get("macro_check") or {}).get("actual_min_channel_um") is not None
        ]
        ovs = [t["final_overflow"] for t in sub if t.get("final_overflow") is not None]
        walls = [t.get("elapsed_wall_seconds", 0.0) for t in sub]
        by_policy[pid] = {
            "total_trials": len(sub),
            "pass_count": len(passed),
            "pass_rate": round(len(passed) / len(sub), 4),
            "fail_count": len(sub) - len(passed),
            "es03b_triggered_count": sum(1 for t in sub if t.get("es03b_triggered")),
            "hpwl_um_mean": round(sum(hpwls) / len(hpwls), 4) if hpwls else None,
            "hpwl_um_present": len(hpwls),
            "min_channel_um_min": min(ch_vals) if ch_vals else None,
            "channel_ge_4um_count": sum(1 for v in ch_vals if v >= 4.0),
            "channel_ge_8um_count": sum(1 for v in ch_vals if v >= 8.0),
            "final_overflow_max": max(ovs) if ovs else None,
            "wall_seconds_total": round(sum(walls), 3),
        }

    # OOD ES-03b confusion matrix across all trials that executed placement
    tp = fp = fn = tn = 0
    for t in trials:
        pl_stage = (t.get("stages") or {}).get("placement")
        if pl_stage is None:
            continue
        actual_fail = not bool(pl_stage.get("ok"))
        pred_stop = bool(t.get("es03b_triggered"))
        if actual_fail and pred_stop:
            tp += 1
        elif (not actual_fail) and pred_stop:
            fp += 1
        elif actual_fail and (not pred_stop):
            fn += 1
        else:
            tn += 1
    es03b_eval = {
        "placement_trials_evaluated": tp + fp + fn + tn,
        "true_stops": tp,
        "false_stops": fp,
        "missed_failures": fn,
        "true_continues": tn,
        "false_stop_rate": round(fp / (fp + tn), 4) if (fp + tn) else None,
        "true_stop_recall": round(tp / (tp + fn), 4) if (tp + fn) else None,
    }

    # Tier-separated table rows for honest reporting (never pooling Tier-A and Tier-B into unseen-RTL claims)
    tiers: dict[str, list[dict[str, Any]]] = {"tier_a_strict_unseen_rtl_family": [], "tier_b_intra_family_cross_scale": []}
    for t in trials:
        tiers.setdefault(t["holdout_tier"], []).append(t)

    # Paired D2 vs D0 HPWL delta per case (only when BOTH passed with pin_based_hpwl_um)
    paired_d2_vs_d0: list[dict[str, Any]] = []
    by_cp = {(t["case_id"], t["policy_id"]): t for t in trials}
    for cid in DEFAULT_HOLDOUT_ORDER:
        t0 = by_cp.get((cid, "D0_default"))
        t2 = by_cp.get((cid, "D2_dev_overlay"))
        if t0 and t2:
            h0, h2 = t0.get("hpwl_microns"), t2.get("hpwl_microns")
            delta_pct = round((h2 - h0) / h0 * 100.0, 2) if (h0 and h2) else None
            paired_d2_vs_d0.append({
                "case_id": cid,
                "holdout_tier": TIER_MAP[cid][0],
                "d0_status": t0.get("status"),
                "d2_status": t2.get("status"),
                "d0_hpwl_um": h0,
                "d2_hpwl_um": h2,
                "d2_vs_d0_hpwl_delta_pct": delta_pct,
                "d0_min_channel_um": (t0.get("macro_check") or {}).get("actual_min_channel_um"),
                "d2_min_channel_um": (t2.get("macro_check") or {}).get("actual_min_channel_um"),
            })

    return {
        "schema_version": "pd07-deterministic-holdout-summary-v1",
        "generated_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "data_provenance": "LIVE_SERVER_DETERMINISTIC_NO_LLM",
        "is_llm_ablation": False,
        "planned_trials": planned_count,
        "completed_trials": len(trials),
        "all_completed": len(trials) == planned_count,
        "stage": "L1_real_macro_legal_plus_ipl",
        "drc_wns_tns_status": "ALL_NULL_UNMEASURED_AT_L1",
        "by_policy": by_policy,
        "es03b_ood_evaluation": es03b_eval,
        "paired_d2_vs_d0": paired_d2_vs_d0,
        "tier_counts": {k: len(v) for k, v in tiers.items()},
        "trials": trials,
    }


def render_markdown_report(summary: dict[str, Any]) -> str:
    lines = [
        "# EDA-PD-07 零 LLM 真机留出集规则对照与 ES-03b 跨族泛化验证报告",
        "",
        f"> 生成时间：`{summary['generated_at']}` ｜ 数据来源：**`{summary['data_provenance']}`** ｜ 进度：`{summary['completed_trials']} / {summary['planned_trials']}`",
        ">",
        "> **诚实声明**：本报告**不含任何 LLM 调用或伪造 token**（本机与 `office` 均无免登录公共模型接口，用户明确不启用个人登录），仅检验开发集冻结规则（`EDA-PD-03/04/05/06`）在 5 个留出集上的真实 `bwrap` 隔离 `iEDA`（`floorplan -> macro_placement -> placement`）物理表现及 `ES-03b` 跨 RTL 家族泛化能力。真正的三组 LLM 消融（`G0/G1/G2`）汇总文件 `reports/live_ablation_summary_v1.json` 保持未写入状态。",
        "",
        "## 一、按策略汇总（`L1_real_macro_legal + iPL`，`DRC/WNS/TNS` 严格保持 `null`）",
        "",
        "| 策略 | 试验数 | PASS | FAIL | ES-03b 触发 | 最小宏观间距下界 (um) | `>= 4um` / `>= 8um` | 最大 `overflow` | 总耗时 (s) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for pid, st in summary["by_policy"].items():
        lines.append(
            f"| `{pid}` | {st['total_trials']} | {st['pass_count']} | {st['fail_count']} | "
            f"{st['es03b_triggered_count']} | {st['min_channel_um_min']} | "
            f"{st['channel_ge_4um_count']} / {st['channel_ge_8um_count']} | "
            f"{st['final_overflow_max']} | {st['wall_seconds_total']} |"
        )

    es = summary["es03b_ood_evaluation"]
    lines.extend([
        "",
        "## 二、`ES-03b`（`final_overflow > 0.10` / 发散）跨 RTL 家族 OOD 评估",
        "",
        f"- 已评估 `placement` 运行数：`{es['placement_trials_evaluated']}`",
        f"- `true_stops = {es['true_stops']}`、`false_stops = {es['false_stops']}`、`missed_failures = {es['missed_failures']}`、`true_continues = {es['true_continues']}`",
        f"- 误停率（FSR）：`{es['false_stop_rate']}` ｜ 真停召回率（Recall）：`{es['true_stop_recall']}`",
        "",
        "## 三、逐用例真机结果明细（严格分离 Tier-A 与 Tier-B）",
        "",
        "| 层级 | 用例 | 策略 | 状态 | `HPWL (um)` | 最小宏间距 (um) | `iPL` 违例 | `overflow` | 发散 | `ES-03b` | 耗时 (s) |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ])
    for t in summary["trials"]:
        tier_short = "Tier-A" if t["holdout_tier"].startswith("tier_a") else "Tier-B"
        ps = t.get("placement_summary") or {}
        viol = ps.get("total_legality_violations")
        ch = (t.get("macro_check") or {}).get("actual_min_channel_um")
        lines.append(
            f"| {tier_short} | `{t['case_id']}` | `{t['policy_id']}` | `{t.get('status')}` | "
            f"{t.get('hpwl_microns')} | {ch} | {viol} | {t.get('final_overflow')} | "
            f"{t.get('nesterov_divergence_detected')} | {t.get('es03b_triggered')} | {t.get('elapsed_wall_seconds')} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_campaign(
    *,
    out_dir: Path,
    cases: list[str] | None = None,
    policies: list[str] | None = None,
    ssh_host: str = "office",
    wait_for_idle: bool = False,
    poll_seconds: int = 60,
    max_wait_seconds: int = 36000,
    max_active_procs: int = 0,
    cpu_threads: int = 4,
    resume: bool = True,
    json_out: Path = DEFAULT_JSON_OUT,
    md_out: Path = DEFAULT_MD_OUT,
    worker_fn: Callable[..., dict[str, Any]] = invoke_remote_worker,
    is_mock_test: bool = False,
) -> dict[str, Any]:
    if not is_mock_test and json_out.resolve() == DEFAULT_LIVE_SUMMARY.resolve():
        raise ValueError("REFUSED: deterministic no-LLM run cannot overwrite reports/live_ablation_summary_v1.json")

    bounded_max = max(0, min(8, int(max_active_procs)))
    plan = build_trial_plan(cases=cases, policies=policies, cpu_threads=cpu_threads)
    trials_dir = out_dir / "trials"
    trials_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []

    if not is_mock_test:
        waited = 0
        consecutive_ssh_errors = 0
        while True:
            try:
                pf = worker_fn(ssh_host=ssh_host, preflight=True, timeout_s=60, max_active_procs=bounded_max)
                consecutive_ssh_errors = 0
            except Exception as exc:
                consecutive_ssh_errors += 1
                if not wait_for_idle or consecutive_ssh_errors >= 20 or waited >= max_wait_seconds:
                    raise
                print(
                    f"[{datetime.now(TZ_CN).isoformat(timespec='seconds')}] transient SSH preflight error "
                    f"({consecutive_ssh_errors}/20): {str(exc)[:200]}",
                    flush=True,
                )
                time.sleep(poll_seconds)
                waited += poll_seconds
                continue
            gates = pf["safety_gates"]
            needed = sorted({p["case_id"] for p in plan})
            miss = [c for c in needed if c not in pf["ready_holdout_cases"]]
            if miss:
                raise RuntimeError(f"Holdout cases missing read-only assets on {ssh_host}: {miss}")
            if not (pf["tools"]["ieda_sha_ok"] and pf["tools"]["hmetis_sha_ok"]):
                raise RuntimeError(f"Pinned tool SHA mismatch on {ssh_host}: {pf['tools']}")
            if gates["allowed"]:
                print(
                    f"[{datetime.now(TZ_CN).isoformat(timespec='seconds')}] office gates OK "
                    f"(disk={gates['disk_avail_gb']}G, pd01={gates['pd01_mb']}M, active={gates['active_ieda_procs']}/{bounded_max}, threads={cpu_threads}). "
                    f"Starting {len(plan)} deterministic trials.",
                    flush=True,
                )
                break
            if not wait_for_idle or waited >= max_wait_seconds:
                raise RuntimeError(f"BLOCKED_BY_SAFETY_GATE on {ssh_host}: {gates['blocked_reasons']}")
            print(
                f"[{datetime.now(TZ_CN).isoformat(timespec='seconds')}] waiting for slot "
                f"({waited}s/{max_wait_seconds}s): {gates['blocked_reasons']}",
                flush=True,
            )
            time.sleep(poll_seconds)
            waited += poll_seconds

    for idx, item in enumerate(plan, 1):
        ckpt = trials_dir / f"{item['trial_id']}.json"
        if resume and ckpt.is_file():
            cached = json.loads(ckpt.read_text(encoding="utf-8"))
            if cached.get("status") not in {"BLOCKED_BY_SAFETY_GATE", "SSH_EXEC_ERROR"}:
                results.append(cached)
                print(f"[{idx}/{len(plan)}] RESUMED {item['trial_id']} status={cached.get('status')}", flush=True)
                continue

        spec = {
            "case_id": item["case_id"],
            "episode_id": "det_holdout_v1",
            "attempt_id": item["trial_id"],
            "run_placement": item["run_placement"],
            "stage_timeout_seconds": item["stage_timeout_seconds"],
            "placement_timeout_seconds": item["placement_timeout_seconds"],
            "max_active_procs": bounded_max,
            "params": item["params"],
            "budget": item["budget"],
        }
        print(f"[{idx}/{len(plan)}] RUN {item['trial_id']} params={item['params']}", flush=True)
        try:
            rec = worker_fn(ssh_host=ssh_host, run_spec=spec, timeout_s=2700)
        except Exception as exc:
            rec = {"status": "SSH_EXEC_ERROR", "error": str(exc)[:600], "elapsed_wall_seconds": 0.0}

        if rec.get("status") == "BLOCKED_BY_SAFETY_GATE" and wait_for_idle and not is_mock_test:
            # Wait politely and retry once if another lxq_intern job started mid-campaign
            waited_mid = 0
            while rec.get("status") == "BLOCKED_BY_SAFETY_GATE" and waited_mid < max_wait_seconds:
                print(f"  paused by safety gate: {rec.get('safety_gates', {}).get('blocked_reasons')}", flush=True)
                time.sleep(poll_seconds)
                waited_mid += poll_seconds
                rec = worker_fn(ssh_host=ssh_host, run_spec=spec, timeout_s=2700)

        merged = {
            "trial_id": item["trial_id"],
            "case_id": item["case_id"],
            "holdout_tier": item["holdout_tier"],
            "rtl_family": item["rtl_family"],
            "policy_id": item["policy_id"],
            "label_zh": item["label_zh"],
            "source_ref": item["source_ref"],
            "params": item["params"],
            "drc_violations": None,
            "wns_ns": None,
            "tns_ns": None,
            **{k: v for k, v in rec.items() if k not in {"case_id", "params"}},
        }
        ckpt.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        results.append(merged)
        print(
            f"[{idx}/{len(plan)}] DONE {item['trial_id']} status={merged.get('status')} "
            f"hpwl={merged.get('hpwl_microns')} ch={(merged.get('macro_check') or {}).get('actual_min_channel_um')} "
            f"ov={merged.get('final_overflow')} es03b={merged.get('es03b_triggered')} t={merged.get('elapsed_wall_seconds')}s",
            flush=True,
        )

        # Refresh summary incrementally after every trial
        snap = summarize_results(results, planned_count=len(plan))
        if is_mock_test:
            snap["data_provenance"] = "SIMULATED_DRY_RUN_SMOKE_ONLY"
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(snap, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(render_markdown_report(snap), encoding="utf-8")

    final = summarize_results(results, planned_count=len(plan))
    if is_mock_test:
        final["data_provenance"] = "SIMULATED_DRY_RUN_SMOKE_ONLY"
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(final, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.write_text(render_markdown_report(final), encoding="utf-8")
    return final


def main() -> None:
    ap = argparse.ArgumentParser(description="EDA-PD-07 zero-LLM real-server deterministic holdout evaluation")
    ap.add_argument("--cases", nargs="*", default=None)
    ap.add_argument("--policies", nargs="*", default=None)
    ap.add_argument("--ssh-host", type=str, default="office")
    ap.add_argument("--wait-for-idle", action="store_true")
    ap.add_argument("--poll-seconds", type=int, default=60)
    ap.add_argument("--max-wait-seconds", type=int, default=36000)
    ap.add_argument("--max-active-procs", type=int, default=0, help="Max existing lxq_intern proc lines allowed (0..8; remote-server.json concurrency=4)")
    ap.add_argument("--cpu-threads", type=int, default=4, help="OMP/iPL threads per trial (1..4)")
    ap.add_argument("--no-resume", action="store_true")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "runs/deterministic_holdout_v1")
    ap.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT)
    ap.add_argument("--md-out", type=Path, default=DEFAULT_MD_OUT)
    args = ap.parse_args()

    res = run_campaign(
        out_dir=args.out_dir,
        cases=args.cases,
        policies=args.policies,
        ssh_host=args.ssh_host,
        wait_for_idle=args.wait_for_idle,
        poll_seconds=args.poll_seconds,
        max_wait_seconds=args.max_wait_seconds,
        max_active_procs=args.max_active_procs,
        cpu_threads=args.cpu_threads,
        resume=not args.no_resume,
        json_out=args.json_out,
        md_out=args.md_out,
    )
    print(json.dumps({
        "data_provenance": res["data_provenance"],
        "completed_trials": res["completed_trials"],
        "planned_trials": res["planned_trials"],
        "es03b_ood_evaluation": res["es03b_ood_evaluation"],
        "json_out": str(args.json_out),
        "md_out": str(args.md_out),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
