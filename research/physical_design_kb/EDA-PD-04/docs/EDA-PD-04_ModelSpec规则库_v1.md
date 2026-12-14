# EDA-PD-04 版图规划 ModelSpec 规则库 v1 规范文档

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 版本：`v1.0`（2026-12-13）
> 上游契约：`EDA-PD-02`（`pd02-modelspec-v1`）＆ `EDA-PD-03`（`knowledge_base_v1.json`，48 条已复核知识）
> 机器定义：[modelspec_rules_v1.json](../data/modelspec_rules_v1.json) ｜ Schema：[schemas/](../schemas/) ｜ 独立检查器：[geometry_checker.py](../src/geometry_checker.py)

---

## 一、设计目标与四项铁律落实

本规则库将芯片版图规划（Floorplan / Macro Placement）专家经验与物理约束转化为**带量纲、带数学定义、可独立重算校验、支持 Fail-Closed 冲突归因**的 ModelSpec 形式化规则集（共 **19 条**：14 条硬约束 + 1 条高互联宏簇软约束 + 4 条形式化目标函数，全面覆盖并超出计划书 `≥12 条` 要求）。

1. **向后兼容 `EDA-PD-02` & `EDAgent`**：完全沿用 `pd02-modelspec-v1` 顶层字段、`SUPPORTED_METRICS_BY_STAGE`、`CONSTRAINTS` 7 项基线及 7 项版图规划扩展，并通过 `to_legacy_algorithm_agent_spec()` 无损降级对接 `algorithm_agent.py`。
2. **统一整数 DBU / 有限浮点口径**：
   - `L1_real_macro_legal` ~ `L3_full_backend`：强制要求正整数 `units.dbu_per_micron`（如 Nangate45 = `2000`、Sky130 = `1000`），所有几何边界、间距、halo、通道与引脚坐标均转换为**精确整数 DBU** 进行 `0` 容差判定（与 `iEDA iDB/iPL`、`def_validation.py`、`pin_metrics.py` 完全一致）；禁止传入 `grid_unit`。
   - `L0_toy_geometry`：强制使用 `grid_unit` 与 `1e-9` 有限浮点容差（与 `geometry.py` 完全一致）；禁止混入 `um` / `dbu`。
3. **可拒答（`unsupported_metric` & 量纲隔离）**：
   - 任何超出 `SUPPORTED_METRICS_BY_STAGE[evaluation_stage]` 的指标（例如在 `L0` 请求 `pin_based_hpwl_um`，在 `L2/L3` 请求 `weighted_macro_center_hpwl`，或请求尚未接入的 `routed_tns_ps` / `congestion_overflow`），一律返回 `status = "REJECTED_UNSUPPORTED_METRIC"` 并报错 `unsupported_metric`。
   - `combination_mode = "weighted_normalized"` 强制要求每项次级目标同时声明 `weight` 与 `normalization_ref`，杜绝不同量纲指标直接相加。
4. **冲突精准定位且永不静默放松（`report_and_abort_never_relax_hard_constraints`）**：
   - 任何 `conflict_policy != "report_and_abort_never_relax_hard_constraints"` 直接拒绝。
   - 静态冲突分析器 `detect_spec_conflicts()` 与规则评估器精确定位到具体冲突/违例的 `MS-*` 规则编号，记录 `relaxed = false` 并返回 `status = "ABORT_SPEC_CONFLICT"` 或 `"FAIL_HARD_CONSTRAINT"`，绝不私自放宽间距、缩小 halo 或忽略阻塞。

---

## 二、19 条规则总览（14 硬约束 + 1 软约束 + 4 目标）

### 2.1 硬约束规则（14 条，100% 对齐 `pd02-modelspec-v1`）

