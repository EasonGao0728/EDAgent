# EDA-PD-06 双层 Reflexion 实现与闭环验收报告

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 更新时间：2026-12-23 ｜ 执行模式：本地引擎闭环 + 真机 36/36 批量入库收官
> 一键复现：`cd D:\YT\SRTP-EDA\EDA-PD-06 && py -3 -B .\scripts\run_all.py`（真机入库：`py -3 -B .\src\batch_ingest.py --input ..\EDA-PD-05\reports\sweep_results_live.json`）

---

## 一、交付物与跨模块集成关系

1. **架构与协议文档**：[EDA-PD-06_双层Reflexion架构与准入协议_v1.md](../docs/EDA-PD-06_%E5%8F%8C%E5%B1%82Reflexion%E6%9E%B6%E6%9E%84%E4%B8%8E%E5%87%86%E5%85%A5%E5%8D%8F%E8%AE%AE_v1.md)
2. **三套 Draft 2020-12 Schema**：
   - [short_term_reflection.schema.json](../schemas/short_term_reflection.schema.json)（1:1 对齐 `EDAgent/dsh/decision-context.mjs` `reflect()`）
   - [failure_rework_record.schema.json](../schemas/failure_rework_record.schema.json)（联动 `EDA-PD-04` `MS-*` 违例与冲突）
   - [promotion_decision.schema.json](../schemas/promotion_decision.schema.json)（8 重门禁审计回执）
3. **核心模块（零第三方依赖）**：
   - [short_term_memory.py](../src/short_term_memory.py)：`compute_task_scope` 严格隔离单任务上下文、`record_receipt` 落盘归档、`reflect()` 强制 `validation="unverified"` / `authority="model_hypothesis_not_instruction"` / `promotion="none"`，并提供 `to_decision_context_attempts_feedback()` 桥接。
   - [rework_protocol.py](../src/rework_protocol.py)：消费 `EDA-PD-04` `pd04-check-result-v1` 抽取出精确 `MS-*` 规则与冲突，锁定 `preserve_hard_constraints=true`，遇 `ABORT_SPEC_CONFLICT` 自动置 `requires_human_contract_revision=true`。
   - [promotion_gate.py](../src/promotion_gate.py)：8 重宿主独立评价准入门禁（阻断短期草稿直通、核验 `host_verified` 与 `state_id`、留出集防泄漏、实时核验本地文件 64 位 SHA-256、独立调用 `EDA-PD-04` `check_model_spec()` 重算、防虚构 L3 指标、双重通过 `EDA-PD-02` + `EDA-PD-03` 校验器、指纹幂等去重）。
   - [long_term_store.py](../src/long_term_store.py)：保持只读基线 `EDA-PD-03/data/knowledge_base_v1.json`（48 条）零篡改，通过增量 Overlay 与 `PD03Retriever` 无缝合并索引。

---

## 二、全链路闭环实测结果

详见机器回执 [closed_loop_demo_report.json](./closed_loop_demo_report.json) 与增量沉淀样本 [demo_overlay_kb.json](./demo_overlay_kb.json)：

