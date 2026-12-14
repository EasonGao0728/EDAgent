# EDA-PD-01 实验运行日志（run_log.md）

---

## [E0] 环境与安全准备（2026-12-12 23:36 +08:00）

- **SSH 与身份**：`ssh -o BatchMode=yes office` 正常，`uid=1015 (lxq_intern)`，`hostname=user`
- **服务器磁盘**：`/dev/nvme0n1p2` 总量 `3.6T`，可用 **`13G`**（较 12-11 的 `30G` 下降 17 GB）
  - **预警判定**：处于 `10 GB ≤ 可用 < 20 GB` 黄色预警区间——**严格禁止任何 EDA 运行**（E4 及工作台后端任务须待磁盘恢复 ≥ 20 GB 后再执行）；纯只读检查（E1/E2/E3）须确保服务器端零额外大文件写入。
- **服务器工作区**：`~/pd01/{inputs,profile,matrix,roundtrip,tmp}` 已创建，当前占用 **`24K`**（上限 `500 MB`）
- **部署版本哈希**：
  - 文件：`/home/lxq_intern/ibench-demo/main-agent-remote-v1/deployment-manifest.json`
  - 大小与时间：`103172` bytes，`2026-12-12 00:31:50 +08:00`（注：较 12-11 记录的 `102166` bytes / `f7df67a9...` 有更新）
  - SHA-256：`9183415521717967860e14a2097db329c7c7a65cb645795e580dbbdd6e107989`
- **本账号 EDA 进程**：`none`（12-11 观测到的 `stage-ds-5d892bf09e97e72b7297cf69` 进程已结束）
- **服务器负载**：`load average: 54.40, 64.49, 63.77`
- **本地工作台（127.0.0.1:4173）**：未启动（无法连接），故本步未抓取 `/api/remote-status`，待后续启动工作台或在 E3 从服务器回执核实可运行案例列表。
- **E0 检查门结论**：
  - `UID=1015`：PASS
  - `~/pd01` 已创建：PASS
  - `磁盘可用 ≥ 20 GB`：**WARN（实测 13 GB，未达 20 GB 门槛，但 ≥ 10 GB；后续 E1 采用服务器零写入纯只读方式推进，禁止任何 EDA 进程）**

---

## [E1] 输入冻结与哈希清单（2026-12-12 23:38 +08:00）

