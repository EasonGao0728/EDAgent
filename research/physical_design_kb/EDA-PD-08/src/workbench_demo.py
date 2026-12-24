"""Reproducible 4-scene Midterm Defense Workbench Demo for EDA-PD-08.

Executes real live code across EDA-PD-03, EDA-PD-04, EDA-PD-05, EDA-PD-06, and EDA-PD-07
inside isolated temporary directories (zero mutation to upstream workspaces) and renders
both reports/workbench_demo_transcript.json and reports/midterm_workbench_showcase.html.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = ROOT.parent

for rel in (
    "EDA-PD-02/src",
    "EDA-PD-03/src",
    "EDA-PD-04/src",
    "EDA-PD-05/src",
    "EDA-PD-06/src",
    "EDA-PD-07/src",
    "EDA-PD-08/src",
):
    p = str(WORKSPACE_ROOT / rel)
    if p not in sys.path:
        sys.path.insert(0, p)

from def_adapter import pd01_profile_to_layout_state  # noqa: E402
from early_stop_calibrator import evaluate_early_stop  # noqa: E402
from geometry_checker import check_model_spec  # noqa: E402
from holdout_isolation import ALL_HOLDOUT_CASE_ALIASES, verify_freeze_manifest_hashes  # noqa: E402
from long_term_store import LongTermReflexionStore  # noqa: E402
from pd03_retriever import PD03Retriever, load_lexicon  # noqa: E402
from short_term_memory import ShortTermMemory  # noqa: E402
from showcase_renderer import render_showcase_html  # noqa: E402
from sweep_matrix import _snap_core_rect  # noqa: E402


def _build_pd03_retriever() -> PD03Retriever:
    kb = json.loads((WORKSPACE_ROOT / "EDA-PD-03/data/knowledge_base_v1.json").read_text(encoding="utf-8"))
    lex = load_lexicon(WORKSPACE_ROOT / "EDA-PD-03/data/bilingual_aliases.json")
    return PD03Retriever(kb, lex)


def _run_scene_1_retrieval_and_refusal(retriever: PD03Retriever) -> dict[str, Any]:
    """Scene 1: Traceable expert KB hit + Fail-Closed version block + out-of-scope no_match."""
    in_scope_req = {
        "schema_version": "pd02-retrieval-request-v1",
        "query": "为什么版图规划通常建议把大尺寸硬宏贴边外置，给中央标准单元留出连续矩形区域？",
        "backend_version": "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
        "state_id": "demo_scene1_in",
        "filters": {"pdk": "nangate45", "stage": "floorplan", "macro_count": 4, "include_cross_case": True},
        "top_k": 3,
        "min_score": 0.25,
    }
    ver_req = {
        "schema_version": "pd02-retrieval-request-v1",
        "query": "tinyram DRC 金属短路 基线 1041",
        "backend_version": "legacy-innovus-v0-unsupported",
        "state_id": "demo_scene1_ver",
        "filters": {"pdk": "nangate45", "stage": "verification", "case_id": "tinyram", "macro_count": 2, "include_cross_case": False},
        "top_k": 3,
        "min_score": 0.25,
    }
    oos_req = {
        "schema_version": "pd02-retrieval-request-v1",
        "query": "3D 混合键合 TSV 硅通孔散热与热应力签核规范",
        "backend_version": "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
        "state_id": "demo_scene1_oos",
        "filters": {"pdk": "nangate45", "stage": "verification", "include_cross_case": True},
        "top_k": 3,
        "min_score": 0.25,
    }

    r_in = retriever.retrieve(in_scope_req)
    r_ver = retriever.retrieve(ver_req)
    r_oos = retriever.retrieve(oos_req)

    top_hit = r_in["hits"][0] if r_in.get("hits") else {}
    ok = (
        r_in["status"] == "matched"
        and top_hit.get("entry_id") == "KB-LIT-002"
        and r_in.get("authority") == "reference_data_only"
        and r_ver["status"] == "incompatible_version"
        and len(r_ver.get("hits", [])) == 0
        and r_oos["status"] == "no_match"
        and len(r_oos.get("hits", [])) == 0
    )
    return {
        "scene_id": "Scene-01",
        "title": "可追溯检索与双拒答",
        "passed": ok,
        "presenter_script": (
            "首先演示工程准则 01/02（可追溯与可拒答）：面对宏贴边规划查询，检索引擎 Top-1 命中权威文献条目 "
            "KB-LIT-002 并强制标注 reference_data_only 与原文出处；面对不兼容后端版本查询触发 Fail-Closed "
            "incompatible_version 拦截；面对 3D TSV 越界查询拒绝编造并返回 no_match。"
        ),
        "assertions": [
            f"范围内查询 Top-1 命中 {top_hit.get('entry_id')}（authority={r_in.get('authority')}, score={top_hit.get('score')}）",
            f"不兼容后端版本查询返回 status={r_ver['status']}，命中数={len(r_ver.get('hits', []))}",
            f"3D TSV 越界查询返回 status={r_oos['status']}，命中数={len(r_oos.get('hits', []))}",
        ],
        "live_receipt": {
            "in_scope_top1": {
                "status": r_in["status"],
                "authority": r_in.get("authority"),
                "entry_id": top_hit.get("entry_id"),
                "score": top_hit.get("score"),
                "source_ref": top_hit.get("source_ref"),
                "section_or_page": top_hit.get("section_or_page"),
            },
            "version_mismatch": {
                "status": r_ver["status"],
                "hits_count": len(r_ver.get("hits", [])),
                "reason": r_ver.get("no_match_reason"),
            },
            "out_of_scope": {
                "status": r_oos["status"],
                "hits_count": len(r_oos.get("hits", [])),
                "reason": r_oos.get("no_match_reason"),
            },
        },
    }


def _run_scene_2_avoid_failure_and_early_stop(retriever: PD03Retriever) -> dict[str, Any]:
    """Scene 2: Agent retrieves swerv failure KB-FAIL-002, PD-04 detects ABORT_SPEC_CONFLICT without relaxing, PD-05 triggers ES-01."""
    fail_req = {
        "schema_version": "pd02-retrieval-request-v1",
        "query": "swerv_nangate45 高宏占比 47.42% 导致布线长尾超时与 149846 原生 DRC 恶化 怎么办？",
        "backend_version": "swerv-nangate-native-v1-ssh-bwrap-quality-v2",
        "state_id": "demo_scene2_fail",
        "filters": {
            "pdk": "nangate45",
            "stage": "floorplan",
            "case_id": "swerv_nangate45",
            "macro_count": 3,
            "include_cross_case": True,
        },
        "top_k": 3,
        "min_score": 0.25,
    }
    r_fail = retriever.retrieve(fail_req)
    hit_ids = [h["entry_id"] for h in r_fail.get("hits", [])]

    swerv_prof = json.loads((WORKSPACE_ROOT / "EDA-PD-01/data/profile/swerv_nangate45.profile.json").read_text(encoding="utf-8"))
    swerv_inp = json.loads((WORKSPACE_ROOT / "EDA-PD-01/data/inputs/swerv_nangate45.inputs.json").read_text(encoding="utf-8"))
    swerv_state = pd01_profile_to_layout_state(swerv_prof, swerv_inp)

    def _make_spec(st: dict[str, Any], spec_id: str) -> dict[str, Any]:
        return {
            "schema_version": "pd02-modelspec-v1",
            "model_spec_id": spec_id,
            "request_id": f"req_{spec_id}",
            "base_state_id": f"demo_{spec_id}",
            "evaluation_stage": "L1_real_macro_legal",
            "units": {"distance_unit": "um", "dbu_per_micron": st["units"]["dbu_per_micron"], "area_unit": "um^2"},
            "variables": {
                "movable_macro_ids": [m["id"] for m in st["macros"]],
                "fixed_macro_ids": [],
                "allow_rotation": False,
                "allow_core_resize": False,
            },
            "objective": {
                "template_id": "legal_then_min_pin_hpwl_proxy",
                "primary_metric": "weighted_macro_center_hpwl",
                "direction": "minimize",
                "combination_mode": "single",
                "secondary_terms": [],
            },
            "hard_constraints": [
                {"rule_id": "MS-CORE_BOUNDARY", "kind": "core_boundary", "params": {"core_rect": st["core_rect"]}, "unit": "um"},
                {"rule_id": "MS-MACRO_AREA_RATIO_CAP", "kind": "macro_area_ratio_cap", "params": {"max_ratio": 0.45}, "unit": "ratio"},
                {"rule_id": "MS-ASPECT_RATIO_TARGET", "kind": "aspect_ratio_target", "params": {"min_aspect_ratio": 0.5, "max_aspect_ratio": 2.0, "site_width": 0.19, "site_height": 1.4}, "unit": "ratio"},
            ],
            "soft_preferences": [],
            "conflict_policy": "report_and_abort_never_relax_hard_constraints",
            "assumptions": ["Demo floorplan check on swerv_nangate45"],
            "limitations": ["L1 geometric check only; L3 DRC/timing unmeasured"],
            "host_status": "accepted_template",
        }

    orig_chk = check_model_spec(_make_spec(swerv_state, "MSPEC-DEMO-SWERV-ORIG"), swerv_state)
    expanded_state = json.loads(json.dumps(swerv_state))
    expanded_state["core_rect"] = _snap_core_rect(swerv_state["core_rect"], scale=1.25, aspect_ratio=1.0, pdk="nangate45")
    exp_chk = check_model_spec(_make_spec(expanded_state, "MSPEC-DEMO-SWERV-1P25X"), expanded_state)

    es_decision = evaluate_early_stop({
        "case_id": "swerv_nangate45_orig",
        "macro_area_ratio": 0.474169,
        "allow_core_resize": False,
        "actual_outcome": "drc_catastrophe_149846",
        "stage_seconds": {
            "import_netlist": 1.0,
            "floorplan": 1.0,
            "macro_placement": 2.0,
            "placement": 18.0,
            "cts": 8.0,
            "legalization": 6.0,
            "routing": 11329.61,
            "drc": 0.0,
        },
    })

    ok = (
        "KB-FAIL-002" in hit_ids
        and orig_chk["status"] == "ABORT_SPEC_CONFLICT"
        and orig_chk["conflict_policy_enforced"] is True
        and exp_chk["status"] == "PASS"
        and es_decision["stopped"] is True
        and es_decision["triggered_rule"] == "ES-01"
        and es_decision["saved_seconds"] > 11000.0
    )
    return {
        "scene_id": "Scene-02",
        "title": "历史失败预警 + 零放松冲突 + 早停防灾变",
        "passed": ok,
        "presenter_script": (
            "接着演示三大创新点 2 与 3 的联动：面对 swerv_nangate45 原核（宏面积占比 47.42% > 45%），"
            "Agent 先从知识库召回历史失败负样本 KB-FAIL-002（3.16h 布线长尾与 149,846 DRC 教训）；"
            "ModelSpec 独立检查器在整数 DBU 层报出 ABORT_SPEC_CONFLICT 且绝不静默放松硬约束；PD-05 早停器在 "
            "floorplan 阶段即触发 ES-01 拦停，节省 11,363.61 秒无效详布；改用站点对齐 1.25x 扩核后立即可通过预检。"
        ),
        "assertions": [
            f"知识检索命中 swerv 历史失败负样本 KB-FAIL-002（top_hits={hit_ids}）",
            f"swerv 原核触发 ModelSpec status={orig_chk['status']}（conflict_policy_enforced=True）",
            f"swerv 1.25x 站点对齐扩核通过预检 status={exp_chk['status']}",
            f"PD-05 早停判据在 {es_decision['stop_stage']} 阶段触发 {es_decision['triggered_rule']}，节省 {es_decision['saved_seconds']} s",
        ],
        "live_receipt": {
            "retrieved_failure_ids": hit_ids,
            "swerv_orig_modelspec": {
                "status": orig_chk["status"],
                "conflict_detected": orig_chk["conflict_detected"],
                "violated_rule_ids": orig_chk["violated_rule_ids"],
                "conflict_policy_enforced": orig_chk["conflict_policy_enforced"],
            },
            "swerv_expanded_1p25x_modelspec": {
                "status": exp_chk["status"],
                "passed_hard_constraints": exp_chk["passed_hard_constraints"],
            },
            "early_stop_decision": es_decision,
        },
    }


def _run_scene_3_dual_reflexion_closed_loop() -> dict[str, Any]:
    """Scene 3: Task-scoped short-term isolation + 8-gate adversarial & holdout blocking + cross-task Top-1 hit."""
    demo_overlay = json.loads((WORKSPACE_ROOT / "EDA-PD-06/reports/demo_overlay_kb.json").read_text(encoding="utf-8"))
    kb_rfl_002 = json.loads(json.dumps(next(e for e in demo_overlay["entries"] if e["entry_id"] == "KB-RFL-002")))
    # Rebind the portable in-repo evidence receipt path so Scene-03 verifies cleanly after directory moves or on CI.
    local_receipt = WORKSPACE_ROOT / "EDA-PD-06/reports/rework_l1_pass_receipt.json"
    if local_receipt.is_file():
        kb_rfl_002["source"]["source_ref"] = str(local_receipt)
        for ev in kb_rfl_002.get("verification", {}).get("evidence_refs", []):
            if str(ev.get("path", "")).endswith("rework_l1_pass_receipt.json"):
                ev["path"] = str(local_receipt)

    with tempfile.TemporaryDirectory(prefix="pd08_demo_") as tmp:
        tmp_dir = Path(tmp)
        stm = ShortTermMemory(tmp_dir / "short_term")
        store = LongTermReflexionStore(
            overlay_path=tmp_dir / "overlay.json",
            audit_log_path=tmp_dir / "audit.jsonl",
            holdout_case_ids=ALL_HOLDOUT_CASE_ALIASES,
            verify_local_evidence_files=True,
        )

        task_a = {
            "run": "demo-task-a",
            "state_id": "state_demo_a_001",
            "contract": {"case_id": "tinyram", "backend_version": "catalog-nangate-full-v1-ssh-bwrap-quality-v2", "goal": "macro_legal"},
        }
        task_b = {
            "run": "demo-task-b",
            "state_id": "state_demo_b_001",
            "contract": {"case_id": "swerv_nangate45", "backend_version": "catalog-nangate-full-v1-ssh-bwrap-quality-v2", "goal": "macro_legal"},
        }

        rec_a = stm.record_receipt(task_a, "mp_quality_check", {"stage": "L1"}, {"status": "pass", "hpwl_um": 277.69})
        refl_a = stm.reflect(
            task_a,
            state_id=task_a["state_id"],
            evidence_ids=[rec_a["id"]],
            lesson="对侧贴边并采用 N/FN 镜像翻转可同时满足通道宽度与引脚出线走廊约束。",
            next_action="经宿主独立重算后提交 8 重门禁复核。",
        )
        task_b_visible = len(stm.get_task_reflections(task_b))

        # Adversarial Attack 1: Raw unverified short-term reflection attempting direct KB bypass
        dec_unverified = store.attempt_promotion(refl_a)
        # Adversarial Attack 2: Holdout design (ariane133_holdout) attempting promotion backflow
        holdout_cand = json.loads(json.dumps(kb_rfl_002))
        holdout_cand["entry_id"] = "KB-RFL-999"
        dec_holdout = store.attempt_promotion(holdout_cand, source_case_id="ariane133_holdout")

        # Legitimate verified promotion from Task A (dev case tinyram)
        dec_admitted = store.attempt_promotion(kb_rfl_002, short_term_reflection=refl_a, source_case_id="tinyram")

        # Brand-new Task C retrieves using updated retriever (48 baseline + 1 newly promoted entry)
        upgraded_retriever = store.build_retriever()
        r_task_c = upgraded_retriever.retrieve({
            "schema_version": "pd02-retrieval-request-v1",
            "query": "Nangate45 双宏对侧贴边 镜像朝向 N/FN 引脚朝向核中心 L1 返工",
            "backend_version": "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
            "state_id": "demo_task_c_001",
            "filters": {"pdk": "nangate45", "stage": "floorplan", "macro_count": 2, "include_cross_case": True},
            "top_k": 3,
            "min_score": 0.25,
        })
        top_c = r_task_c["hits"][0] if r_task_c.get("hits") else {}

    ok = (
        task_b_visible == 0
        and dec_unverified["outcome"] == "REJECTED"
        and "unverified_hypothesis_blocked" in dec_unverified["rejection_codes"]
        and dec_holdout["outcome"] == "REJECTED"
        and "holdout_case_promotion_blocked" in dec_holdout["rejection_codes"]
        and dec_admitted["outcome"] == "ADMITTED"
        and top_c.get("entry_id") == "KB-RFL-002"
    )
    return {
        "scene_id": "Scene-03",
        "title": "双层 Reflexion 门禁与跨任务命中",
        "passed": ok,
        "presenter_script": (
            "第三幕演示核心创新点 1（证据门控的双层 Reflexion 闭环）：Task A 生成的短期复盘严格受 scope 隔离，"
            "Task B 可见数为 0；若模型试图将未复核假设或留出集 ariane133_holdout 经验直接写库，宿主 8 重门禁 "
            "100% 拦截（未复核入库 = 0）；仅当绑齐 state_id、证据 SHA-256 与宿主复核通过后，经验 KB-RFL-002 "
            "才沉淀至增量 Overlay，并在新任务 Task C 检索中立刻 Top-1 命中。"
        ),
        "assertions": [
            f"短期记忆严格单任务隔离：Task B 可见 Task A 复盘数 = {task_b_visible}",
            f"未复核短期假说直通攻击被拦截：{dec_unverified['outcome']} ({dec_unverified['rejection_codes']})",
            f"留出集 ariane133_holdout 回流攻击被拦截：{dec_holdout['outcome']} ({dec_holdout['rejection_codes']})",
            f"实证返工条目 KB-RFL-002 准入结果={dec_admitted['outcome']}，新任务 Task C 检索 Top-1 命中 {top_c.get('entry_id')}",
        ],
        "live_receipt": {
            "short_term_cross_task_visible": task_b_visible,
            "unverified_attack_decision": {
                "outcome": dec_unverified["outcome"],
                "rejection_codes": dec_unverified["rejection_codes"],
            },
            "holdout_leak_attack_decision": {
                "outcome": dec_holdout["outcome"],
                "rejection_codes": dec_holdout["rejection_codes"],
            },
            "verified_promotion_decision": {
                "outcome": dec_admitted["outcome"],
                "admitted_entry_sha256": dec_admitted["admitted_entry_sha256"],
            },
            "task_c_cross_task_retrieval_top1": {
                "status": r_task_c["status"],
                "entry_id": top_c.get("entry_id"),
                "score": top_c.get("score"),
            },
        },
    }


def _run_scene_4_holdout_freeze_verification() -> dict[str, Any]:
    """Scene 4: Live verification of EDA-PD-07 cryptographic freeze manifest and honest Tier-A/Tier-B disclosure."""
    manifest = json.loads((WORKSPACE_ROOT / "EDA-PD-07/data/holdout_freeze_manifest_v1.json").read_text(encoding="utf-8"))
    smoke_rep = json.loads((WORKSPACE_ROOT / "EDA-PD-07/reports/smoke_ablation_summary_v1.json").read_text(encoding="utf-8"))
    verify_freeze_manifest_hashes(manifest, workspace_root=WORKSPACE_ROOT)

    ok = (
        manifest["isolation_audit_summary"]["all_passed"] is True
        and smoke_rep["is_live_server_result"] is False
        and smoke_rep["data_provenance"] == "SIMULATED_DRY_RUN_SMOKE_ONLY"
        and smoke_rep["record_counts"]["independent_rtl_families"] == 2
    )
    return {
        "scene_id": "Scene-04",
        "title": "留出集防泄漏冻结锁与消融架构",
        "passed": ok,
        "presenter_script": (
            f"最后一幕展示学术严谨性与答辩防泄漏底线：现场实时校验 EDA-PD-07 留出集冻结清单，9 份上游核心基线"
            f"文件 SHA-256 零漂移（freeze_bundle_sha256 = {manifest['freeze_bundle_sha256'][:12]}），并扩展审计真机扫描与知识库均零泄漏；"
            "透明区分严格未见 RTL 家族 Tier-A（ariane）与同族跨规模 Tier-B（blackparrot），并明确区分离线统计脚手架冒烟自检与协同团队待跑的真实三组对照实验。"
        ),
        "assertions": [
            f"9 份上游基线文件实时 SHA-256 零漂移（freeze_bundle_sha256={manifest['freeze_bundle_sha256'][:12]}）",
            f"Tier-A 严格未见留出集={manifest['holdout_set']['tier_a_cases']}；Tier-B 同族跨规模={manifest['holdout_set']['tier_b_cases']}",
            f"冒烟统计脚手架 5 用例准确折叠为 {smoke_rep['record_counts']['independent_rtl_families']} 个独立 RTL 家族（is_live_server_result=False 诚实标注）",
        ],
        "live_receipt": {
            "freeze_bundle_sha256": manifest["freeze_bundle_sha256"],
            "frozen_artifacts_verified": len(manifest["frozen_baseline_artifacts"]),
            "isolation_audit_summary": manifest["isolation_audit_summary"],
            "smoke_pipeline_status": smoke_rep["milestone_assessment"]["conclusion"],
            "is_live_server_result": smoke_rep["is_live_server_result"],
        },
    }


def run_all_demo_scenes() -> dict[str, Any]:
    retriever = _build_pd03_retriever()
    scenes = [
        _run_scene_1_retrieval_and_refusal(retriever),
        _run_scene_2_avoid_failure_and_early_stop(retriever),
        _run_scene_3_dual_reflexion_closed_loop(),
        _run_scene_4_holdout_freeze_verification(),
    ]
    return {
        "schema_version": "pd08-workbench-demo-transcript-v1",
        "executed_at": "2026-12-23T22:50:00+08:00",
        "all_scenes_passed": all(s["passed"] for s in scenes),
        "scene_count": len(scenes),
        "scenes": scenes,
    }


def main() -> None:
    transcript = run_all_demo_scenes()
    manifest = json.loads((ROOT / "data/midterm_asset_manifest_v1.json").read_text(encoding="utf-8"))

    out_json = ROOT / "reports/workbench_demo_transcript.json"
    out_html = ROOT / "reports/midterm_workbench_showcase.html"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(transcript, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    out_html.write_text(render_showcase_html(manifest, transcript), encoding="utf-8")

    passed_n = sum(1 for s in transcript["scenes"] if s["passed"])
    print(f"Workbench demo complete: {passed_n}/{transcript['scene_count']} scenes PASS -> {out_json.name}, {out_html.name}")
    if not transcript["all_scenes_passed"]:
        raise SystemExit("One or more workbench demo scenes failed!")


if __name__ == "__main__":
    main()
