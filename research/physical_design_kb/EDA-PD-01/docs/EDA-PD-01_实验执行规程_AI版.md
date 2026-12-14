# EDA-PD-01 实验执行规程（AI Agent 版）

> 用途：交给 AI 编码/执行代理（Antigravity、Codex、Claude Code 等）逐步执行。
> 人读版：同目录下的 `EDA-PD-01_实验指导书_人读版.docx`。两份文档内容一致，冲突时以本文件的硬约束为准。
> 版本：v1（2026-12-11）｜任务负责人：汤彬武｜板块：4. 物理设计与知识库 → 模块「设计数据与物理基线」

---

## 0. 任务定义

### 0.1 目标
为 4 个含硬宏的设计建立**冻结、可复算、带证据**的物理数据基线，作为后续知识库、ModelSpec 和对照实验的共同起点。

### 0.2 两级验收
| 级别 | 截止 | 通过条件 |
|---|---|---|
| 任务 EDA-PD-01 | 2026-12-13 | ① 4 个案例的输入文件全部有 SHA-256 清单；② 每个案例都有“可运行阶段 / 卡点”结论；③ 结论的证据来自服务器真实回执或日志，不是推测 |
| 模块「设计数据与物理基线」 | 寒假前（建议 2026-12-27） | ① ≥3 个含宏案例的静态物理特征可复算（两次运行输出哈希一致）；② DEF 读取 → 原生写回 → 回读，语义 100% 一致（允许的等价变换须逐条登记）；③ 未测指标记为 `null` 并写明原因 |

### 0.3 案例范围（已于 2026-12-11 在服务器核实）
| case_id | PDK | 标准单元 | 硬宏 | 服务器位置（相对 `$SR`） | 已知状态 |
|---|---|---:|---:|---|---|
| `sky130_sram_pair` | Sky130 | 64 | 2 | `cases/sky130_sram_pair/` | 仅 placement_def 流程；是集成测试用例，不是功能处理器，不可用于时序/功耗结论 |
| `tinyram` | Nangate45 | 2,983（归一化后 3,053，+68 tie cell） | 2（`fakeram45_32x32`） | `cases/ibench/tinyram/` | 完整后端已验证 17/17，原生 DRC 1,041 |
| `swerv_nangate45` | Nangate45 | 6,777 | 3（`fakeram45_2048x39 / 256x34 / 64x21`） | `cases/ibench/swerv_nangate45/` | 已登记完整后端 profile，但不在当前部署的可运行列表中，需核实原因 |
| `bp_fe` | Nangate45 | 24,562 | 11 | **未注册**；证据在 `runs/structural-bp_fe/`、`runs/bringup-bp_fe-area160/` | 原始宏布局失败；核心 ×1.6 变体布线在 5,400 s 超时，未通过完整流程 |

其中 `$SR = /home/lxq_intern/ibench-demo/main-agent-remote-v1`。

---

## 1. 硬约束（违反任意一条立即停止并报告）

### MUST NOT
1. **不得修改** `$SR/cases/`、`$SR/runs/`、`$SR/macro_agent/`、`$SR/tools/`、`$SR/qualification-evidence/`、`~/ibench-demo/portable-runtime-v1/` 下的任何文件，也不得在其中新建文件。只读访问。
2. **不得复制** 网表、LEF、Liberty、DEF 等大文件到家目录。哈希和解析一律原地读取。
3. **不得**使用 sudo、提权或修改系统配置；**不得**读取其他用户的文件。
4. **不得**在服务器上直接启动未经本规程允许的 EDA 进程；完整后端流程只能通过 EDAgent 工作台提交（工作台有 FIFO 排队和合同校验）。
5. **不得**编造数值。任何无法测得的指标写 `null`，并在 `reason` 字段说明原因。
6. **不得**把私钥、API Key 写入任何输出文件或日志。

