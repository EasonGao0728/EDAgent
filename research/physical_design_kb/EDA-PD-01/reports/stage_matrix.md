# EDA-PD-01 可运行阶段矩阵（4 含宏案例 × 10 阶段）

> 采集时间：2026-12-12T23:48:38+08:00 ｜ 全部结论均源自办公室服务器（`office`）实际回执或日志（服务器零写入只读核验）

## 一、40 格总览表（可直接粘贴至飞书）

| 案例 | inputs_located | native_import | floorplan | macro_placement | std_placement | cts | routing | drc | gds_export | def_readback |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **sky130_sram_pair** | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` | `NOT_SUPPORTED` | `NOT_SUPPORTED` | `NOT_SUPPORTED` | `NOT_SUPPORTED` | `PASS` |
| **tinyram** | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` |
| **swerv_nangate45** | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` | `PASS` |
| **bp_fe** | `FAIL` | `PASS` | `PASS` | `FAIL` | `PASS` | `PASS` | `TIMEOUT` | `NOT_RUN` | `NOT_RUN` | `NOT_RUN` |

## 二、关键口径说明
- **`tinyram`**：当前部署唯一在线可提交的含宏完整后端案例（`runnable_cases` 包含 `tinyram` 与 `s35932_nangate45_t`），17/17 阶段工作流通过，但 `route_complete=false`、原生 DRC 残留 **1,041 项**（`physical_quality_passed=false`）。
- **`swerv_nangate45` 专项核查**：历史上 `runs/remote-ba81f7bdbfebcf944da30462` 曾跑通 17/17 阶段（原生 DRC **149,846 项**），但目前不在 `runnable_cases` 中。经只读核查 `macro_agent/case_readiness.py` 证实由两项客观原因共同导致：① 历史运行在 6 小时例外预算下布线耗时 **11,363.61 s（≈3.16 h）**，超出当前默认 `routing_seconds=5,400 s` / `wall_seconds=7,200 s`；② 当前部署的 `swerv_backend.py` 与 `aes_transforms.py` 源码哈希已相对历史任务更新。
- **`bp_fe`**：未在 `cases/` 下注册；原始核心尺寸在 `macro_placement` 失败（`rc=1`），`std_placement` 与 `cts` 的 `PASS` 仅来自实验性 1.6× 扩核变体（`bringup-bp_fe-area160`），且该变体在 `routing` 阶段于 `5,400.676 s` 超时。
- **`sky130_sram_pair`**：6 阶段 `placement_def` 集成测试用例，不含 CTS/布线/DRC/GDS；其 `def_readback` 为布局后 `export_def` 回读一致。

## 三、逐格证据索引（服务器绝对路径 + SHA-256 + 日期）

| 案例 | 阶段 | 状态 | 证据日期 | 证据路径与 SHA-256（前 12 位） | 说明 |
| :--- | :--- | :---: | :---: | :--- | :--- |
| sky130_sram_pair | `inputs_located` | `PASS` | 2026-11-11 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/cases/sky130_sram_pair/manifest.json` (`6997b5045e7d`) | 7/7 核心输入文件在服务器就位（E1 已核验哈希） |
| sky130_sram_pair | `native_import` | `PASS` | 2026-11-11 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/qualification-evidence/tool-ieda_imp_sram_pair.json` (`6b1642c754b8`) | 66 instances / 299 nets，独立网表校验通过 |
| sky130_sram_pair | `floorplan` | `PASS` | 2026-11-11 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/qualification-evidence/tool-ieda_imp_sram_pair.json` (`6b1642c754b8`) | 1.313 s，core 1480×1480 um |
| sky130_sram_pair | `macro_placement` | `PASS` | 2026-11-11 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/qualification-evidence/tool-ieda_imp_sram_pair.json` (`6b1642c754b8`) | 2.265 s，2 宏 mem0/mem1 通过边界与无重叠检查 |
| sky130_sram_pair | `std_placement` | `PASS` | 2026-11-11 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/qualification-evidence/tool-ieda_ipl_sram_pair.json` (`6b1642c754b8`) | 13.875 s，validate 4 项布局检查 0 违规 |
| sky130_sram_pair | `cts` | `NOT_SUPPORTED` | 2026-11-11 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/macro_agent/macro_stages.py` (`f3a7b19c28c1`) | 已登记为 placement_def 6 阶段集成样例，不含 CTS |
| sky130_sram_pair | `routing` | `NOT_SUPPORTED` | 2026-11-11 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/macro_agent/macro_stages.py` (`f3a7b19c28c1`) | placement_def 流程不含布线 |
| sky130_sram_pair | `drc` | `NOT_SUPPORTED` | 2026-11-11 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/macro_agent/macro_stages.py` (`f3a7b19c28c1`) | placement_def 流程不含 DRC |
| sky130_sram_pair | `gds_export` | `NOT_SUPPORTED` | 2026-11-11 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/macro_agent/macro_stages.py` (`f3a7b19c28c1`) | placement_def 流程不含 GDS 导出 |
| sky130_sram_pair | `def_readback` | `PASS` | 2026-11-11 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/qualification-evidence/tool-ieda_imp_sram_pair.json` (`6b1642c754b8`) | 布局导出 export_def readback_equal=true（非布线后回读） |
| tinyram | `inputs_located` | `PASS` | 2026-11-21 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/cases/ibench/tinyram/manifest.json` (`5c31e39d3ac7`) | 7/7 核心输入文件就位（归一化网表，溯源链完整） |
| tinyram | `native_import` | `PASS` | 2026-11-27 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/task.json` (`2f16122d5658`) | 3053 instances / 3207 nets，rc=0 |
| tinyram | `floorplan` | `PASS` | 2026-11-27 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/task.json` (`2f16122d5658`) | 1.003 s，core 94.05×95.2 um |
| tinyram | `macro_placement` | `PASS` | 2026-11-27 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/task.json` (`2f16122d5658`) | 1.003 s，2 个 fakeram45_32x32 宏验证通过 |
| tinyram | `std_placement` | `PASS` | 2026-11-27 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/task.json` (`2f16122d5658`) | 6.016 s，validate 4 项布局检查 0 违规 |
| tinyram | `cts` | `PASS` | 2026-11-27 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/task.json` (`2f16122d5658`) | 2.006 s，rc=0 |
| tinyram | `routing` | `PASS` | 2026-11-27 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/acceptance.json` (`349eb18fb9ae`) | 402.46 s 全网覆盖（流程门通过，但 route_complete=false，残留 DRC 1033） |
| tinyram | `drc` | `PASS` | 2026-11-21 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/cases/ibench/tinyram/qualification.json` (`b88510ff406a`) | 流程执行与统计门通过，但残留原生 DRC 1,041 项（physical_quality_passed=false） |
| tinyram | `gds_export` | `PASS` | 2026-11-27 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/acceptance.json` (`349eb18fb9ae`) | 抽象 GDS 10.9 MB 通过 KLayout 校验 |
| tinyram | `def_readback` | `PASS` | 2026-11-27 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/acceptance.json` (`349eb18fb9ae`) | 布线后 routed_readback readback_equal=true |
| swerv_nangate45 | `inputs_located` | `PASS` | 2026-11-14 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/cases/ibench/swerv_nangate45/manifest.json` (`ce7f3eda70a7`) | 11/11 核心输入文件就位，与 provenance 零偏差 |
| swerv_nangate45 | `native_import` | `PASS` | 2026-11-15 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/task.json` (`11b60b9bfa9f`) | 历史任务通过（1.002 s）；当前部署因预算/代码哈希变更未入 runnable_cases |
| swerv_nangate45 | `floorplan` | `PASS` | 2026-11-15 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/task.json` (`11b60b9bfa9f`) | 历史任务通过（4.008 s） |
| swerv_nangate45 | `macro_placement` | `PASS` | 2026-11-15 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/task.json` (`11b60b9bfa9f`) | 历史任务通过（1.003 s，3 个 SRAM 宏） |
| swerv_nangate45 | `std_placement` | `PASS` | 2026-11-15 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/task.json` (`11b60b9bfa9f`) | 历史任务通过（14.036 s） |
| swerv_nangate45 | `cts` | `PASS` | 2026-11-15 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/task.json` (`11b60b9bfa9f`) | 历史任务通过（3.009 s） |
| swerv_nangate45 | `routing` | `PASS` | 2026-11-15 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/task.json` (`11b60b9bfa9f`) | 历史 6h 例外预算下通过（耗时 11,363.61 s ≈ 3.16 h），超出当前 5,400 s 默认预算 |
| swerv_nangate45 | `drc` | `PASS` | 2026-11-15 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/acceptance.json` (`c0642481adcf`) | 历史流程统计门通过，但残留原生 DRC 149,846 项（physical_quality_passed=false） |
| swerv_nangate45 | `gds_export` | `PASS` | 2026-11-15 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/acceptance.json` (`c0642481adcf`) | 历史任务产出 final.gds 并通过校验 |
| swerv_nangate45 | `def_readback` | `PASS` | 2026-11-15 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/acceptance.json` (`c0642481adcf`) | 历史任务 routed_readback 通过（1.004 s） |
| bp_fe | `inputs_located` | `FAIL` | 2026-11-21 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/manifest.json` (`73dab4f85bfe`) | 未在 cases/ 注册；bringup data/ 下 11 项未保留，原始/归一化 .v 网表不在账号目录下（10 项 PDK/SDC 在服务器有同哈希副本） |
| bp_fe | `native_import` | `PASS` | 2026-11-21 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/structural-bp_fe/import.json` (`6e8abf143c6e`) | 25,637 instances / 31,856 nets，归一化端点比对通过（aliases_checked=2511） |
| bp_fe | `floorplan` | `PASS` | 2026-11-21 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe/attempt-n62jgv8t/floorplan-evidence.json` (`74b494e2925f`) | 原始核心尺寸 583.68×583.8 um 与 1.6x 扩核均通过（17.032 s） |
| bp_fe | `macro_placement` | `FAIL` | 2026-11-21 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe/attempt-n62jgv8t/macro_placement-evidence.json` (`fe96af7802fa`) | 原始尺寸失败（rc=1，宏面积占比 47.24%，constraint cost 6.03e9）；仅 1.6x 扩核变体通过 |
| bp_fe | `std_placement` | `PASS` | 2026-11-21 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/validation.json` (`d0784ac38038`) | 仅 1.6x 扩核实验通过（52.135 s，4 项检查 0 违规）；原始尺寸未到达 |
| bp_fe | `cts` | `PASS` | 2026-11-21 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/cts-evidence.json` (`2ecc9ad5c631`) | 仅 1.6x 扩核实验通过（3.009 s，rc=0） |
| bp_fe | `routing` | `TIMEOUT` | 2026-11-21 | `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/routing-evidence.json` (`f875b3ac1b16`) | 1.6x 扩核实验在 5,400.676 s 超时（rc=124），卡在 TopologyGenerator 约 28,000/29,276 nets |
| bp_fe | `drc` | `NOT_RUN` | — | —（未运行） | 上游 routing 超时中断，未执行 |
| bp_fe | `gds_export` | `NOT_RUN` | — | —（未运行） | 上游 routing 超时中断，未执行 |
| bp_fe | `def_readback` | `NOT_RUN` | — | —（未运行） | 上游 routing 超时中断，未执行 |
