# SRTP 数字芯片版图规划智能体 · 物理设计与知识库板块中期实验总报告

> 项目名称：数字芯片版图规划智能体与布局算法发现（东南大学国家级 SRTP）  
> 负责人：汤彬武（4. 物理设计与知识库） ｜ 更新日期：2026-12-23 ｜ 工程总目录：`research/physical_design_kb/`

---

## 一、板块定位与里程碑总览

本板块位于「数字芯片后端物理专家经验」与「主布局智能体（MP Agent）/ 算法工具智能体（Tool Maker）/ 受控宿主」之间，严格围绕 **「01 可追溯、02 可拒答、03 不越界、04 可沉淀」** 四项工程准则推进 `EDA-PD-01` ~ `EDA-PD-08` 八项子任务。截至 `2026-12-23`，`EDA-PD-01 / 03 / 04 / 05 / 06 / 08` 与跨板块零侵入桥接层 `EDA-PD-Bridge` 全部真机收官，上游 7 模块共 **`140` 份文件**通过实时 SHA-256 完整性核验（零篡改、零外部第三方依赖），现役已核验知识库达 **`122 / 120` 条**。

| 任务编号 | 计划节点 | 当前状态 | 核心交付与实测结果 | 剩余跨板块协同 |
| :--- | :---: | :---: | :--- | :--- |
| **`EDA-PD-01`** | M1 (`12-13`) | ✅ 100% 完成 | 4 含宏基准输入冻结与 2× 复算画像；40/40 阶段矩阵（37 格绑服务器 SHA-256，9 卡点 `UNKNOWN=0`）；**E4 L1 3/3、L2 原生 iEDA 回读 3/3（`real_diff=0, eq_xfm=0`）、L3 4/4 全通过** | 零阻塞（23 项校验全通） |
| **`EDA-PD-02`** | M1 (`12-20`) | ✅ 初版完成（待联调签认） | 3 套 Draft 2020-12 契约 Schema + 正反例集 + 参考实现（10/10 单测 PASS），1:1 对齐 `EDAgent` `dsh/` 与 `macro_agent/` | 待高熙辰签认 5 项接口字段 |
| **`EDA-PD-03`** | M2 (`01-05`) | ✅ 100% 完成 | 48 条 6 类已复核知识库（`27a3bb7bb03c`）+ 双语 BM25 与 Fail-Closed 版本门控检索；76 题评测 `Recall@3=1.00`、`no_match=1.00`、**版本拦截 `100%`**（+90.0 pp）、溯源 `100%` | 零阻塞（9/9 单测 PASS） |
| **`EDA-PD-04`** | M2 (`01-10`) | ✅ 100% 完成 | 19 条 ModelSpec 规则（`d9ee00273c1e`：14 硬 + 1 软 + 4 目标）+ 整数 DBU 扫描线检查器；**11/11 冲突零放松**、`tinyram/final.def` 6,004 实例 100% 一致（4/4 iEDA 轨道 PASS） | 零阻塞（6/6 测试组 PASS） |
| **`EDA-PD-05`** | M3 (`01-31`) | ✅ 100% 完成 | **真机 `bwrap` 扫描 36/36 完成**（`PASS=33 / ABORT=2 / FAIL=1`，`352.68 s`，`~/pd01` 占 `66 MB`）；`v1` 历史标定（`N=5`）`FSR=0.0`、召回 `1.0`、节时 **`11,401.61 s` / `95.61%`**；`v1` 真机标定（`N=36`）`FSR=0.0`、召回 `0.6667`；独立 `ES-03b`（`v2`）召回 **`1.0000`** 且 `FSR=0.0000` | 零阻塞（冻结 `v1` 不变，8/8 单测 PASS） |
| **`EDA-PD-06`** | M3 (`02-15`) | ✅ 100% 完成 | 双层 Reflexion 引擎 + 8 重门禁；短期跨任务可见 `0`、**10/10 对抗拦截（未复核入库 `0`）**；**真机 36/36 批量入库**达成 **`122 / 120`** 条（76Q 回归 `1.00` 零退化） | 零阻塞（7/7 测试组 PASS） |
| **`EDA-PD-07`** | M4 (`03-05`) | 🟡 协议/冻结/编排 100% 完成 | 9 份基线哈希冻结锁（`e1f939b9776a`）、Tier-A(`ariane`) / Tier-B(`blackparrot`) 分层防泄漏审计（已覆盖真机扫描与知识库，**`0` 泄漏**，`5/5` Gate 3 拦截）、`ablation_runner.py` 编排器就绪（10/10 单测 PASS） | 协同团队在留出集实跑三组消融 |
| **`EDA-PD-08`** | M4 (`03-15`) | ✅ 100% 完成 | 整合 **`122 / 120`** 条已核验知识资产（`remaining_gap=0`）+ 4 幕实时工作台演示 + 离线 HTML + 6 张实测图与 12 页答辩 `.pptx`（`1.78 MB`）+ 总报告 | 零阻塞（7/7 单测 PASS） |

---

## 二、核心技术突破与实测结果综述