- **执行模式**：服务器端零写入纯只读采集（通过 `scripts/run_e1.py` 管道传入 `scripts/e1_remote_collect.py` 执行，所有 JSON 仅落盘本地 `D:\YT\SRTP-EDA\EDA-PD-01\data\inputs\`）。
- **服务器状态复核**：可用空间 **`13G`**，`~/pd01` 仍为 **`24K`**（本步服务器写入 `0 B`）。
- **4 个含宏案例核验结果**：
  1. **`sky130_sram_pair`**：7/7 核心输入文件存在（全部 64 位 SHA-256 校验完成），3 个溯源文件存在；`case-packages.json` 中声明的文件名全部在服务器就位（该旧档目录未记录 SHA-256）。
  2. **`tinyram`**：7/7 核心输入文件存在，3 个溯源文件存在；`sdc` 与 `case-packages.json` SHA-256 完全一致；服务器 `data/input0.v` 为归一化网表（`95602b19...`，新增 64 个 `LOGIC1_X1` + 4 个 `LOGIC0_X1`），其 `source-ancestry.json` 中 `original_netlist_sha256`（`6a986827...`）与 `case-packages.json` 完全一致；案例目录无独立 `design.json`。
  3. **`swerv_nangate45`**：11/11 核心输入文件存在，4 个溯源文件存在；全部文件名覆盖 `case-packages.json` 声明；服务器网表哈希与 `provenance/normalization.json` 的 `output_sha256`（`c58b2673...`，6,780 单元 = 5,989 原始叶单元 + 791 tie cell）一致；11/11 PDK 文件与 `provenance/sources.json` 哈希零偏差。
  4. **`bp_fe`**（未在 `cases/` 注册，取自 `runs/bringup-bp_fe-area160/attempt-ks1vh8yz/manifest.json` 与 `runs/structural-bp_fe/import.json`）：
     - `attempt-ks1vh8yz/data/input0.v ~ input10.lib` 共 11 项声明路径在 `data/` 下未保留（记录为 `missing` 预备卡点 `INPUT_MISSING`，含全部搜索路径）；
     - 通过跨目录 SHA-256 反查证实：**10/11 项（SDC + 全部 Nangate45 tech/cell/macro LEF 与 Liberty）**在服务器 `qualification-evidence/catalog-v1/pdks/nangate45/` 与 `runs/hold-calibration-20261115-v1/references/bp_fe/` 中存在**哈希完全一致的副本**；
     - 仅原始/归一化 Verilog 网表（`bp_fe_top.v` / `normalized_verilog`）不在 `/home/lxq_intern` 中，但其原生导入产物 `runs/structural-bp_fe/import.def`（4.18 MB，`2bf4a5c7...`）完整保留。
- **E1 检查门结论**：
  - 4 个案例的 `inputs.json` 均已生成：PASS
  - 所有 `present` 文件均具备 64 位 SHA-256：PASS（`bad_sha=0`）
  - 所有 `missing` 项均具备原因与搜索路径：PASS

---

## [E2] 静态物理特征提取与双次复算（2026-12-12 23:44 +08:00）

- **执行模式**：服务器端零写入纯只读（`scripts/run_e2.py` 两次独立管道执行 `scripts/pd01_profile.py`，复用 `$SR/macro_agent/{aes_netlist,def_validation,swerv_backend,netlist_check}`，未修改任何源码）。
- **服务器状态**：可用空间 **`13G`**，`~/pd01` 仍为 **`24K`**。
- **4 案例核心结果与复算哈希**：
  - `sky130_sram_pair`（Verilog+LEF+SDC）：66 实例（2 宏），核心面积 `2,190,400.0 µm²`，宏占比 `9.65%`，名义利用率 `9.67%`，299 线网（p95=3, max=5），宏间共享线网 `59`；2×复算哈希一致（`5e2030ed7a3b...`）。
  - `tinyram`（Verilog+LEF+SDC）：3,053 实例（2 宏），核心面积 `8,953.6 µm²`，宏占比 `17.75%`，名义利用率 `59.55%`，3,207 线网（p95=5, max=97），宏间共享线网 `24`；2×复算哈希一致（`3a50028b4981...`）。
  - `swerv_nangate45`（Verilog+LEF+SDC）：6,780 实例（3 宏），核心面积 `111,572.4 µm²`，宏占比 `47.42%`，名义利用率 `60.14%`，9,144 线网（p95=6, max=1,646），宏间共享线网 `1`；2×复算哈希一致（`1872c13e4c83...`）。
  - `bp_fe`（显式标注 `imported_def_fallback_verilog_missing`，来自 `runs/structural-bp_fe/import.def` + 同哈希 Nangate45 LEF/SDC）：25,637 实例（11 宏），原始核心面积 `340,752.4 µm²`（宏占比 `47.24%`，名义利用率 `60.33%`），1.6×扩核后 `873,514.2 µm²`（宏占比 `18.43%`，名义利用率 `23.53%`），31,856 线网（p95=5, max=4,327），宏间共享线网 `14`；2×复算哈希一致（`d2bf961ca235...`）。
- **E2 检查门结论**：`4/4` 案例完成（`≥3` 纯 Verilog）、`manifest` 一致性全部通过、2×复算 SHA-256 100% 一致、所有未知指标（`timing/congestion/power`）记 `null` 并注明原因：**PASS**。

---

## [E3 & E3.5] 40 格可运行阶段矩阵、卡点清单与验收记录（2026-12-12 23:49 +08:00）

- **执行模式**：服务器端零写入纯只读（`scripts/run_e3.py` 管道执行 `scripts/e3_remote_collect.py` 采集全部引用回执文件的 SHA-256 与时间戳）。
- **服务器状态**：可用空间 **`13G`**，`~/pd01` 仍为 **`24K`**。
- **关键核查结论**：
  - `swerv_nangate45` 未进入当前部署 `runnable_cases` 的精确原因（经 `case_readiness.ready()` 实测验证）：历史任务 `runs/remote-ba81f7bdbfebcf944da30462` 在 6 小时例外预算下布线耗时 `11,363.61 s`（超出当前 `5,400 s` 默认预算），且部署的 `swerv_backend.py`、`aes_transforms.py` 源码哈希已更新。
  - `bp_fe` 原始核心在 `macro_placement` 失败（`rc=1`，Macro constraint cost `6.03288e+09`），仅 1.6×扩核变体推进至 `legalization` 并在 `routing` 于 `5,400.676 s` 超时（`rc=124`）。
- **E3 检查门结论**：`40/40` 单元格完整、37/37 非 `NOT_RUN` 单元格全部绑定服务器可打开回执路径与 64 位 SHA-256：**PASS**。
- **E3.5 检查门结论**：生成 `9` 条卡点（`UNKNOWN=0`），每条均含证据、类别、责任板块与下一步动作，并产出飞书验收记录模板：**PASS**。

---

## [E4 & E5] 问题追踪归档、E4-L1/L3 验证与 E5 基线复现包（2026-12-12 23:57 +08:00）

- **问题汇总归档**：生成 `reports/EDA-PD-01_问题汇总与解决追踪.md` 与 `data/matrix/issues_log.json`，覆盖全部 11 项问题（7 项已就地解决/规避，4 项待外部资源/权限解锁），附管理员 `<server-admin>` 与高熙辰沟通模板。
- **E4（DEF 回读一致性）**：
  - 服务器实时门禁：磁盘可用 **`13G`**（`< 20G`），`~/pd01` 仍为 **`24K`**，`lxq_intern` 下存在 16 个活跃进程行（4 组他人 `bwrap+iEDA` 布线作业）$\rightarrow$ **L2 自动触发安全门禁拦截（未启动任何原生 EDA，服务器写入 `0 B`）**。
  - **L1（解析自洽）**：`tinyram`、`swerv_nangate45`、`bp_fe` 三份保留 `macro_placement.def` **3/3 PASS**（两次 `read_def` 规范化哈希 100% 一致）；`sky130_sram_pair` 服务器无保留 DEF（`NOT_AVAILABLE`）。
  - **L3（已有原生回读回执）**：**4/4 PASS**。
  - 产出：`data/roundtrip/*.roundtrip.json`、`reports/def_roundtrip_report.md`、带安全门禁的一键补跑脚本 `scripts/e4_roundtrip_remote.py` & `scripts/run_e4.py`。
- **E5（基线总报告与复现包）**：
  - 产出：`reports/physical_baseline_report.md`、`README.md`、`reports/第1期双周进度报告_汤彬武.md`、`reports/SHA256SUMS.txt`。
  - 按 `README.md` 在干净子进程中独立复跑 `run_e2.py`，校验 4 个案例的规范化输出 SHA-256 与先前记录完全一致。