### MUST
1. 每次执行任何写入或运行前检查磁盘：`df -BG --output=avail /home | tail -1`。**可用空间 < 20 GB 时禁止任何 EDA 运行；< 10 GB 时停止全部写入并报告。**（2026-12-11 实测仅剩约 32 GB，根分区 100% 占用。）
2. 服务器端所有输出只写入 `~/pd01/`，总量上限 **500 MB**。每完成一个步骤执行 `du -sh ~/pd01` 并记录。
3. 原生 iEDA 进程（仅 E4 步骤）必须遵守：≤4 线程、≤8 GiB 地址空间、在 bwrap 沙箱内运行，运行方式**完全照抄** `$SR/macro_agent/portable_ieda.py` 与 `$SR/macro_agent/ieda_runtime.py` 中的调用方式，不得自行拼凑参数。
4. 长时间命令（>5 分钟）放进 `tmux new -s pd01`。
5. 每个步骤结束时把产出同步回本地 `D:\YT\SRTP-EDA\EDA-PD-01\data\`，并追加一条记录到 `D:\YT\SRTP-EDA\EDA-PD-01\logs\run_log.md`。
6. 每个数值都要带 `unit`、`kind`（`measured` / `declared` / `estimated` / `unknown`）和 `source`（文件路径 + sha256 或回执路径）。

---

## 2. 环境事实

| 项 | 值 |
|---|---|
| SSH 别名 | `office`（备用 `office-hk`），免密，须加 `-o BatchMode=yes` |
| 服务器 | Ubuntu 22.04，Python 3.10.12，有 tmux、bwrap；无 sudo；多人共享 |
| `$SR` | `/home/lxq_intern/ibench-demo/main-agent-remote-v1` |
| 可复用模块（服务器端已存在） | `$SR/macro_agent/def_validation.py`（`read_def(path)`、`lef_cells(path, units)`）、`p1_perception.py`、`aes_netlist.py`、`netlist_check.py` |
| tinyram manifest 关键字段 | `netlist=data/input0.v`，`tech_lef=data/input2.lef`，`cell_lefs=[data/input3.lef, data/input4.lef]`，`libs=[data/input5.lib, data/input6.lib]`，`sdc=data/input1.sdc`，`core_area_microns=[2.09,5.6,96.14,100.8]` |
| 本地工作区 | `D:\YT\SRTP-EDA\EDA-PD-01\`（子目录 `scripts\ data\ reports\ logs\ docs\`） |
| 本地仓库（只读参考） | `C:\Users\YT\Desktop\SRTP\EDA\EDAgent\` |
| 工作台 | 本地 `http://127.0.0.1:4173`，`/api/remote-status` 返回可运行案例列表 |

**PowerShell 注意**：向服务器传多行脚本时，不要内联在 `ssh "..."` 里（引号会冲突）。统一做法：
```powershell
Get-Content -Raw .\scripts\xxx.sh | ssh -o BatchMode=yes office "tr -d '\r' | bash -s"
```

---

## 3. 执行步骤

每一步按「输入 → 动作 → 产出 → 检查门 → 失败处理」执行。**上一步检查门未通过，不得进入下一步。**

### E0 环境与安全准备（预计 0.5 h）
- **动作**
  1. 本地创建 `D:\YT\SRTP-EDA\EDA-PD-01\{scripts,data,reports,logs,docs}`。
  2. `ssh -o BatchMode=yes office "id -u; hostname"`，期望 `1015` / `user`。
  3. 服务器创建 `~/pd01/{inputs,profile,matrix,roundtrip,tmp}`。
  4. 记录磁盘余量、`$SR/deployment-manifest.json` 的 sha256（作为部署版本标识）。
  5. 若工作台在运行，抓取 `/api/remote-status` 存为 `data/remote-status-<日期>.json`。
- **产出**：`logs/run_log.md` 首条记录（时间、UID、磁盘余量、部署哈希、可运行案例列表）。
- **检查门**：UID=1015；磁盘可用 ≥ 20 GB；`~/pd01` 已创建。

