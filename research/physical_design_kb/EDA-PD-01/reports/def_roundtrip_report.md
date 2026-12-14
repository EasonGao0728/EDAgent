# EDA-PD-01 DEF 回读一致性验证报告（E4）

> 检查时间：2026-12-12T23:55:46+08:00 ｜ 服务器磁盘可用：`13G` ｜ `~/pd01`：`24K	/home/lxq_intern/pd01` ｜ 本账号活跃 iEDA 进程数：`16`

## 一、三层校验总览

| 案例 | 样本 DEF（阶段） | L1 解析自洽 | L2 原生 iEDA 回读 | L3 已有服务器回读证据 | 组件数 / 线网数 / DBU |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **tinyram** | `macro_placement.def` | `PASS` | `BLOCKED_BY_SAFETY_GATE` | `PASS` | 3053 / 3207 / 2000 |
| **swerv_nangate45** | `macro_placement.def` | `PASS` | `BLOCKED_BY_SAFETY_GATE` | `PASS` | 6780 / 9144 / 2000 |
| **bp_fe** | `macro_placement.def` | `PASS` | `BLOCKED_BY_SAFETY_GATE` | `PASS` | 25637 / 31856 / 2000 |
| **sky130_sram_pair** | `—（服务器无保留 DEF）` | `NOT_AVAILABLE` | `NOT_AVAILABLE` | `PASS` | — |

## 二、L1 与 L3 核验明细（零写入实测）

### tinyram
- **L1（`read_def` 双次独立解析 + section 计数校验）**：`PASS`，`def_a` = `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/attempts/a4563e04d1b1/result/macro_placement.def`（`437627` B，SHA-256 `8418f636d0c2f466...`），两次解析规范化哈希完全一致（`2d682fff4864eb04...`）。
- **L3（已有回读回执）**：`PASS`，`readback_equal=True`，证据：`/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-dd07d4706ec85d914e6a4d10/attempts/d1189ebcd3ed/routed_readback-evidence.json`（SHA-256 `b43241c63e41549d...`）——Existing native routed_readback receipt (supplemental L3, does not replace fresh L2)

### swerv_nangate45
- **L1（`read_def` 双次独立解析 + section 计数校验）**：`PASS`，`def_a` = `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/attempts/1493ee8175e3/result/macro_placement.def`（`1357691` B，SHA-256 `8e7633472dd81ca5...`），两次解析规范化哈希完全一致（`e33ba0ab4d4b00c9...`）。
- **L3（已有回读回执）**：`PASS`，`readback_equal=True`，证据：`/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/remote-ba81f7bdbfebcf944da30462/task.json`（SHA-256 `11b60b9bfa9f0d0d...`）——Historical full-backend routed_readback stage receipt (remote-ba81f7bdbfebcf944da30462)

### bp_fe
- **L1（`read_def` 双次独立解析 + section 计数校验）**：`PASS`，`def_a` = `/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/result/macro_placement.def`（`4710714` B，SHA-256 `73eab16590cc507a...`），两次解析规范化哈希完全一致（`ff4fb07ef8a8415e...`）。
- **L3（已有回读回执）**：`PASS`，`readback_equal=True`，证据：`/home/lxq_intern/ibench-demo/main-agent-remote-v1/runs/bringup-bp_fe-area160/attempt-ks1vh8yz/export_def-io-compatibility.json`（SHA-256 `e4ecce5857369a37...`）——Existing 1.6x bringup export_def IO-compatibility roundtrip check (routed_readback NOT_RUN due to routing timeout)

### sky130_sram_pair
- **L1**：`NOT_AVAILABLE`（No retained DEF file on server）
- **L3（已有回读回执）**：`PASS`，`readback_equal=True`，证据：`/home/lxq_intern/ibench-demo/main-agent-remote-v1/qualification-evidence/tool-ieda_imp_sram_pair.json`（SHA-256 `6b1642c754b8b7a9...`）——Existing placement-stage export_def readback receipt (tool-ieda_imp_sram_pair.json)

## 三、L2（沙箱原生 `def_init -> def_save`）当前门禁与一键补跑命令

- **门禁状态**：`l2_allowed=False`；当前拦截原因：`['DISK_BELOW_20GB (avail=13G < 20G)', 'ACTIVE_LXQ_INTERN_IEDA_PROCS (count=16)']`。
- **规程说明**：硬约束要求服务器可用磁盘 ≥ 20 GB 且 `lxq_intern` 下无其他在途 iEDA 进程方可启动原生沙箱。待管理员清理磁盘且共用作业结束后，运行以下单条命令即可自动执行 L2、校验差异并清理临时 `B.def`：

```powershell
cd D:\YT\SRTP-EDA\EDA-PD-01
py -3 .\scripts\run_e4.py --run-l2
```
