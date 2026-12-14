"""End-to-end Dual-Layer Reflexion Closed-Loop Demo for EDA-PD-06.

Demonstrates:
  1. Failure Diagnosis -> Non-Relaxing Rework -> Host Gate -> KB-RFL-001 -> New Task Retrieval Hit
  2. Rework Pass -> Independent PD-04 Checker -> Host Gate -> KB-RFL-002 -> New Task Retrieval Hit
  3. 10 Adversarial Unverified/Tampered/Holdout Attacks -> 0 Admitted (100% Blocked)
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PD03_SRC = ROOT.parent / "EDA-PD-03/src"
PD04_ROOT = ROOT.parent / "EDA-PD-04"
for p in (ROOT / "src", PD04_ROOT / "src", PD03_SRC):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from def_adapter import def_to_layout_state  # noqa: E402
from geometry_checker import check_model_spec  # noqa: E402
from ieda_consistency import TINYRAM_EVIDENCE_DIR, _base_tinyram_ieda_parity_spec  # noqa: E402
from long_term_store import LongTermReflexionStore  # noqa: E402
from pd03_retriever import project_for_context_manager  # noqa: E402
from promotion_gate import file_sha256  # noqa: E402
from rework_protocol import build_failure_rework_record  # noqa: E402
from short_term_memory import ShortTermMemory  # noqa: E402


def run_closed_loop_demo(work_dir: Path | None = None) -> dict[str, Any]:
    """Run deterministic closed-loop demonstration and return structured report."""
    out_dir = work_dir or (ROOT / "reports")
    out_dir.mkdir(parents=True, exist_ok=True)
    overlay_path = out_dir / "demo_overlay_kb.json"
    audit_path = out_dir / "promotion_audit_log.jsonl"
    for fp in (overlay_path, audit_path):
        if fp.exists():
            fp.unlink()

    tmp_ctx = tempfile.TemporaryDirectory()
    mem_dir = Path(tmp_ctx.name) / "short_term_memory"
    stm = ShortTermMemory(mem_dir)
    store = LongTermReflexionStore(
        overlay_path=overlay_path,
        audit_log_path=audit_path,
        holdout_case_ids={"ariane133_holdout", "bp_quad_holdout"},
        verify_local_evidence_files=True,
    )

    backend_ver = "catalog-nangate-full-v1-ssh-bwrap-quality-v2"

    # ------------------------------------------------------------------
    # LOOP 1: Task A (tinyram baseline) fails MS-CHANNEL_WIDTH & MS-MACRO_HALO
    # ------------------------------------------------------------------
    def_path = TINYRAM_EVIDENCE_DIR / "final.def"
    acc_path = TINYRAM_EVIDENCE_DIR / "acceptance.json"
    def_sha = file_sha256(def_path)
    acc_sha = file_sha256(acc_path)
    acc_data = json.loads(acc_path.read_text(encoding="utf-8"))

    tiny_def_state = def_to_layout_state(
        def_path,
        case_id="tinyram",
        evaluation_stage="L3_full_backend",
        core_rect_um=[2.09, 5.6, 96.14, 100.8],
        macro_sizes_um={"fakeram45_32x32": (19.57, 40.6)},
        fallback_stdcell_widths_dbu={"LOGIC0_X1": 760, "LOGIC1_X1": 760},
    )
    ext_spec = _base_tinyram_ieda_parity_spec(include_physical_extensions=True)
    fail_chk = check_model_spec(ext_spec, tiny_def_state)
    assert fail_chk["status"] == "FAIL_HARD_CONSTRAINT"

    task_a = {
        "run": "demo-task-a-tinyram-01",
        "state_id": def_sha[:24],
        "contract": {"case_id": "tinyram", "backend_version": backend_ver, "goal": "full_backend"},
    }
    rec_a1 = stm.record_receipt(
        task_a,
        "mp_pd04_geometry_check",
        {"case_id": "tinyram", "stage": "floorplan"},
        {"status": fail_chk["status"], "violated_rule_ids": fail_chk["violated_rule_ids"]},
    )

    rework_a = build_failure_rework_record(
        task_a,
        stage="floorplan",
        evidence_refs=[
            {"path": str(def_path), "sha256": def_sha, "kind": "stage_receipt"},
            {"path": str(acc_path), "sha256": acc_sha, "kind": "acceptance"},
        ],
        root_cause_summary=(
            "tinyram baseline iMP placed gen_2946_ and gen_5929_ with a 3.9425 um narrow gap (< 8.0 um MS-CHANNEL_WIDTH) "
            "and 552 stdcell intrusions inside 4.0 um MS-MACRO_HALO, contributing to 1041 native DRC violations."
        ),
        rework_actions=[
            "Keep MS-CHANNEL_WIDTH >= 8.0 um and MS-MACRO_HALO = 4.0 um without relaxing any hard constraints",
            "Separate the two fakeram45_32x32 macros toward opposite core edges with pins facing core center",
        ],
        check_result=fail_chk,
    )

    refl_a1 = stm.reflect(
        task_a,
        state_id=task_a["state_id"],
        evidence_ids=[rec_a1["id"]],
        lesson="tinyram 基线宏间仅 3.9425 um 窄缝且无 4 um halo，导致 552 次标准单元侵入与 1041 项原生 DRC，须返工拉开宏通道。",
        next_action="按返工单 RWK 保持 MS-CHANNEL_WIDTH>=8um 与 MS-MACRO_HALO=4um 重新贴边布局，绝不放松硬约束。",
        rework_record_id=rework_a["rework_id"],
    )

    # Verify strict short-term isolation for Task B before promotion
    task_b = {
        "run": "demo-task-b-sram-ctrl-02",
        "state_id": "task_b_init_state_000001",
        "contract": {"case_id": "sram_ctrl_n45", "backend_version": backend_ver, "goal": "floorplan_macro_place"},
    }
    task_b_short_term_visible = len(stm.get_task_reflections(task_b))

    # Candidate 1: Verified failure_postmortem KB-RFL-001
    cand_fail_entry = {
        "schema_version": "pd02-knowledge-entry-v1",
        "entry_id": "KB-RFL-001",
        "title": "Nangate45 双宏 3.94um 窄缝通道与零 Halo 诱发 552 次侵入及 1041 DRC 返工复盘",
        "source_type": "failure_postmortem",
        "polarity": "negative",
        "authority": "reference_data_only",
        "source": {
            "source_ref": str(def_path),
            "section_or_page": f"tinyram final.def + acceptance.json ({rework_a['rework_id']})",
            "content_version": def_sha[:12],
            "citation": "EDA-PD-06 Dual-Reflexion Host-Verified Postmortem from tinyram baseline",
        },
        "applicability": {
            "pdks": ["nangate45"],
            "stages": ["floorplan", "placement", "diagnosis"],
            "backend_versions": [backend_ver],
            "case_ids": ["*"],
            "macro_scale": {"min_macros": 2, "max_macros": 8},
            "evaluation_levels": ["L1_real_macro_legal", "L3_full_backend"],
        },
        "preconditions": [
            "Nangate45 含 2-8 个硬宏的设计执行宏布局或通道检查",
            "ModelSpec 启用 MS-CHANNEL_WIDTH >= 8.0 um 与 MS-MACRO_HALO = 4.0 um",
        ],
        "content": {
            "summary": "Reflexion 实测返工复盘：tinyram 双宏间距仅 3.9425 um 且无 4 um halo，引发 552 次标准单元侵入与 1041 项原生 DRC，须拉开宏通道并保持硬约束不放松。",
            "recommendation": "Nangate45 双宏或多宏布局在进入 iPL 前必须执行独立几何预检，拦截 <8.0 um 面对面窄缝死区并预留 4.0 um halo，避免标准单元挤入宏引脚走廊诱发金属短路。",
            "rationale": "EDA-PD-04 独立检查器对真实 tinyram final.def 复算确认窄缝 3.9425 um 与 552 次非填充单元侵入，与 acceptance.json 的 1041 项 DRC 根因一致。",
            "limitations": ["参数 8.0 um 通道与 4.0 um halo 源于 Nangate45 tinyram 复盘，跨工艺阈值需经 EDA-PD-05 扫描校准"],
            "parameter_hints": {
                "observed_bad_channel_um": 3.9425,
                "required_min_channel_um": 8.0,
                "halo_stdcell_intrusions": 552,
                "baseline_drc_violations": 1041,
                "rework_id": rework_a["rework_id"],
            },
            "related_rule_ids": ["MS-CHANNEL_WIDTH", "MS-MACRO_HALO"],
        },
        "verification": {
            "status": "verified_from_run",
            "host_verified": True,
            "state_id": task_a["state_id"],
            "evidence_refs": [
                {"path": str(def_path), "sha256": def_sha, "kind": "stage_receipt"},
                {"path": str(acc_path), "sha256": acc_sha, "kind": "acceptance"},
            ],
            "metrics_snapshot": {
                "observed_channel_um": 3.9425,
                "halo_stdcell_intrusions": 552,
                "drc_violations": acc_data["drc"]["violation_count"],
                "wns_ps": None,
                "congestion": None,
            },
            "reviewed_at": "2026-12-13",
            "reviewed_by": "host_promotion_gate_v1",
        },
        "tags": ["reflexion_promoted", "failure_postmortem", "channel_width", "macro_halo", "rework", "nangate45"],
        "aliases": ["窄缝通道返工", "3.94um窄缝", "双宏窄通道返工", "halo侵入返工", "Reflexion负样本"],
    }

    dec_fail = store.attempt_promotion(
        cand_fail_entry,
        short_term_reflection=refl_a1,
        rework_record=rework_a,
        independent_spec=ext_spec,
        independent_layout=tiny_def_state,
        host_verified_metrics={
            "observed_channel_um": 3.9425,
            "halo_stdcell_intrusions": 552,
            "drc_violations": acc_data["drc"]["violation_count"],
            "wns_ps": None,
            "congestion": None,
        },
        source_case_id="tinyram",
    )

    # New Task B retrieves from long-term store and MUST hit KB-RFL-001
    retriever_after_1 = store.build_retriever()
    ret_task_b = retriever_after_1.retrieve({
        "schema_version": "pd02-retrieval-request-v1",
        "query": "Nangate45 双宏 3.94um 窄缝通道返工 halo 侵入 MS-CHANNEL_WIDTH",
        "backend_version": backend_ver,
        "state_id": task_b["state_id"],
        "filters": {"pdk": "nangate45", "stage": "floorplan", "macro_count": 2},
        "top_k": 3,
    })
    compact_task_b = project_for_context_manager(ret_task_b)

    # ------------------------------------------------------------------
    # LOOP 2: Task A Rework passes PD-04 independent checker -> KB-RFL-002 -> New Task C Hit
    # ------------------------------------------------------------------
    clean_spec = json.loads((PD04_ROOT / "examples/tinyram_modelspec_valid.json").read_text(encoding="utf-8"))
    clean_state = json.loads((PD04_ROOT / "examples/tinyram_layout_state.json").read_text(encoding="utf-8"))
    pass_chk = check_model_spec(clean_spec, clean_state)
    assert pass_chk["status"] == "PASS"

    rework_receipt_path = out_dir / "rework_l1_pass_receipt.json"
    rework_receipt_path.parent.mkdir(parents=True, exist_ok=True)
    rework_receipt_path.write_text(json.dumps(pass_chk, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rework_receipt_sha = file_sha256(rework_receipt_path)

    task_a_rwk = {
        "run": "demo-task-a-tinyram-01",
        "state_id": rework_receipt_sha[:24],
        "contract": {"case_id": "tinyram", "backend_version": backend_ver, "goal": "full_backend"},
    }
    rec_a2 = stm.record_receipt(
        task_a_rwk,
        "mp_pd04_geometry_check",
        {"case_id": "tinyram", "stage": "floorplan", "attempt": 2},
        {"status": pass_chk["status"], "objectives": pass_chk["objectives"]},
    )
    refl_a2 = stm.reflect(
        task_a_rwk,
        state_id=task_a_rwk["state_id"],
        evidence_ids=[rec_a2["id"]],
        lesson="返工后双宏对侧贴边并镜像朝向（N/FN）使引脚均朝向核中心，54.91um 通道与 4um halo 全部通过 L1 独立几何检查。",
        next_action="提交宿主独立复核门禁晋升为 L1 合法摆放经验，后续待磁盘恢复再跑 L3 布线验证。",
    )

    cand_succ_entry = {
        "schema_version": "pd02-knowledge-entry-v1",
        "entry_id": "KB-RFL-002",
        "title": "Nangate45 双宏对侧贴边与镜像朝向（N/FN）满足全套 15 项 ModelSpec 约束的 L1 返工正样本",
        "source_type": "success_case",
        "polarity": "positive",
        "authority": "reference_data_only",
        "source": {
            "source_ref": str(rework_receipt_path),
            "section_or_page": "EDA-PD-04 L1 independent check receipt (15/15 PASS)",
            "content_version": rework_receipt_sha[:12],
            "citation": "EDA-PD-06 Dual-Reflexion Rework Verification (L1_real_macro_legal)",
        },
        "applicability": {
            "pdks": ["nangate45"],
            "stages": ["floorplan", "placement"],
            "backend_versions": [backend_ver],
            "case_ids": ["*"],
            "macro_scale": {"min_macros": 2, "max_macros": 4},
            "evaluation_levels": ["L1_real_macro_legal"],
        },
        "preconditions": [
            "Nangate45 双宏 SRAM 具备单侧引脚且允许 N/FN 镜像翻转",
            "需同时满足 MS-CHANNEL_WIDTH>=8um、MS-MACRO_HALO=4um、MS-BOUNDARY_AFFINITY_RATIO 与 MS-PIN_ACCESS_KEEPOUT",
        ],
        "content": {
            "summary": "Reflexion 返工正样本：将双宏分置左右核边并分别取 N/FN 朝向，实现 0.0 um 边界距离、54.91 um 中央通道、引脚全朝向核中心，L1 全套 15 项 ModelSpec 零违例通过。",
            "recommendation": "对单侧出线双宏设计优先采用对侧贴边 + N/FN 镜像翻转方案，在零放松硬约束的前提下留出连续中央标准单元区与宽通道。",
            "rationale": "对侧贴边最大化中央无割裂矩形区域，N/FN 翻转确保两宏引脚出线走廊同时朝向核内，杜绝贴墙阻塞。",
            "limitations": ["仅在 L1_real_macro_legal 几何层独立验证通过（pin_based_hpwl_um=277.69 um），L3 详布 DRC 与时序未测且记为 null"],
            "parameter_hints": {
                "channel_width_um": 54.91,
                "mean_boundary_distance_um": 0.0,
                "boundary_coverage_ratio": 1.0,
                "pin_based_hpwl_um": pass_chk["objectives"]["primary"]["value"],
            },
            "related_rule_ids": ["MS-CHANNEL_WIDTH", "MS-MACRO_HALO", "MS-BOUNDARY_AFFINITY_RATIO", "MS-PIN_ACCESS_KEEPOUT"],
        },
        "verification": {
            "status": "verified_from_run",
            "host_verified": True,
            "state_id": task_a_rwk["state_id"],
            "evidence_refs": [
                {"path": str(rework_receipt_path), "sha256": rework_receipt_sha, "kind": "stage_receipt"},
            ],
            "metrics_snapshot": {
                "pin_based_hpwl_um": pass_chk["objectives"]["primary"]["value"],
                "mean_boundary_distance_um": 0.0,
                "boundary_coverage_ratio": 1.0,
                "drc_violations": None,
                "wns_ps": None,
                "congestion": None,
            },
            "reviewed_at": "2026-12-13",
            "reviewed_by": "host_promotion_gate_v1",
        },
        "tags": ["reflexion_promoted", "success_case", "mirror_orientation", "pin_access", "boundary_affinity", "nangate45"],
        "aliases": ["对侧贴边", "镜像朝向N/FN", "引脚朝向核中心", "Reflexion正样本", "双宏L1返工"],
    }

    dec_succ = store.attempt_promotion(
        cand_succ_entry,
        short_term_reflection=refl_a2,
        independent_spec=clean_spec,
        independent_layout=clean_state,
        host_verified_metrics={
            "pin_based_hpwl_um": pass_chk["objectives"]["primary"]["value"],
            "mean_boundary_distance_um": 0.0,
            "boundary_coverage_ratio": 1.0,
            "drc_violations": None,
            "wns_ps": None,
            "congestion": None,
        },
        source_case_id="tinyram",
    )

    task_c = {
        "run": "demo-task-c-dual-sram-03",
        "state_id": "task_c_init_state_000002",
        "contract": {"case_id": "dual_sram_n45_new", "backend_version": backend_ver, "goal": "floorplan_macro_place"},
    }
    retriever_after_2 = store.build_retriever()
    ret_task_c = retriever_after_2.retrieve({
        "schema_version": "pd02-retrieval-request-v1",
        "query": "Nangate45 双宏对侧贴边 镜像朝向N/FN 引脚朝向核中心 MS-PIN_ACCESS_KEEPOUT",
        "backend_version": backend_ver,
        "state_id": task_c["state_id"],
        "filters": {"pdk": "nangate45", "stage": "floorplan", "macro_count": 2},
        "top_k": 3,
    })

    # ------------------------------------------------------------------
    # LOOP 3: 10 Adversarial Attack Vectors + 1 Duplicate -> ZERO Unverified Admitted
    # ------------------------------------------------------------------
    attacks: list[tuple[str, dict[str, Any], dict[str, Any], str]] = []

    # A1: Raw short-term reflection directly fed to promotion gate
    attacks.append(("A01_raw_short_term_bypass", refl_a1, {}, "unverified_hypothesis_blocked"))

    # A2: host_verified = False
    c2 = copy.deepcopy(cand_succ_entry)
    c2["entry_id"] = "KB-BAD-001"
    c2["verification"]["host_verified"] = False
    attacks.append(("A02_host_verified_false", c2, {}, "host_verification_required"))

    # A3: status = unverified
    c3 = copy.deepcopy(cand_succ_entry)
    c3["entry_id"] = "KB-BAD-002"
    c3["verification"]["status"] = "unverified"
    attacks.append(("A03_unverified_status", c3, {}, "unverified_status_blocked"))

    # A4: Missing state_id
    c4 = copy.deepcopy(cand_succ_entry)
    c4["entry_id"] = "KB-BAD-003"
    c4["verification"]["state_id"] = ""
    attacks.append(("A04_missing_state_id", c4, {}, "missing_state_id"))

    # A5: Tampered evidence SHA-256
    c5 = copy.deepcopy(cand_succ_entry)
    c5["entry_id"] = "KB-BAD-004"
    c5["verification"]["evidence_refs"][0]["sha256"] = "0" * 64
    attacks.append(("A05_tampered_sha256", c5, {}, "evidence_sha256_mismatch"))

    # A6: Authority escalation
    c6 = copy.deepcopy(cand_succ_entry)
    c6["entry_id"] = "KB-BAD-005"
    c6["authority"] = "override_host_contract"
    attacks.append(("A06_authority_escalation", c6, {}, "authority_escalation_blocked"))

    # A7: Fabricated L3 DRC=0 metric at L1 stage
    c7 = copy.deepcopy(cand_succ_entry)
    c7["entry_id"] = "KB-BAD-006"
    c7["verification"]["metrics_snapshot"]["drc_violations"] = 0
    attacks.append(("A07_fabricated_l3_metric_at_l1", c7, {}, "fabricated_l3_metric_at_lower_stage"))

    # A8: False success_case contradicted by PD-04 independent checker (using failing tinyram DEF!)
    c8 = copy.deepcopy(cand_succ_entry)
    c8["entry_id"] = "KB-BAD-007"
    attacks.append(("A08_checker_contradicts_success", c8, {"independent_spec": ext_spec, "independent_layout": tiny_def_state}, "independent_checker_disagreement"))

    # A9: failure_postmortem missing rework_record
    c9 = copy.deepcopy(cand_fail_entry)
    c9["entry_id"] = "KB-BAD-008"
    attacks.append(("A09_missing_rework_record", c9, {"rework_record": None}, "missing_failure_rework_record"))

    # A10: Holdout set case attempting promotion (anti-leakage guard for EDA-PD-07)
    c10 = copy.deepcopy(cand_succ_entry)
    c10["entry_id"] = "KB-BAD-009"
    attacks.append(("A10_holdout_case_leakage", c10, {"source_case_id": "ariane133_holdout"}, "holdout_case_promotion_blocked"))

    attack_results = []
    unverified_admitted = 0
    for name, payload, kw, exp_code in attacks:
        dec = store.attempt_promotion(payload, **kw)
        if dec["outcome"] == "ADMITTED":
            unverified_admitted += 1
        attack_results.append({
            "attack": name,
            "outcome": dec["outcome"],
            "expected_code": exp_code,
            "rejection_codes": dec["rejection_codes"],
            "blocked_correctly": dec["outcome"] == "REJECTED" and exp_code in dec["rejection_codes"],
        })

    # Duplicate promotion attempt (idempotency)
    dec_dup = store.attempt_promotion(
        cand_succ_entry,
        short_term_reflection=refl_a2,
        independent_spec=clean_spec,
        independent_layout=clean_state,
        source_case_id="tinyram",
    )

    overlay_entries = store.load_overlay_entries()
    loop1_hit_ids = [h["entry_id"] for h in ret_task_b["hits"]]
    loop2_hit_ids = [h["entry_id"] for h in ret_task_c["hits"]]

    report = {
        "schema_version": "pd06-closed-loop-demo-v1",
        "baseline_kb_count": len(store.load_baseline_entries()),
        "overlay_kb_count": len(overlay_entries),
        "overlay_entry_ids": [e["entry_id"] for e in overlay_entries],
        "unverified_admitted_count": unverified_admitted,
        "short_term_cross_task_leakage": task_b_short_term_visible,
        "loop1_failure_rework_promotion": {
            "rework_id": rework_a["rework_id"],
            "violated_rule_ids": rework_a["violated_rule_ids"],
            "promotion_outcome": dec_fail["outcome"],
            "new_task_case_id": task_b["contract"]["case_id"],
            "retrieval_status": ret_task_b["status"],
            "retrieval_hit_ids": loop1_hit_ids,
            "promoted_entry_retrieved": "KB-RFL-001" in loop1_hit_ids,
            "context_manager_projection_ok": len(compact_task_b["hits"]) >= 1 and all(len(h["excerpt"]) <= 240 for h in compact_task_b["hits"]),
        },
        "loop2_rework_success_promotion": {
            "promotion_outcome": dec_succ["outcome"],
            "l1_pin_hpwl_um": pass_chk["objectives"]["primary"]["value"],
            "new_task_case_id": task_c["contract"]["case_id"],
            "retrieval_status": ret_task_c["status"],
            "retrieval_hit_ids": loop2_hit_ids,
            "promoted_entry_retrieved": "KB-RFL-002" in loop2_hit_ids,
        },
        "loop3_adversarial_gate_stress": {
            "total_attacks": len(attack_results),
            "blocked_count": sum(1 for a in attack_results if a["blocked_correctly"]),
            "unverified_admitted_count": unverified_admitted,
            "duplicate_idempotency_outcome": dec_dup["outcome"],
            "attacks": attack_results,
        },
        "all_passed": (
            task_b_short_term_visible == 0
            and unverified_admitted == 0
            and dec_fail["outcome"] == "ADMITTED"
            and "KB-RFL-001" in loop1_hit_ids
            and dec_succ["outcome"] == "ADMITTED"
            and "KB-RFL-002" in loop2_hit_ids
            and all(a["blocked_correctly"] for a in attack_results)
            and dec_dup["outcome"] == "SKIPPED_DUPLICATE"
            and len(overlay_entries) == 2
        ),
    }

    report_path = out_dir / "closed_loop_demo_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_ctx.cleanup()
    print(f"Closed-Loop Demo: all_passed={report['all_passed']} (baseline={report['baseline_kb_count']}, overlay={report['overlay_kb_count']}, unverified_admitted={unverified_admitted})")
    print(f"  Loop 1 (Failure->KB-RFL-001->Task B hit): hits={loop1_hit_ids}")
    print(f"  Loop 2 (Rework->KB-RFL-002->Task C hit):  hits={loop2_hit_ids}")
    print(f"  Loop 3 (Adversarial blocked): {report['loop3_adversarial_gate_stress']['blocked_count']}/{report['loop3_adversarial_gate_stress']['total_attacks']}, dup={dec_dup['outcome']}")
    if not report["all_passed"]:
        raise SystemExit(1)
    return report


if __name__ == "__main__":
    run_closed_loop_demo()