### E1 输入冻结与哈希清单（预计 1.5 h｜对应任务验收 ①）
- **动作**：对每个案例，按其 `manifest.json` 的 `netlist / tech_lef / cell_lefs / libs / sdc` 字段列出全部输入文件，原地计算 `sha256sum` 和字节数。
  - `bp_fe` 无 manifest：从 `runs/structural-bp_fe/import.json` 和 `runs/bringup-bp_fe-area160/attempt-*/` 中查找其实际使用的输入路径；找不到的文件记为 `missing` 并写明查找过的位置。
  - 与本地 `EDAgent\ic-workbench\case-packages.json` 中登记的 sha256 比对（tinyram、bp_fe 有登记）。**哈希不一致不是错误**：tinyram 服务器输入是归一化后的网表，须读取 `cases/ibench/tinyram/source-ancestry.json` 记录来源链。
- **产出**：`data/inputs/<case_id>.inputs.json`，结构：
```json
{
  "schema_version": "pd01-inputs-v1",
  "case_id": "tinyram",
  "collected_at": "2026-12-11T20:00:00+08:00",
  "manifest": {"path": "...", "sha256": "..."},
  "files": [
    {"role": "netlist", "path": "/abs/path", "bytes": 0, "sha256": "...", "status": "present"}
  ],
  "catalog_comparison": [
    {"role": "netlist", "catalog_sha256": "...", "server_sha256": "...", "match": false,
     "explanation": "server input is normalized; see source-ancestry.json"}
  ],
  "missing": []
}
```
- **检查门**：4 个案例的 `inputs.json` 都已生成；每个 `present` 文件都有 64 位 sha256；`missing` 非空时必须有原因。
- **失败处理**：manifest 指向的文件不存在 → 记为卡点 `INPUT_MISSING`，继续下一个案例，不要尝试修补。

### E2 静态物理特征提取（预计 2 h｜对应模块验收 ①③）
- **动作**：新建 `scripts/pd01_profile.py`（上传到 `~/pd01/` 运行），对每个案例只解析输入文件、不运行 EDA，计算下表指标。网表解析优先复用 `$SR/macro_agent/aes_netlist.parse`（参考 `p1_perception.input_profile` 的用法）；LEF 用 `def_validation.lef_cells`。运行时用 `PYTHONPATH=$SR` 导入，**不要修改这些模块**。

| 指标 | 单位 | kind | 计算方式 |
|---|---|---|---|
| `instances` | count | measured | 网表实例数 |
| `hard_macros` / `macro_masters` | count / list | measured | LEF 中 `CLASS BLOCK` 的实例 |
| `macro_sizes` | µm | measured | 每个宏的宽 × 高 |
| `stdcell_area` / `macro_area` | µm² | measured | LEF 尺寸 × 实例数 |
| `core_area` | µm² | declared | manifest `core_area_microns` |
| `macro_area_ratio` | ratio | estimated | macro_area / core_area |
| `nominal_utilization` | ratio | estimated | (stdcell_area + macro_area) / core_area，注明忽略行/阻塞 |
| `stdcell_util_excl_macro` | ratio | estimated | stdcell_area / (core_area − macro_area) |
| `nets`、`net_degree_p50/p95/max` | count | measured | 网表连接分区 |
| `macro_pin_nets` | count | measured | 至少连接一个宏引脚的线网数（每个宏分别统计） |
| `macro_macro_shared_nets` | count | measured | 同时连接两个及以上宏的线网数 |
| `clock_statements` | list | declared | SDC 中 `create_clock` 行 |
| `timing` / `congestion` / `power` | — | unknown | 固定为 `null`，reason = "static input profile; no physical implementation evaluated" |

