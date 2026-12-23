# 模块一「设计数据与物理基线」基线总报告（E5）

> 负责人：汤彬武 ｜ 板块：4. 物理设计与知识库 ｜ 版本：v1.1（2026-12-23 更新 `E4-L2` 收官态）
> 配套工作区：`D:\YT\SRTP-EDA\EDA-PD-01\` ｜ 部署版本指纹：`9183415521717967860e14a2097db329c7c7a65cb645795e580dbbdd6e107989`
> 当前达成状态：**`EDA-PD-01`（E0–E3.5 + E4 三层 DEF 回读）100% 全部完成（`E4-L1` 3/3、`E4-L2` 原生 iEDA 回读 3/3 PASS、`E4-L3` 4/4 PASS）。**

---

## 一、4 个含硬宏基准案例总览

| 案例 | PDK | 顶层 | 标准单元 | 硬宏数 | 宏型号 | 输入冻结（E1） | 当前部署在线可跑完整后端 | 实验角色定位 |
| :--- | :--- | :--- | ---: | ---: | :--- | :---: | :---: | :--- |
| **`sky130_sram_pair`** | Sky130 | `gcd` | 64 | 2 | `sky130_sram_1rw1r_44x64_8` ×2 | 7/7 就位 | 否（仅 `placement_def`） | 最小集成样例（L1 布局调通） |
| **`tinyram`** | Nangate45 | `tinyram` | 3,051 *(原 2,983 + 68 tie)* | 2 | `fakeram45_32x32` ×2 | 7/7 就位（溯源一致） | **是**（17/17，DRC 1,041） | 主力含宏完整后端基线 |
| **`swerv_nangate45`** | Nangate45 | `swerv_wrapper` | 6,777 *(含 791 tie)* | 3 | `2048x39 / 256x34 / 64x21` | 11/11 就位（溯源零偏差） | 否（历史 17/17，超预算+源码更新） | 中等规模高宏占比案例（L1/L2 扫描） |
| **`bp_fe`** | Nangate45 | `bp_fe_top` | 25,626 *(原 24,562 + 1,064 tie)* | 11 | `512x64` ×9、`64x7` ×1、`64x96` ×1 | 0/11 在 `data/`（10/11 同哈希找回，缺 `.v`） | 否（原核 MP 失败；1.6× 布线超时） | 多宏高拥塞难例 & 知识库负样本 |

---

## 二、静态物理特征汇总（E2，2× 独立复算 SHA-256 100% 一致）

| 案例 | 来源模式 | 核心面积 (µm²) | 标准单元面积 (µm²) | 宏面积 (µm²) | 宏面积占比 | 名义利用率 | 除宏后单元利用率 | 线网数 (p50 / p95 / max) | 宏引脚线网 / 宏间共享线网 | 复算 SHA-256 |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: | :--- |
| `sky130_sram_pair` | Verilog+LEF+SDC | 2,190,400.0 | 557.8 | 211,316.0 | 9.65% | 9.67% | 0.03% | 299 (2 / 3 / 5) | 150 / 59 | `5e2030ed7a3b` |
| `tinyram` | Verilog+LEF+SDC | 8,953.6 | 3,742.5 | 1,589.6 | 17.75% | 59.55% | 50.82% | 3,207 (2 / 5 / 97) | 140 / 24 | `3a50028b4981` |
| `swerv_nangate45` | Verilog+LEF+SDC | 111,572.4 | 14,187.4 | 52,906.8 | **47.42%** | 60.14% | 24.18% | 9,144 (2 / 6 / 1,646) | 347 / 1 | `1872c13e4c83` |
| `bp_fe`（原始核） | `import.def` + 同哈希 LEF/SDC | 340,752.4 | 44,619.6 | 160,967.0 | **47.24%** | 60.33% | 24.82% | 31,856 (2 / 5 / 4,327) | 1,414 / 14 | `d2bf961ca235` |
| `bp_fe`（1.6× 扩核） | 同上 | 873,514.2 | 44,619.6 | 160,967.0 | **18.43%** | 23.53% | 6.26% | 同上 | 同上 | 同上 |

- **未测指标声明**：`timing`、`congestion`、`power` 在静态输入阶段均严格记为 `null`（`kind: "unknown"`，`reason: "static input profile; no physical implementation evaluated"`），不做任何估算或外推。
- **物理设计发现（直接服务后续 ModelSpec 与专家知识库）**：
  1. `swerv_nangate45`（`47.42%`）与原始 `bp_fe`（`47.24%`）虽然总名义利用率都在常规 `60%` 左右，但**硬宏占比接近半个芯片面积**——当硬宏数量升至 11 个（`bp_fe`）时，原生宏布局器 `placer_run_mp` 直接因缺乏合法摆放空隙而崩溃（`constraint cost 6.03e9`）；1.6× 扩核将宏占比降至 `18.43%` 后即可通过至合法化阶段。
  2. 高宏占比（`>45%`）即使通过宏布局（如 `swerv_nangate45`），后续布线耗时（`3.16 h`）和原生 DRC（`149,846` 项）也急剧恶化——这是版图规划约束库（`EDA-PD-04`）和利用率/halo 实测扫描（`EDA-PD-05`）的核心切入点。

---

## 三、可运行阶段矩阵与关键卡点（E3 / E3.5）

完整 40 格矩阵与全部服务器证据 SHA-256 见 [stage_matrix.md](stage_matrix.md)，9 条技术卡点见 [blockers.md](blockers.md)，11 项全量问题与外部协同模板见 [EDA-PD-01_问题汇总与解决追踪.md](EDA-PD-01_问题汇总与解决追踪.md)。

---

## 四、DEF 回读一致性验证现状（E4）

完整明细见 [def_roundtrip_report.md](def_roundtrip_report.md)：
- **L1（纯 Python 解析自洽）**：`tinyram`、`swerv_nangate45`、`bp_fe` 三份保留 DEF **3/3 PASS**（两次解析规范化哈希完全一致，section 声明数与条目数零偏差）；`sky130_sram_pair` 服务器无保留 DEF，记为 `NOT_AVAILABLE`。
- **L3（已有服务器原生回读回执）**：**4/4 PASS**（`tinyram` & `swerv_nangate45` 具备 `routed_readback` 证据、`sky130_sram_pair` 具备 `export_def readback_equal=true`、`bp_fe` 具备 `export_def-io-compatibility.json physical_semantics_equal=true`）。
- **L2（沙箱原生 `def_init -> def_save`）**：**3/3 PASS（`2026-12-23` 真机实测）**——`tinyram`、`swerv_nangate45`、`bp_fe` 三份保留 DEF 均完成原生回读且 `real_diff=0, eq_xfm=0`，全部临时 `B.def` 已自动清理。

---

## 五、已知局限与诚实声明

1. **非制造签核**：`tinyram`（1,041 DRC）与历史 `swerv_nangate45`（149,846 DRC）的 `PASS` 仅代表工作流阶段与数据检查门通过，不代表物理签核清洁；诊断 STA 不含提取寄生（SPEF）。
2. **`bp_fe` 来源口径**：因原始/归一化 `.v` 网表未保留在 `/home/lxq_intern`，其 E2 静态特征基于已通过端点核验的 `runs/structural-bp_fe/import.def` 提取，并与纯 Verilog 案例在 JSON/CSV 中显式区分。
3. **E4-L2 收官记录**：`2026-12-12` 曾因磁盘仅 13 GB 与共用作业暂停；`2026-12-23` 空间恢复至 ≥ 200 GB 且账号空闲后已补跑完成 **3/3 PASS**（详见 [def_roundtrip_report.md](def_roundtrip_report.md)）。
