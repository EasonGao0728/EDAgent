# EDA-PD-05 离线扫描矩阵与阶段早停标定脚手架报告

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 完成时间：2026-12-13 ｜ 模式：纯本地预建脚手架（服务器 `/home` 实测仅余 12 GB，待 ≥20 GB 后一键 `--execute`）

## 一、离线扫描矩阵与 PD-04 预检汇总
- 矩阵文件：[sweep_matrix_v1.json](../data/sweep_matrix_v1.json)（共 **36 组** ≥ 30 组要求；严格限定 3 个开发集设计 `tinyram` 16 组、`sky130_sram_pair` 10 组、`swerv_nangate45` 10 组，显式排除 4 个留出集设计）。
- **PD-04 预检结果**：`PASS = 34`、`ABORT_SPEC_CONFLICT = 2`：
  - `SWP-027`（`swerv_nangate45` 原核基线）：`macro_area_ratio = 0.474169 > 0.45`，精准定位 `["MS-CORE_BOUNDARY", "MS-MACRO_AREA_RATIO_CAP"]`；扩核至 `1.15x`–`1.45x` 后全部通过预检。
  - `SWP-017`（`sky130_sram_pair` 原核基线 `1480 x 1480 um`）：原核未按 `0.46 x 2.72 um` 站点整除，精准定位 `["MS-ASPECT_RATIO_TARGET", "MS-CORE_BOUNDARY"]`；派生的站点对齐扫描分支全部通过预检。

## 二、首版阶段早停判据实证标定（基于 `EDA-PD-01` 5 组历史服务器实测）
详见 [early_stop_calibration_v1.json](./early_stop_calibration_v1.json)：
- **误停率（False-Stop Rate）**：`0.0000`（`0 / 3` 合格基线被误停：`sky130_sram_pair`、`tinyram`、`bp_fe_1p6x` 全部放行）
- **真停召回率（True-Stop Recall）**：`1.0000`（`2 / 2` 高危/失败配置在 `floorplan` 阶段即被 `ES-01` 拦截：`swerv_nangate45_orig` 与 `bp_fe_orig`）
- **节省后端运行时间**：**`11,401.61 s` / `11,924.13 s`（`95.62%`）**（主要规避 `swerv_nangate45` 原核 `11,363.61 s` 详布与 149,846 DRC 灾变）
- **后续刷新**：磁盘恢复 ≥20 GB 且 `lxq_intern` 空闲后，执行 `py -3 .\src\sweep_runner.py --execute` 完成 36 组真实后端运行，并调用 `early_stop_calibrator.calibrate_on_observations()` 刷新完整开发集误停率与节时指标，再经 `EDA-PD-06` 门禁批量沉淀 ≥30 条实测知识条目。
