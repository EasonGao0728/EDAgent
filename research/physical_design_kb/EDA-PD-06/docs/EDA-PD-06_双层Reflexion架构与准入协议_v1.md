# EDA-PD-06 双层 Reflexion 复盘与沉淀架构规范 v1

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 版本：`v1.0`（2026-12-13）
> 上游依赖：`EDAgent/dsh/decision-context.mjs`、`EDA-PD-02`、`EDA-PD-03`、`EDA-PD-04`

---

## 一、双层隔离架构（Short-Term vs Long-Term）

```mermaid
flowchart LR
    A["任务执行 / EDA-PD-04 独立检查器 / 宿主回执"] --> B["短期 Reflexion (short_term_memory.py)"]
    A --> C["失败归因与返工单 (rework_protocol.py)"]
    B -->|"仅当前 task scope 可见\nvalidation=unverified\n绝不跨任务泄漏"| D["任务内下一步修正"]
    C -->|"锁定 MS-* 违例/冲突\npreserve_hard_constraints=true"| D
    B -.->|"禁止直接入库"| E["宿主 8 重独立准入门禁 (promotion_gate.py)"]
    C --> E
    A -->|"真实证据文件 SHA-256 + 独立重算"| E
    E -->|"REJECTED (未复核入库 = 0)"| F["promotion_audit_log.jsonl 拦截审计"]
    E -->|"ADMITTED (host_verified=true)"| G["长期增量知识库 (long_term_store.py)"]
    G --> H["EDA-PD-03 PD03Retriever (48 基线 + 增量叠加)"]
    H -->|"reference_data_only"| I["新任务决策检索命中"]
```

---

## 二、核心协议约定

1. **短期层（1:1 对齐 `EDAgent/dsh/decision-context.mjs`）**：
   - `compute_task_scope(task)` 按 `{run, case, backend, goal}` 隔离作用域；
   - `reflect()` 强制校验 `state_id` 未陈旧、`evidence_ids`（1–5 条）真实存在且属于同一 `scope`（跨任务证据抛 `UNKNOWN_OR_CROSS_TASK_EVIDENCE`）；
   - 锁定 `authority = "model_hypothesis_not_instruction"`、`validation = "unverified"`、`promotion = "none; no cross-task generalization or tool generation"`。
2. **失败返工协议（[failure_rework_record.schema.json](../schemas/failure_rework_record.schema.json)）**：
   - 直接消费 `EDA-PD-04` `pd04-check-result-v1`，抽取出确切 `violated_rule_ids`（核验均在 `modelspec_rules_v1.json` 的 19 条 `MS-*` 中）与 `spec_conflicts`；
   - 强制锁定 `preserve_hard_constraints = true` 与 `conflict_policy = "report_and_abort_never_relax_hard_constraints"`；遇 `ABORT_SPEC_CONFLICT` 自动置 `requires_human_contract_revision = true`，禁止智能体静默放松硬约束。
3. **宿主 8 重独立准入门禁（[promotion_gate.py](../src/promotion_gate.py)）**：
   - **Gate 1**：拦截任何原始短期 `reflect()` 草稿直接入库（`unverified_hypothesis_blocked`）；
   - **Gate 2**：强制 `authority == "reference_data_only"`、`verification.status == "verified_from_run"`、`host_verified == true`、非空 `state_id`、run-derived 来源类型；
   - **Gate 3（留出集防泄漏，支撑 `EDA-PD-07`）**：拦截来源或适用范围命中 `holdout_case_ids` 的任何候选条目（`holdout_case_promotion_blocked`）；
   - **Gate 4**：实时校验本地证据文件存在性与 64 位 SHA-256（防伪造/篡改哈希）；
   - **Gate 5**：调用 `EDA-PD-04` `geometry_checker.check_model_spec()` 独立复算，核对 `success_case` 必须硬约束通过、`failure_postmortem` 必须存在合法 `FailureReworkRecord` 且违例规则匹配；
   - **Gate 6**：指标诚实性校验——非 `L3_full_backend` 禁止填报 `drc_violations / wns_ps / tns_ps / routed_wirelength_um / congestion_overflow`，且所有非 `null` 指标须与宿主实测一致；
   - **Gate 7**：同时通过 `EDA-PD-02` `validate_knowledge_entry(require_active_admission=True)` 与 `EDA-PD-03` `validate_entry(require_active_admission=True, enforce_wildcard_scope=True)`；
   - **Gate 8**：内容指纹幂等去重（`SKIPPED_DUPLICATE`），每次判定均落盘 `promotion_audit_log.jsonl`。
4. **只读基线保护与无缝检索**：
   - `LongTermReflexionStore` 永不修改只读基线 `EDA-PD-03/data/knowledge_base_v1.json`（48 条），通过增量 Overlay 与 `PD03Retriever` 合并索引，使新任务无需改代码即可立刻检索命中旧任务沉淀的经验。