| 规则编号 (`rule_id`) | `kind` | 来源分组 | 单位 | 数学定义摘要 | iEDA / 宿主等效检查 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `MS-CORE_BOUNDARY` | `core_boundary` | 原 7 项 | `um`/`dbu`/`grid_unit` | $\forall i: x_0 \le x_i,\; y_0 \le y_i,\; x_i+w'_i \le x_1,\; y_i+h'_i \le y_1$（含 8 朝向尺寸交换） | `iPL Core Range Violated Count == 0`、`def_validation outside_die` |
| `MS-GRID` | `grid` | 原 7 项 | `um`/`dbu`/`grid_unit` | 宏 $(x_i-x_{\text{org}}) \equiv 0 \pmod{\Delta x},\; o_i \in \mathcal{O}$；L2/L3 标准单元对齐 `DEF ROW` 站点与 `N/FS` 电源轨奇偶朝向 | `iPL Row/Site Alignment` & `Power Alignment Violated Count == 0`、`def_validation` |
| `MS-FIXED_MACROS` | `fixed_macros` | 原 7 项 | `null` | $\mathcal{F} \cap \mathcal{V}_{\text{mov}} = \emptyset$，状态为 `FIXED` 且坐标/朝向与基准零漂移 | `def_validation fixed_instance_changed`、`macro_stages FIXED` |
| `MS-NON_OVERLAP` | `non_overlap` | 原 7 项 | `um`/`dbu`/`grid_unit` | 作用域内任意两矩形开集交为空（$O(N\log N)$ 扫描线整数区间校验） | `iPL Overlap Violated Count == 0`、`def_validation overlap` |
| `MS-MIN_SPACING` | `min_spacing` | 原 7 项 | `um`/`dbu`/`grid_unit` | $\forall i \neq j \in \mathcal{M}: \max(dx(i,j), dy(i,j)) \ge s_{\min}$（可选含阻塞） | `geometry.py rect_overlap(gap=min_spacing)` |
| `MS-BLOCKAGES` | `blockages` | 原 7 项 | `um`/`dbu`/`grid_unit` | 宏/单元不得侵入阻塞区外扩 $\text{margin}$；严格 DEF 子集模式对未建模 `BLOCKAGES/REGIONS/GROUPS` 直接报错 | `geometry.py blocked area`、`def_validation BLOCKAGES` |
| `MS-TARGET_SCOPE` | `target_scope` | 原 7 项 | `null` | $\mathcal{T} \subseteq \mathcal{V}_{\text{mov}}$ 且与固定宏互斥；域外宏坐标与网表实例/Master 守恒不变 | `evaluator.py target_ids`、`def_validation` 实例/网表守恒 |
| `MS-MACRO_HALO` | `macro_halo` | PD02 扩展 | `um`/`dbu`/`grid_unit` | 保护环 $H_i=[x_i-h_x, y_i-h_y, x_i+w'_i+h_x, y_i+h'_i+h_y]$ 禁止标准单元/阻塞侵入，支持 `expanded_non_overlap` / `body_outside_halo` | `iFP/iPL halo`、`KB-HEU-001`（Nangate45 起步 `4.0 um`） |
| `MS-CHANNEL_WIDTH` | `channel_width` | PD02 扩展 | `um`/`dbu`/`grid_unit` | 正交投影重叠的面对面宏间距 $g \ge W_{\text{chan}}$（仅当 `allow_abutment=true` 且面对边无引脚时允许 $g=0$） | `KB-HEU-002`（tinyram 起步 `8.0 um`；捕获基线 `3.9425 um` 窄缝） |
| `MS-BOUNDARY_AFFINITY_RATIO` | `boundary_affinity_ratio` | PD02 扩展 | `um` (`ratio`) | $d_i=\min(x_i-x_0, y_i-y_0, x_1-x_i-w'_i, y_1-y_i-h'_i)$，满足 $d_i \le \delta$ 的宏占比 $\ge p_{\min}$ | `KB-LIT-001`、`KB-HEU-003`（`target_macro_ids` 作用域） |
| `MS-MACRO_AREA_RATIO_CAP` | `macro_area_ratio_cap` | PD02 扩展 | `ratio` | $R_{\text{macro}} = \sum w'_i h'_i / (W_{\text{core}} H_{\text{core}}) \le R_{\max}$ | `KB-HEU-004`（`0.40–0.45` 警戒线；复现 `bp_fe 0.4724` 失败与 `1.6x 0.1843` 通过） |
| `MS-CORE_UTILIZATION_RANGE` | `core_utilization_range` | PD02 扩展 | `ratio` | $U_{\min} \le (A_{\text{std}}+A_{\text{macro}})/A_{\text{core}} \le U_{\max}$ 且 $A_{\text{std}}/(A_{\text{core}}-A_{\text{macro}}) \le U_{\text{std,max}}$ | `KB-HEU-004`（防高宏占比掩盖标准单元真实拥塞） |
| `MS-ASPECT_RATIO_TARGET` | `aspect_ratio_target` | PD02 扩展 | `ratio` | $AR_{\min} \le H_{\text{core}}/W_{\text{core}} \le AR_{\max}$，可选 `target_ratio ± tolerance` 及 `core_site` 整除对齐 | `KB-HEU-005`（受控扩核站点取整） |
| `MS-PIN_ACCESS_KEEPOUT` | `pin_access_keepout` | PD02 扩展 | `um`/`dbu`/`grid_unit` | 按 `pin_metrics.py` 8 朝向矩阵映射宏引脚出线侧，校验深度 $\delta_{\text{pin}}$ 出线走廊在核内且无宏/单元/阻塞遮挡 | `pin_metrics.py` 8 朝向变换、`KB-HEU-001` |

