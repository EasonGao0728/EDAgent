# EDA-PD-05 真机开发集扫描与阶段早停再标定报告

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 实测时间：`2026-12-23 22:20–22:29 CST` ｜ 执行模式：`office` 服务器 `bwrap` 隔离真机执行（`~/pd01/sweep/`，已自动清理中间 `.def/.v`，仅占 `66 MB`）

## 一、真机 36 组扫描总览

数据来源：[sweep_results_live.json](./sweep_results_live.json)（`is_live_server_result=true`，`total_planned_runs=36`，`completed_runs=36`，总耗时 `352.68 s`；隔离全部 4+2 个 `EDA-PD-07` 留出集案例，零泄漏）：

| 开发集基准 | 工艺 | 计划组数 | `PASS` | `ABORT_SPEC_CONFLICT` | `FAIL` | `HPWL` 范围（`um`） | 累计墙钟（`s`） |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `tinyram` | `nangate45` | 16 | 16 | 0 | 0 | `26,328.41 – 29,274.01` | `115.12` |
| `sky130_sram_pair` | `sky130` | 10 | 9 | 1（`SWP-017`） | 0 | `2,362.33 – 3,171.93` | `84.57` |
| `swerv_nangate45` | `nangate45` | 10 | 8 | 1（`SWP-027`） | 1（`SWP-031`） | `113,992.64 – 126,960.94` | `143.38` |
| **合计** | — | **36** | **33** | **2** | **1** | — | **`352.68`** |

## 二、非通过样本根因核查（3 组）

1. **`SWP-017`（`sky130_sram_pair` 基线，`ABORT_SPEC_CONFLICT`）**：`macro_area_ratio=0.0965`（未超限），因原核 `1480 × 1480 um` 未对齐 `sky130` 站点网格（`0.46 × 2.72 um`），在 `PD-04` 预检被 `["MS-ASPECT_RATIO_TARGET", "MS-CORE_BOUNDARY"]` 精确拦截。
2. **`SWP-027`（`swerv_nangate45` 基线，`ABORT_SPEC_CONFLICT`）**：`macro_area_ratio=0.4742 > 0.45`，在 `PD-04` 预检被 `["MS-CORE_BOUNDARY", "MS-MACRO_AREA_RATIO_CAP"]` 精确拦截（与 `EDA-PD-01` 原核 `11,363.61 s` 详布 / `149,846 DRC` 灾变一致）。
3. **`SWP-031`（`swerv_nangate45`，`core_scale=1.30x, AR=0.80, halo=4.0um, target_density=0.50`，`FAIL @ placement`）**：
   - **通过预检与宏布局**：`pd04_precheck_status=PASS`（`macro_area_ratio=0.28102 <= 0.45`，`violated_rules=[]`），`floorplan` `2.899 s`，`macro_placement` `0.289 s`（`actual_min_channel_um=10.0225 um`）。
   - **真实失败日志**（`/home/lxq_intern/pd01/sweep/SWP-031/run.log`，`sha256=fa89ee14c356...`）：`iPL NesterovPlace` 在第 380 轮触发发散告警（`Detect divergence in the recent Nesterov metric window`），以 **`Overflow:0.12952 > 0.10`**、`HPWL: 226516323` 提前终止（`PLAPI.cc:677`，`rc=1`，耗时 `6.211 s`）。
   - **对比结论**：同 `core_scale=1.30x` 下，`AR=1.00`（`SWP-029`, `HPWL=126,960.94 um`）与 `AR=1.25`（`SWP-032`, `HPWL=113,992.64 um`）均顺利收敛，表明该失败归因于宽扁长宽比与密度配置下的 `iPL` 收敛风险，而非宏占比超限（已同步修正 `EDA-PD-06` `KB-SWP-031` 词条）。

## 三、关键物理发现：请求 `macro_halo_um` 未被当前 `iPL` 严格执行

在 33 组通过宏间合法性检查的扫描运行中，除 1 组 `macro_halo_um=0` 基线（`SWP-001`）与 1 组未发生侵入的 `sky130_sram_pair`（`SWP-021`, `halo=10.0um`, `actual_min_halo_um=21.152um`）外，**`31 / 32` 组 `macro_halo_um > 0` 运行均检出标准单元侵入保护环**（`halo_intrusion_count` 范围 `4 – 1,067`：`tinyram` `300–617`、`sky130_sram_pair` `4–16`、`swerv_nangate45` `393–1,067`，实测 `actual_min_halo_um` 最低为 `0.0 um`）。该实测限制已同步写入 `EDA-PD-06/reports/live_overlay_kb.json` 的对应 `limitations` 字段，防止智能体误认为设置 `halo` 即可自动消除布线拥塞。

## 四、阶段早停 `ES-01..ES-04` 真机再标定与改进建议

数据来源：[early_stop_calibration_live.json](./early_stop_calibration_live.json)（与历史冻结首版 [early_stop_calibration_v1.json](./early_stop_calibration_v1.json) 独立并存，不改动 `EDA-PD-07` 哈希锁）：

| 指标 | 首版历史标定（`PD-01`, `N=5`） | 真机扫描再标定（`PD-05`, `N=36`） | 说明 |
| :--- | :---: | :---: | :--- |
| 误停率（`false_stop_rate`） | `0.0000`（`0/3`） | **`0.0000`（`0/33`）** | 全部 33 组合格配置均未被误停 |
| 真停召回率（`true_stop_recall`） | `1.0000`（`2/2`） | **`0.6667`（`2/3`）** | 捕获 `SWP-017`、`SWP-027`；漏捕 `SWP-031`（`placement` iPL overflow 发散） |
| 漏检失败数（`missed_failures`） | `0` | `1`（`SWP-031`） | 现行 `ES-03` 仅检查 `ipl_legality_violations > 0` 与 `HPWL/baseline > 1.35`，未覆盖 `iPL` overflow 发散 |
| 节省时间比例（`saved_time_ratio`） | `95.61%`（`11,401.61 s`） | `0.00%`（L1/L2 仅 `352.68 s`） | 本次扫描不含长耗时 `iRT` 阶段，2 组 `ABORT` 已在 `0.1 s` 预检拦截 |

- **后续候选判据（`ES-03b`，供下阶段全流程接入评审）**：在 `ES-03` 中补充 `ipl_rc != 0 or final_overflow > 0.10 or nesterov_divergence_detected`，即可在进入 CTS/布线前 100% 捕获 `SWP-031` 一类全局布局发散。
- **下游交接**：36 组回执已全部通过 `EDA-PD-06` 8 重门禁沉淀入 `live_overlay_kb.json`（`KB-SWP-001` ~ `KB-SWP-036`），全库规模达 **`122 / 120`** 条。