- **复算检查**：同一案例运行两次，对输出 JSON（去掉 `collected_at` 字段后）计算 sha256，两次必须一致。
- **校验**：tinyram 的 `instances` 必须等于 manifest `expected_instances`（若存在），`macro_masters` 必须与 `expected_macro_masters` 一致；swerv 同理。不一致时停下来报告，不要“修正”数值。
- **产出**：`data/profile/<case_id>.profile.json`，每个指标形如 `{"value":..., "unit":"...", "kind":"...", "source":"...", "reason":null}`；外加汇总表 `reports/physical_profile_summary.csv`。
- **检查门**：≥3 个案例输出完整；复算哈希一致；所有 `unknown` 指标都有 reason。
- **失败处理**：解析器不支持某网表（例如 bp_fe 层次化/规模问题）→ 状态记为 `unsupported_netlist`，保存异常信息，不得手写近似值替代。

### E3 可运行阶段矩阵（预计 2 h｜对应任务验收 ②③）
- **阶段列**：`inputs_located`、`native_import`、`floorplan`、`macro_placement`、`std_placement`、`cts`、`routing`、`drc`、`gds_export`、`def_readback`。
- **单元格取值**：`PASS` / `FAIL` / `TIMEOUT` / `NOT_RUN` / `NOT_SUPPORTED`，每个单元格必须附 `evidence`（回执或日志的绝对路径 + sha256）和 `evidence_date`。
- **证据来源，按优先级**：
  1. `$SR/cases/ibench/<case>/qualification.json`（tinyram 已有：`status`、`drc_count`、`evidence`）；
  2. `$SR/runs/` 下该案例的历史运行 `task.json`、`stage-receipt.json`、阶段日志（tinyram 参考 `runs/remote-dd07d4706ec85d914e6a4d10/`）；
  3. `$SR/qualification-evidence/`（sky130_sram_pair 参考 `tool-ieda_imp_sram_pair.json`、`tool-ieda_ipl_sram_pair.json`）；
  4. bp_fe：`runs/structural-bp_fe/import.json`（导入）、`runs/bringup-bp_fe-area160/attempt-*/`（扩核实验，布线超时）；
  5. 本地 `EDAgent\docs\CASE_MATRIX.md`、`QUALIFICATION.md` 只能作为线索，**不能作为单元格证据**。
- **swerv_nangate45 专项**：查清它为何不在当前可运行列表中（是缺少当前部署的完整后端证据，还是输入/版本不匹配），把原因写进卡点。**本步骤不提交新的运行。**
- **产出**：`data/matrix/stage_matrix.json`、`reports/stage_matrix.md`（表格形式，供飞书粘贴）。
- **检查门**：4 个案例 × 10 个阶段共 40 个单元格全部有取值；除 `NOT_RUN` 外，每个单元格都有可打开的证据路径。

### E3.5 卡点清单（预计 1 h｜任务 EDA-PD-01 收尾）
- 为每个非 `PASS` 的单元格生成一条卡点：
```json
{"case_id":"bp_fe","stage":"routing","status":"TIMEOUT","category":"RUNTIME_BUDGET",
 "evidence":"...","observed":"topology generation 28,000/29,276 nets at 5,400.676 s",
 "next_action":"...","owner_board":"物理设计与知识库 | 测评 | 布局算法"}
```
- `category` 只能取：`INPUT_MISSING`、`IMPORT_CRASH`、`MACRO_PLACEMENT_FAIL`、`RUNTIME_BUDGET`、`DRC_RESIDUAL`、`NOT_QUALIFIED_ON_DEPLOYMENT`、`RESOURCE_LIMIT`、`UNKNOWN`。
- **产出**：`reports/blockers.md`、`data/matrix/blockers.json`。
- **检查门**：每条卡点都有证据和下一步动作；`UNKNOWN` 不超过 2 条。
- **完成后**：生成 `reports/EDA-PD-01_验收记录.md`（模板见第 5 节），通知用户提交飞书“验收记录与证据”。

