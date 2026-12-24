# EDA-PD-05 参数扫描方案与阶段早停判据规范 v1

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 版本：`v1.0`（2026-12-13）

## 一、开发集 / 留出集严格隔离
- **开发集（3 个含宏设计，36 组扫描 ≥ 30 次要求）**：`tinyram`（16 组）、`sky130_sram_pair`（10 组）、`swerv_nangate45`（10 组）。
- **冻结留出集（严禁进入扫描与早停拟合）**：`ariane133_holdout`、`ariane136_holdout`、`bp_quad_holdout`、`bp_be_holdout`。

## 二、扫描因子与 PD-04 ModelSpec 前置过滤
- 覆盖 6 类可控变量：`core_scale`（扩核/利用率）、`aspect_ratio`（`0.75`–`1.50`，自动对齐工艺 `core_site` 网格）、`macro_halo_um`、`min_channel_um`、`target_density` 与 `joint_recommended`。
- 每组配置先经 `EDA-PD-04` `geometry_checker.check_model_spec()` 静态预检（`MS-CORE_BOUNDARY`、`MS-MACRO_AREA_RATIO_CAP=0.45`、`MS-CORE_UTILIZATION_RANGE`、`MS-ASPECT_RATIO_TARGET`），直接识别如 `swerv_nangate45` 原核 `0.4742 > 0.45` 的冲突基线，避免无效消耗服务器算力。

## 三、服务器硬安全护栏（`sweep_runner.py`）
- 仅当实时探测同时满足 `/home >= 20 GB`、`lxq_intern` 活跃 iEDA 进程 `== 0`、`~/pd01 <= 450 MB` 时放行 `--execute`；
- 每次运行后即时提取指标与 SHA-256 并删除大 DEF/GDS 临时文件（`cleanup_large_artifacts = true`）；合格实测经验统一经 `EDA-PD-06` `LongTermReflexionStore.attempt_promotion()` 复核入库。

## 四、四条阶段早停判据（`ES-01` ~ `ES-04`）
1. `ES-01`（`floorplan`）：`macro_area_ratio > 0.45` 且未允许扩核；
2. `ES-02`（`macro_placement`）：MP 失败或 `EDA-PD-04` 硬约束违例 `> 0`；
3. `ES-03`（`placement`）：iPL 合法检查违例 `> 0` 或 `hpwl_um / baseline_hpwl_um > 1.35`；
4. `ES-04`（`legalization`）：合法化失败或窄通道超时风险。