### 2.2 高互联宏邻近软约束（1 条）

| 规则编号 (`rule_id`) | `kind` | 单位 | 数学定义摘要 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `MS-HIGH_INTERCONNECT_MACRO_CLUSTER` | `high_interconnect_macro_cluster` | `um`/`dbu`/`grid_unit` | 共享线网数 $c_{ij} \ge c_{\min}$ 或显式同簇宏对，曼哈顿距离 $D(i,j) \le D_{\max}$ | 置于 `soft_preferences`，违例记为 `PASS_WITH_SOFT_WARNINGS`，**绝不覆盖或放松任何硬约束**（`KB-LIT-006`） |

### 2.3 形式化目标与评价层级矩阵（4 条）

| 规则编号 (`rule_id`) | `kind` | 单位 | `L0_toy_geometry` | `L1_real_macro_legal` | `L2_std_placement_proxy` | `L3_full_backend` |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `MS-OBJ_WEIGHTED_MACRO_CENTER_HPWL` | `weighted_macro_center_hpwl` | `grid_unit`/`um` | ✅ | ✅ | ❌ (`unsupported_metric`) | ❌ (`unsupported_metric`) |
| `MS-OBJ_PIN_BASED_HPWL` | `pin_based_hpwl_um` | `um` | ❌ (`unsupported_metric`) | ✅ | ✅ | ✅ |
| `MS-OBJ_MEAN_BOUNDARY_DISTANCE` | `mean_boundary_distance_um` | `um`/`grid_unit` | ✅ | ✅ | ✅ | ✅ |
| `MS-OBJ_BOUNDARY_COVERAGE_RATIO` | `boundary_coverage_ratio` | `ratio` | ✅ | ✅ | ✅ | ✅ |

---

## 三、静态冲突检测矩阵（精确定位 `MS-*`）

| 冲突场景编号 | 冲突判定逻辑 | 精确定位冲突规则 (`conflicting_rule_ids`) |
| :--- | :--- | :--- |
| `CONF-MOVABLE-FIXED-OVERLAP` | `movable_macro_ids` 与 `fixed_macro_ids` / `MS-FIXED_MACROS` 交集非空 | `["MS-FIXED_MACROS", "MS-TARGET_SCOPE"]` |
| `CONF-CORE-ASPECT-RATIO` | `allow_core_resize=false` 下固定核长宽比超出 `[min, max]` 或 `target ± tol` | `["MS-CORE_BOUNDARY", "MS-ASPECT_RATIO_TARGET"]` |
| `CONF-CORE-GRID-ALIGN` | `allow_core_resize=false` 且要求站点对齐时固定核宽高非 `site` 整数倍 | `["MS-CORE_BOUNDARY", "MS-GRID"]` |
| `CONF-CORE-MACRO-AREA-CAP` | `allow_core_resize=false` 下宏面积占比已超出 `max_ratio` | `["MS-CORE_BOUNDARY", "MS-MACRO_AREA_RATIO_CAP"]` |
| `CONF-CORE-UTIL-RANGE` | `allow_core_resize=false` 下名义或扣宏利用率越界 | `["MS-CORE_BOUNDARY", "MS-CORE_UTILIZATION_RANGE"]` |
| `CONF-FIXED-OUT-OF-CORE` | 固定宏坐标超出 `core_rect` | `["MS-CORE_BOUNDARY", "MS-FIXED_MACROS"]` |
| `CONF-FIXED-BLOCKAGE` | 固定宏与阻塞区重叠 | `["MS-BLOCKAGES", "MS-FIXED_MACROS"]` |
| `CONF-HALO-EDGE-VS-BOUNDARY` | `MS-MACRO_HALO` 开启 `enforce_core_edge` 且 $\min(h_x,h_y) > \delta$ | `["MS-BOUNDARY_AFFINITY_RATIO", "MS-MACRO_HALO"]` |
| `CONF-CORE-CHANNEL-FIT` | 固定核下两最小宏之和加 `min_channel` 在 X、Y 两向均超出核宽高 | `["MS-CHANNEL_WIDTH", "MS-CORE_BOUNDARY"]` |
| `CONF-FIXED-BOUNDARY-AFFINITY` | 固定宏中位于 $d_i > \delta$ 的数量导致剩余宏即使全部贴边仍 `< min_ratio_p` | `["MS-BOUNDARY_AFFINITY_RATIO", "MS-FIXED_MACROS"]` |
| `CONF-BLOCKAGE-PERIMETER-VS-BOUNDARY` | 阻塞区完全封死核四周边带 $[0..\delta]$ 使靠边不可达 | `["MS-BLOCKAGES", "MS-BOUNDARY_AFFINITY_RATIO"]` |