### E4 DEF 回读一致性（模块级，预计 4 h，建议 12-14 至 12-20 完成）
- **前置条件**：E0–E3.5 全部通过；磁盘可用 ≥ 20 GB；服务器上没有本账号的其他 iEDA 进程（`pgrep -u lxq_intern -f iEDA` 为空）。
- **样本**：每个案例选一个已被接受的 DEF（优先 floorplan 或 macro_placement 阶段产物；tinyram 使用 `runs/remote-dd07d4706ec85d914e6a4d10/attempts/` 中已提交的 DEF；bp_fe 使用 `runs/structural-bp_fe/import.def`）。记录所选 DEF 的路径和 sha256。
- **三层检查**：
  1. **L1 解析自洽**：`read_def(A)` 连续调用两次结果相同；各 section 的声明数量与实际条目数一致（`read_def` 内部已校验，捕获异常即为失败）。
  2. **L2 原生回读**：在沙箱中用 iEDA 执行 `def_init -path A` → `def_save -path ~/pd01/roundtrip/<case>/B.def`，再比较 `read_def(A)` 与 `read_def(B)` 的 `design / units / die / components / nets / pins / physical`。运行方式照抄 `portable_ieda.py`；输出只写 `~/pd01/roundtrip/`。
  3. **L3 复用已有证据**：tinyram 的 `routed_readback` 阶段已有 `readback_equal=true`，记录其路径作为补充证据（不替代 L2）。
- **差异分类**：任何差异必须逐条列出，并归为以下之一：
  - `EQUIVALENT_TRANSFORM`：已知等价变换。例如 `macro_stages.py` 中记载的 UNPLACED 标准单元被导出为 `PLACED (-1,-1) N`。必须引用代码或文档出处。
  - `REAL_DIFFERENCE`：语义真的变了。出现即判定该案例 L2 失败。
- **产出**：`data/roundtrip/<case_id>.roundtrip.json`（含 A/B 路径、sha256、各 section 比较结果、差异清单及分类）、`reports/def_roundtrip_report.md`。
- **检查门**：≥3 个案例 L1、L2 均通过（`REAL_DIFFERENCE` 为 0）。
- **清理**：B.def 比较完成后只保留 sha256 和差异清单，删除 B.def，保证 `~/pd01` < 500 MB。

### E5 基线报告与复现包（模块级，预计 2 h，建议 12-27 前完成）
- 汇总 E1–E4 结果，生成 `reports/physical_baseline_report.md`，包括：案例总表、物理特征表、阶段矩阵、卡点、DEF 回读结论、已知局限。
- 复现包：`scripts/` 全部脚本 + `README.md`（一条命令复跑 E1/E2 的方法）+ 全部 JSON 产出的 sha256 清单 `reports/SHA256SUMS.txt`。
- **检查门**：另开一个干净会话，按 README 复跑 E2，输出哈希与原结果一致。

---

## 4. 停止条件（立即停止并报告用户）
- 磁盘可用 < 10 GB，或 `~/pd01` > 500 MB；
- SSH 连续 3 次超时（先试 `office-hk`，仍失败则停止，不要反复重试，防火墙可能封禁）；
- 需要写入只读目录才能继续；
- 解析结果与 manifest 声明值冲突；
- 发现服务器上有本账号遗留的 EDA 进程且来源不明。

## 5. 汇报格式

每个步骤完成后，向用户输出：
```
[E<n> 完成] <一句话结论>
- 产出：<本地路径列表>
- 检查门：<逐条 PASS/FAIL>
- 磁盘：服务器可用 <x> GB，~/pd01 占用 <y> MB
- 异常 / 卡点：<无 或 列表>
- 下一步：<E<n+1> 或 等待用户确认>
```

`reports/EDA-PD-01_验收记录.md` 模板（用于飞书“验收记录与证据”栏）：
```
EDA-PD-01 验收记录（<日期>）
1. 输入冻结：4/4 案例完成哈希清单 → data/inputs/
2. 可运行阶段矩阵：40/40 单元格有结论，证据来自服务器回执 → reports/stage_matrix.md
3. 卡点清单：<n> 条 → reports/blockers.md
4. 静态物理特征：<n>/4 案例，复算哈希一致 → reports/physical_profile_summary.csv
结论：通过 / 部分通过（原因：…）
```
