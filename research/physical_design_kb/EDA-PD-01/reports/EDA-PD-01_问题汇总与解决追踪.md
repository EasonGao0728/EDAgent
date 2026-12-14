# EDA-PD-01 问题汇总与解决追踪（截至 2026-12-12）

> 负责人：汤彬武 ｜ 工作区：`D:\YT\SRTP-EDA\EDA-PD-01\` ｜ 数据来源：`E0–E4` 实测回执与服务器实时核查
> 原则：区分**已就地解决 / 已闭环规避**的问题与**需外部权限/资源协助**的阻塞项，每条均附服务器客观证据，不掩盖、不越权。

---

## 一、问题总览表（共 11 项）

| 编号 | 级别 | 类别 | 涉及对象 | 当前状态 | 问题现象（实测事实） | 解决方案 / 当前处理进展 | 协同方 |
| :--- | :---: | :--- | :--- | :---: | :--- | :--- | :--- |
| **ISS-01** | **P0 阻塞** | `RESOURCE_LIMIT` | 办公室服务器 `/` 分区 | **待外部处理**（只读步骤已规避） | `/dev/nvme0n1p2`（3.6T）已用 100%，可用空间从 12-11 的 30 GB 降至 **13 GB**，低于规程 20 GB EDA 安全线 | **已规避**：E0–E3.5 与 E4-L1/L3 全程采用服务器端 `0 B` 零写入管道模式（`~/pd01` 仅占 `24 KB`）；**待解决**：联系管理员 `<server-admin>` 清理服务器公共空间至 ≥20 GB 后解锁 E4-L2 | 管理员 `<server-admin>` |
| **ISS-02** | **P0 阻塞** | `RESOURCE_LIMIT` | 共享账号 `lxq_intern` | **待错峰解锁** | 2026-12-12 23:53 实测 `lxq_intern` 下有 **4 个在途 `bwrap+iEDA` 布线作业**（`stage-ds-dbf17283`、`056e1b69`、`28d125f0`、`01a7799a`），负载 `54+` | **已按规程停跑原生 EDA**：未强行启动 E4-L2，已在 `scripts/e4_roundtrip_remote.py` 内置自动进程门禁，待账号空闲 + 磁盘 ≥20 GB 时一键补跑 | 课题组共用成员 |
| **ISS-03** | **P1 高** | `INPUT_MISSING` | `bp_fe` | **已部分解决（10/11 找回；.v 待补权限）** | `bp_fe` 未在 `cases/` 注册；`runs/bringup-bp_fe-area160/attempt-ks1vh8yz/data/` 下 11 项输入未保留，原始/归一化 `.v` 不在 `/home/lxq_intern` | **已就地解决**：跨目录 SHA-256 反查找回 **10/11 项（SDC + 全部 Nangate45/fakeram LEF 与 Liberty）**同哈希副本，并基于已验证 `runs/structural-bp_fe/import.def` 完成 E2 静态特征与 E4-L1 校验（显式标注来源）；**待补充**：向高熙辰确认原始 benchmark 目录权限 | 高熙辰 / 测评 |
| **ISS-04** | **P1 高** | `NOT_QUALIFIED_ON_DEPLOYMENT` | `swerv_nangate45` | **根因已查明，待重跑资格化** | 已注册在 `cases/ibench/swerv_nangate45/` 但不在当前 `runnable_cases` 中，工作台拒绝提交完整后端 | **已查明精确根因**（`case_readiness.ready()` 实测）：① 历史 17/17 任务 `remote-ba81f7bdbfebcf944da30462` 使用 6h 例外预算（实测布线 `11,363.61 s` > 当前默认 `5,400 s`）；② `swerv_backend.py` 与 `aes_transforms.py` 哈希已更新；**下一步**：磁盘恢复后与测评板块协调在当前部署重跑或申请单案例预算 | 测评 / 高熙辰 |
| **ISS-05** | **P1 高** | `RUNTIME_BUDGET` | `swerv_nangate45` | **已制定分层规避策略** | 完整后端布线耗时 `11,363.61 s`（≈3.16 h），超过默认 `routing_seconds=5,400 s` 与 `wall_seconds=7,200 s` | **已规避**：前期版图规划与知识库扫描（`EDA-PD-04/05`）限定在 L1/L2（宏布局+标准单元布局，实测仅 `<25 s`），仅对入围方案安排 `tmux` 长预算全流程复核 | 物理设计与知识库 / 测评 |
| **ISS-06** | **P1 高** | `MACRO_PLACEMENT_FAIL` | `bp_fe`（原始核心） | **已完成物理解释并转为知识库素材** | 原始核心 `583.68×583.8 µm` 下 `placer_run_mp` 失败（`rc=1`，`Macro constraint cost 6.03288e+09`） | **已量化归因**：E2 实测证实其 11 个硬宏面积占比高达 **47.24%**（名义利用率 `60.33%`），1.6× 扩核后宏占比降至 `18.43%` 即通过；该对正反例直接沉淀为 `EDA-PD-03/04` 专家知识条目与约束阈值依据 | 物理设计与知识库 / 布局算法 |
| **ISS-07** | **P1 高** | `RUNTIME_BUDGET` | `bp_fe`（1.6× 扩核） | **已定位瓶颈，纳入早停研究样本** | 1.6× 扩核变体在 `routing` 阶段于 `5,400.676 s` 超时（`rc=124`），卡在 `TopologyGenerator` 约 `28,000/29,276 nets`，下游 DRC/GDS/回读未执行 | 明确不列为在线完整后端案例；作为 `EDA-PD-05` 大网表阶段早停与布线预算标定典型样本 | 测评 / 布局算法 |
| **ISS-08** | **P2 中** | `DRC_RESIDUAL` | `tinyram` / `swerv_nangate45` | **已知基线边界，纳入后续优化对照** | `tinyram` 残留原生 DRC **1,041 项**（`route_complete=false`），`swerv_nangate45` 历史全流程残留 **149,846 项**，`physical_quality_passed=false` | 严守“不将工作流通过混同于签核通过”红线；作为后续版图规划参数扫描（利用率/halo/通道）与智能体 DRC 演化的对照基线 | 全组四板块 |
| **ISS-09** | **P2 中** | `NOT_QUALIFIED_ON_DEPLOYMENT` | `sky130_sram_pair` | **已界定实验角色，无阻塞** | 仅支持 6 阶段 `placement_def` 集成流程，且服务器无保留 `.def` 文件（原回执来自 Windows `D:\aiEDA` 目录） | 限定用于 L1 布局脚本调通与快速回归，不用于布线/时序/功耗结论；L3 复用服务器 `tool-ieda_imp_sram_pair.json` 中 `readback_equal=true` 证据 | 物理设计与知识库 |
| **ISS-10** | **P3 低** | `CONFIG_DRIFT` | 服务器部署 & 本机工作台 | **已记录版本指纹** | ① 服务器 `deployment-manifest.json` 在 `2026-12-12 00:31:50` 发生更新（`f7df67a9...` → `91834155...`）；② E0 检查时本机工作台（`127.0.0.1:4173`）未启动，`/api/remote-status` 复用 `11-27` 证据并经服务器源码复核 | 所有 E1–E4 产出均已绑定最新 `deployment_manifest_sha256`；后续提交工作台任务前重新抓取 `/api/remote-status` 刷新快照 | 汤彬武 / 高熙辰 |
| **ISS-11** | **P3 低** | `SCRIPT_COMPAT` | Windows PowerShell 5.1 | **已彻底解决** | PowerShell 5.1 中内联 SSH 单行命令易与 `||`、双引号及 `\r\n` 换行冲突导致解析报错 | **已标准化**：全部远端脚本统一落地到 `scripts/*.py` 或 `scripts/*.sh`，通过本地 Python `subprocess` / `Get-Content -Raw ... | ssh office "tr -d '\r' | python3 -"` 传输执行 | 汤彬武 |

---

## 二、可直接发送的外部协作沟通模板

### 1. 发给服务器管理员（`<server-admin>`）—— 申请清理 `/` 分区空间（解决 ISS-01）
> 你好，我是使用 `lxq_intern` 账号做 SRTP 物理设计基线实验的汤彬武。刚才检查发现服务器 `/` 分区（3.6T）目前剩余空间只剩 **13 GB（100% 占用）**。我们组内实验规程要求可用空间低于 20 GB 禁止启动新的 iEDA 作业，因此我们的只读盘点已经采用零写入模式完成了（`~/pd01` 仅占 24 KB），但下一步的 DEF 原生回读一致性校验目前被磁盘空间阻塞。麻烦方便时帮忙看下公共磁盘是否可以清理一些临时/历史大文件，腾出 ≥20 GB 空间？非常感谢！

### 2. 发给组长（高熙辰）—— 同步 `bp_fe` 网表与 `swerv_nangate45` 准入问题（解决 ISS-03 / ISS-04）
> 熙辰，`EDA-PD-01` 的 4 案例输入冻结、静态物理特征（4 例均通过 2 次复算一致）、40 格可运行阶段矩阵和卡点清单已经全部跑完整理好了。同步两个发现：
> 1. `bp_fe` 的 10 个 PDK/SDC 文件在服务器上都能按 SHA-256 找到同哈希副本，只缺原始/归一化 `.v` 网表（目前我用 `runs/structural-bp_fe/import.def` 做了带显式标注的静态特征和 L1 解析校验）；如果后面需要完整输入包，麻烦告知原始 benchmark 根目录路径或权限。
> 2. `swerv_nangate45` 没进 `runnable_cases` 实测确认是因为 `remote-ba81f7bdbfebcf944da30462` 当时跑了 3.16 小时布线超过当前 90 分钟默认预算，加上 `swerv_backend.py` 和 `aes_transforms.py` 哈希更新了。等服务器空间宽裕后我们可以和测评组一起定一下要不要重跑资格化。