### 2.1 物理基准家底与 E4 DEF 回读闭环（`EDA-PD-01`）
通过对办公室服务器只读基线（`/home/lxq_intern/ibench-demo/main-agent-remote-v1`）4 个含宏基准的输入冻结与双次独立静态特征复算（SHA-256 100% 一致），明确了含宏布局核心物理边界，并完成 `E4` 三层回读验证（L1 `3/3`、L2 原生 iEDA 回读 **`3/3 PASS`** `real_diff=0, eq_xfm=0`、L3 `4/4`）：
- **`tinyram`**（Nangate45，2 宏，宏占比 `17.75%`）：当前唯一在线贯通 17 阶段完整后端的含宏基线，原生 DRC 为 `1,041` 项；
- **`sky130_sram_pair`**（Sky130，2 宏）：部署配置支持至 Placement DEF，越级请求后续阶段被明确拦截（`BLK-01`）；
- **`swerv_nangate45`**（Nangate45，3 宏，宏占比 **`47.42%`**）：原核高宏占比诱发 `11,363.61 s`（3.16 h）详布长尾与 `149,846` 项 DRC 恶化；
- **`bp_fe`**（Nangate45，11 宏）：原核宏占比 **`47.24%`** 触发原生 iMP 失败；经 `1.6x` 站点对齐扩核降至 `18.43%` 后打通至合法化，详布在 5,400 s 预算内于 `TopologyGenerator` 超时（`BLK-08`）。

### 2.2 专家知识库构建与检索消融评测（`EDA-PD-03` vs `EDA-PD-02` 基线）
在 48 条冻结基线条目（`literature:8 / expert_heuristic:8 / backend_doc:8 / project_api:10 / success_case:7 / failure_postmortem:7`；31/31 本地引用实时 LF-SHA-256 零漂移）及 76 题人工标注评测集上：

| 评测指标 | 计划门槛 | `EDA-PD-02` 朴素基线 | `EDA-PD-03` 升级检索引擎 | 增益 / 结论 |
| :--- | :---: | :---: | :---: | :---: |
| `Recall@3`（51 题范围内） | $\ge 0.85$ | `0.9216` | **`1.0000`** | **+7.84 pp / PASS** |
| `Hit@1` / `MRR@3` | — | `0.9216` | **`1.0000`** | **+7.84 pp / PASS** |
| `Full-Recall@3` | — | `0.9216` | **`0.9608`** | **+3.92 pp / PASS** |
| 越界 `no_match` 正确率（15 题） | $\ge 0.95$ | `1.0000` | **`1.0000`** | **零过滤 11/11 零泄漏 / PASS** |
| **版本不兼容拦截率（10 题）** | **`100%`** | `0.1000` (1/10) | **`1.0000` (10/10)** | **+90.00 pp / PASS** |
| 引用可回溯率 | `100%` | `1.0000` | **`1.0000` (84/84)** | **100% 绑定原文 / PASS** |

### 2.3 ModelSpec 形式化规则库与独立几何校验（`EDA-PD-04`）
- 形式化冻结 **19 条规则**（14 硬约束 + 1 高互联宏簇软约束 + 4 目标函数），全部绑定 `EDA-PD-03` `KB-*` 条目与明确量纲定义；
- 独立检查器采用整数 DBU 零容差校验、$O(N\log N)$ 扫描线重叠加测与 8 朝向引脚变换，`tinyram/final.def`（6,004 实例）原生合法性 100% 一致，同时检出基线 `3.9425 um < 8.0 um` 窄通道与 `552` 次 `4.0 um` halo 侵入；11/11 静态约束冲突均返回 `ABORT_SPEC_CONFLICT` 且 `relaxed = false`。

