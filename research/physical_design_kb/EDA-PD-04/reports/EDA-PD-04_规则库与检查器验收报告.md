# EDA-PD-04 版图规划 ModelSpec 规则库 v1 与独立几何检查器验收报告

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 完成时间：2026-12-13 ｜ 执行模式：纯本地零服务器写入
> 一键复现：`cd D:\YT\SRTP-EDA\EDA-PD-04 && py -3 .\scripts\run_all.py`

---

## 一、交付物清单与架构摘要

1. **定义文档与机器规则目录（19 条规则 ≥ 12 条要求）**：
   - [EDA-PD-04_ModelSpec规则库_v1.md](../docs/EDA-PD-04_ModelSpec规则库_v1.md) 与 [modelspec_rules_v1.json](../data/modelspec_rules_v1.json)
   - 包含 **14 条硬约束**（7 项原 `algorithm_agent.py` 基线 + 7 项 `EDA-PD-02` 版图规划扩展）、**1 条高互联宏簇软约束**（`MS-HIGH_INTERCONNECT_MACRO_CLUSTER`）与 **4 条形式化目标**（`weighted_macro_center_hpwl`、`pin_based_hpwl_um`、`mean_boundary_distance_um`、`boundary_coverage_ratio`）。
   - 每条规则均绑定数学公式、物理单位、参数 JSON Schema、适用层级（`L0`–`L3`）、iEDA 等价映射及 `EDA-PD-03` 知识库条目编号（`KB-*`），经 `build_rules_v1.py` 校验 100% 在 `knowledge_base_v1.json`（48 条）中存在。
2. **四套 Draft 2020-12 JSON Schema**：
   - [modelspec_rules_catalog.schema.json](../schemas/modelspec_rules_catalog.schema.json)
   - [modelspec_instance_v1.schema.json](../schemas/modelspec_instance_v1.schema.json)（100% 向后兼容 `EDA-PD-02` `pd02-modelspec-v1`，并增加 14+1 条规则的逐项 `params` 约束）
   - [layout_state_v1.schema.json](../schemas/layout_state_v1.schema.json)
   - [modelspec_check_result.schema.json](../schemas/modelspec_check_result.schema.json)
3. **零第三方依赖独立几何检查器与适配器**：
   - [schema_validator.py](../src/schema_validator.py)、[rule_registry.py](../src/rule_registry.py)、[def_adapter.py](../src/def_adapter.py)、[geometry_checker.py](../src/geometry_checker.py)、[ieda_consistency.py](../src/ieda_consistency.py)。
   - 支持整数 DBU 精确几何运算（`L1`–`L3` 零容差）与 `L0` `grid_unit` 兼容（`1e-9` 容差），集成 $O(N \log N)$ 扫描线零重叠检查与 `pin_metrics.py` 8 朝向（`N/S/E/W/FN/FS/FE/FW`）引脚变换。

---

## 二、iEDA 原生检查一致性实测结果

详见机器生成报告 [ieda_consistency_report.json](./ieda_consistency_report.json)（4 条独立对账轨道全部 `passed = true`）：

| 验证轨道 | 验证对象与样本规模 | 关键实测结论 | 一致性 |
| :--- | :--- | :--- | :---: |
| **Track A：真实 iEDA 全流程 `tinyram` DEF** | `final.def`（6,004 实例、68 行 `ROW`、2 固定宏、2000 DBU/um） | 原生等效检查 `core_range_ok / overlap_ok / row_site_alignment_ok / power_alignment_ok` 全部 `true`（与 `acceptance.json` 一致 `PASS`）；开启扩展物理规则后精准检出 **`MS-CHANNEL_WIDTH`（实际窄缝 `3.9425 um < 8.0 um`）** 与 **`MS-MACRO_HALO`（`552` 次标准单元侵入 `4.0 um` 保护环）**，与基线 `1,041` 项 DRC 根因一致 | **100% PASS** |
| **Track B：`tinyram` 受控故障注入（6 类）** | `out_of_core`、`macro_overlap`、`stdcell_off_site`、`stdcell_power_orient_mismatch`、`fixed_macro_moved`、`def_blockage_intrusion` | 6/6 故障均精确触发对应唯一规则（`[MS-CORE_BOUNDARY]`、`[MS-NON_OVERLAP]`、`[MS-GRID]`、`[MS-GRID]`、`[MS-FIXED_MACROS]`、`[MS-BLOCKAGES]`），等效标志与 `iPL` / `def_validation.py` 100% 同步置 `false` | **100% PASS** |
| **Track C：`EDA-PD-01` 四大真实基准预检查** | `sky130_sram_pair`、`tinyram`、`swerv_nangate45`、`bp_fe` 原核、`bp_fe` `1.6x` 扩核 | `sky130_sram_pair`（0.0965）、`tinyram`（0.1775）、`bp_fe_1p6x`（0.1843）返回 `PASS`；`swerv_nangate45`（0.4742）与 `bp_fe` 原核（0.4724）返回 `ABORT_SPEC_CONFLICT` 并定位至 `["MS-CORE_BOUNDARY", "MS-MACRO_AREA_RATIO_CAP"]`，精确复现服务器实测边界 | **100% PASS** |
| **Track D：`L0` 玩具几何 + 8 朝向引脚 HPWL** | `connected_groups`、`blocked_channel`（8 组变体）及 8 朝向 DEF/LEF 夹具 | 8/8 `legality` 结论与 `geometry.py` 1:1 一致，`weighted_macro_center_hpwl = 2145.0` 零误差；`pin_based_hpwl_um` 覆盖 `N/S/E/W/FN/FS/FE/FW` 与 `pin_metrics.measure()` 差值 `0` | **100% PASS** |

---

## 三、全规则正反例、拒答边界与冲突定位单测

单元测试 [test_pd04_modelspec_and_checker.py](../tests/test_pd04_modelspec_and_checker.py)（`6/6` 测试组 `OK`，实测耗时 `< 1.0 s`）覆盖：
1. **19/19 规则全覆盖正反例**：14 条硬约束 + 1 条高互联宏簇软约束 + 4 条目标规则均独立验证正例通过与反例精确定位；`MS-HIGH_INTERCONNECT_MACRO_CLUSTER` 违例返回 `PASS_WITH_SOFT_WARNINGS` 且绝不篡改硬约束状态。
2. **可拒答边界（Fail-Closed）**：`L0` 请求 `pin_based_hpwl_um`、`L2` 请求 `weighted_macro_center_hpwl` 或未知指标 `routed_tns_ps` 均返回 `REJECTED_UNSUPPORTED_METRIC`（`unsupported_metric`）；未声明 `normalization_ref` 的 `weighted_normalized` 目标与混用 `grid_unit`/`um` 均返回 `REJECTED_INVALID_SPEC`。
3. **11 组静态冲突与禁放松防线**：[conflict_cases.json](../examples/conflict_cases.json) 中 11/11 冲突均返回 `ABORT_SPEC_CONFLICT`，`conflict_policy_enforced = true`，所有 `spec_conflicts[*].relaxed = false`，精准定位到冲突 `MS-*` 规则对；篡改 `conflict_policy` 直接报错拒绝。
4. **向上兼容性**：`EDA-PD-02` `validate_model_spec()` 与 `to_legacy_algorithm_agent_spec()` 对本库正例全部校验通过。