| 验证链路 | 执行过程与宿主核验 | 实测结果 | 结论 |
| :--- | :--- | :--- | :---: |
| **闭环 1：失败诊断 → 非放松返工 → 负样本沉淀 → 新任务命中** | Task A 对真实 `tinyram/final.def` 跑 `EDA-PD-04` 检查器检出 `MS-CHANNEL_WIDTH`（`3.9425 um < 8.0 um`）与 `MS-MACRO_HALO`（`552` 次侵入）→ 生成返工单 `RWK-C58AD0918FBC` 与短期反思（Task B 短期可见数 `0`）→ 8 重门禁实核 `final.def` / `acceptance.json` SHA-256 与检查器一致 → 晋升 `KB-RFL-001` | 新任务 `sram_ctrl_n45` 检索 Top-3 = `['KB-RFL-001', 'KB-HEU-002', 'KB-LIT-006']`（**排名第 1**），`context-manager` 截断投影 ≤240 字符通过 | **PASS** |
| **闭环 2：返工修复 → 独立检查通过 → 正样本沉淀 → 新任务命中** | 按返工单执行 L1 对侧贴边 + `N/FN` 镜像布局 → `EDA-PD-04` 重算 `PASS`（`pin_based_hpwl_um = 277.69 um`，`drc_violations = null` 诚实标定 L1 层级）→ 实核 [rework_l1_pass_receipt.json](./rework_l1_pass_receipt.json) SHA-256 → 晋升 `KB-RFL-002` | 新任务 `dual_sram_n45_new` 检索 Top-3 = `['KB-RFL-002', 'KB-HEU-001']`（**排名第 1**） | **PASS** |
| **闭环 3：10 类对抗攻击 + 幂等重复** | 覆盖短期草稿直通、`host_verified=false`、`status=unverified`、缺 `state_id`、篡改 SHA-256、越权 `authority`、L1 虚报 `drc_violations=0`、检查器证伪 `success_case`、失败条目缺返工单、留出集 `ariane133_holdout` 防回流 | **10/10 REJECTED**，**未复核入库数 = 0**；重复提交返回 `SKIPPED_DUPLICATE`；基线 48 条 SHA-256 零变动 | **PASS** |

---

## 三、真机 36/36 批量入库与根因归因修正（`2026-12-23` 收官）

详见 [live_batch_ingest_report.json](./live_batch_ingest_report.json)、[live_overlay_kb.json](./live_overlay_kb.json) 与 [live_promotion_audit_log.jsonl](./live_promotion_audit_log.jsonl)：

- **8 重门禁实测结果**：输入 `EDA-PD-05/reports/sweep_results_live.json`（36 组真机开发集扫描，武装全部 36 个 `EDA-PD-07` 留出集别名），**`admitted=36, rejected=0, duplicates=0`**（33 正样本 + 3 负样本：`KB-SWP-017` / `KB-SWP-027` / `KB-SWP-031`）。
- **现役知识库规模与回归**：`48`（`PD-03` 冻结基线）+ `36`（`PD-08` M4 静态扩展）+ `2`（`PD-06` Demo）+ `36`（`PD-06` 真机扫描）= **`122 / 120` 条**（M4 数量目标已达成）；76 题回归评测 **`Recall@3=1.0, Hit@1=1.0, no_match=1.0, version_interception=1.0`**，留出集泄漏 **`0`**。
- **质量审计修复（`batch_ingest.py`）**：
  1. 修复负样本无预检违例时的兜底归因缺陷：`KB-SWP-031`（`swerv_nangate45`, `core_scale=1.30x, AR=0.80`, 宏占比 `0.2810`）通过了 `PD-04` 预检与宏布局，是在原生 `placement (iPL NesterovPlace)` 阶段因 overflow 未收敛失败（`rc=1`），已修正为 `MS-ASPECT_RATIO_TARGET, MS-CORE_UTILIZATION_RANGE` 并显式注明未触发 `MS-MACRO_AREA_RATIO_CAP` 违例；
  2. 为 `KB-SWP-017`（`macro_area_ratio=0.0965`）等站点未对齐冲突去掉泛化的“宏占比 > 0.45”提示，按实际违例规则生成精准返工建议；
  3. 为 31 条（`31/32` 组 `halo > 0` 通过样本，仅 `SWP-021` 零侵入）实测发生标准单元侵入的正样本（`halo_intrusion_count > 0`）在 `limitations` 中追加真实侵入数量与 `actual_min_halo_um` 提示。

## 四、范围边界与诚实说明

- **已完成（100%）**：短期隔离记忆、失败返工协议、宿主 8 重独立准入门禁、留出集防回流防线（36 别名）、双轮演示闭环以及 `36/36` 真机扫描批量沉淀（现役 `122/120` 条）。
- **下游依赖**：`EDA-PD-07` 留出集三组消融期间严格开启 `holdout_promotion_blocked=true`，禁止任何留出集运行反向写入长期知识库。