### 2.4 真机参数扫描、早停再标定与双层 Reflexion 闭环（`EDA-PD-05` & `EDA-PD-06`）
- **真机 36 组扫描（[EDA-PD-05_真机扫描与早停再标定报告.md](../../EDA-PD-05/reports/EDA-PD-05_%E7%9C%9F%E6%9C%BA%E6%89%AB%E6%8F%8F%E4%B8%8E%E6%97%A9%E5%81%9C%E5%86%8D%E6%A0%87%E5%AE%9A%E6%8A%A5%E5%91%8A.md)）**：`PASS=33`（`tinyram` 16/16、`sky130_sram_pair` 9/10、`swerv_nangate45` 8/10）、`ABORT_SPEC_CONFLICT=2`（`SWP-017` 站点未对齐、`SWP-027` 宏占比 `0.4742 > 0.45`）、`FAIL=1`（`SWP-031`：`AR=0.80, core_scale=1.30x` 通过 PD-04 预检与宏布局后，在 `iPL NesterovPlace` 第 380 轮发散、`Overflow=0.12952 > 0.10`）。同时实测揭示 `31/32` 组请求 `halo > 0` 的通过运行仍检出标准单元侵入保护环（`4 – 1,067` 处），已写入知识库 `limitations`。
- **阶段早停（`ES-01` ~ `ES-04` 与独立 `ES-03b` `v2`）**：首版历史标定（`PD-01`, `N=5`）误停率 `0.0000`、真停召回率 `1.0000`、节省后端耗时 **`11,401.61 s / 11,925.72 s`（`95.61%`）**；真机扫描 `v1` 再标定（`PD-05`, `N=36`）保持误停率 **`0.0000`**（0/33）、真停召回率 `0.6667`（2/3）。在不触动冻结 `v1` 的前提下新增独立候选 `ES-03b`（`v2`，见 [EDA-PD-05_ES03b早停判据v2独立验证报告.md](../../EDA-PD-05/reports/EDA-PD-05_ES03b%E6%97%A9%E5%81%9C%E5%88%A4%E6%8D%AEv2%E7%8B%AC%E7%AB%8B%E9%AA%8C%E8%AF%81%E6%8A%A5%E5%91%8A.md)），直采 34 份 `run.log` 证实全部 33 组 `PASS` 的 `final_overflow ∈ [0.0, 0.0999433]`，将 `PD-05` `N=36` 真停召回提升至 **`1.0000`**（`3/3`）且保持 `FSR=0.0000`（本次仅至 `placement`，如实记实测节时 `0.0 s`）。
- **双层 Reflexion 与真机批量沉淀**：1:1 兼容 `EDAgent/dsh/decision-context.mjs`，验证短期跨任务可见 `0`、10 类对抗攻击 **`10/10` 拦截（未复核入库 = `0`）**；真机 36 组回执经 8 重门禁 **`admitted=36, rejected=0, duplicates=0`**，并已修复 `KB-SWP-031` 误归因为 `MS-MACRO_AREA_RATIO_CAP` 的缺陷与 31 条 halo 侵入提示。

### 2.5 留出集两层冻结隔离与消融编排（`EDA-PD-07`）
- 实时审计覆盖 `PD-03` 48 条、`PD-05` 矩阵 36 + 真机 36 + 标定 5/36、`PD-06` Demo 2 + 真机 Overlay 36，留出集泄漏全部 = **`0`**，冻结锁 **`e1f939b9776a`** 零漂移，`5/5` 留出渗透探针被 Gate 3 阻断；
- 严格分离 **Tier-A（`ariane133`/`ariane136`，严格未见 RTL 家族）** 与 **Tier-B（`bp_be`/`bp_multi`/`bp`/`bp_quad`，同族跨规模）**；新增 `ablation_runner.py` 联动 `_deploy_edagent` 的 `EDAGENT_ABLATION_ARM` 开关（`G0/G1/G2`），离线冒烟数据显式标为 `is_live_server_result = false` / `SIMULATED_DRY_RUN_SMOKE_ONLY`。

---

## 三、现役知识库资产总包（`122 / 120` 条，M4 达标）

经 [kb_m4_expansion.py](../src/kb_m4_expansion.py) 与 [asset_packager.py](../src/asset_packager.py) 只读汇总（[kb_assets_consolidated_v1.json](../data/kb_assets_consolidated_v1.json)，不改动冻结的 `EDA-PD-03` 48 条基线），现役已核验活跃条目已达 **`122 / 120` 条**（`48` 条 PD-03 静态库 + `36` 条 PD-08 M4 静态扩展 + `2` 条 PD-06 Demo + **`36` 条 PD-06 真机扫描沉淀**；重复 ID = `0`，留出集泄漏 = `0`）：
- **分类分布**：`literature: 18`、`expert_heuristic: 16`、`backend_doc: 14`、`project_api: 22`、`success_case: 41`、`failure_postmortem: 11`。
- **检索回归验证**：86 条静态+Demo 扩展在 76Q 老集与 36Q 新集均达 `Recall@3=1.00, Hit@1=1.0, 版本拦截=100%`（[kb_m4_regression_eval_v1.json](./kb_m4_regression_eval_v1.json)）；叠加 36 条真机条目后的 **122 条全库**在 76Q 评测集亦保持 `Recall@3=1.00, Hit@1=1.0, no_match=1.00, 版本拦截=100%` 零退化（见 [live_batch_ingest_report.json](../../EDA-PD-06/reports/live_batch_ingest_report.json)）。

---

## 四、诚实边界披露与中期前剩余协同收尾

1. **评价层级诚实边界**：全部实测均严格标注所在层级（`L0`/`L1`/`L2`/`L3`），未将 L1/L2 指标外推为未测详布 DRC、时序或最终 PPA；`EDA-PD-07` 冒烟统计显式保持 `is_live_server_result = false`。
2. **仅余 2 项跨板块协同收尾**：
   - 请高熙辰评审合入 `EasonGao0728/EDAgent` **PR #4**（分支 `feature/physical-design-kb`，CI 4/4 全绿）并签认 `EDA-PD-02` 5 项接口字段；
   - 与高熙辰、潘岩、万俊翔联合在 Tier-A/B 留出集（配置相同 LLM API 与预算）执行 `EDA-PD-07` 三组 × ≥3 次真实消融对照，通过 `ablation_runner.py --ingest-manifest ... --summary-out .\reports\live_ablation_summary_v1.json` 汇总终版 `LIVE_SERVER_VERIFIED` 报告。
