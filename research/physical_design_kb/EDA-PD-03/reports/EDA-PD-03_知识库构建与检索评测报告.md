# EDA-PD-03 专家知识库 v1 构建与检索评测报告

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 完成日期：2026-12-13 ｜ 状态：**任务级验收全部达标**
> 工作区：`D:\YT\SRTP-EDA\EDA-PD-03\` ｜ 依赖：Python 3.10+ 标准库（零第三方依赖，服务器零写入）

---

## 一、任务目标与验收口径

按照《物理设计与知识库开发计划书》（`EDA-PD-03` 节点，原定 `2027-01-05` 截止）与 `EDA-PD-02` 接口约定 v1，本任务交付**可追溯、可拒答、不越界、可沉淀**的首批专家知识库资产与升级版确定性检索引擎，并满足全部硬性验收指标：

1. **知识库规模与复核**：首批入库 **≥ 40 条**已复核专家知识条目，覆盖 6 类知识来源与 `dsh/tool-library.mjs` 全部 9 个工具阶段，严格通过 `pd02-knowledge-entry-v1` 强校验与证据门禁；
2. **评测集与指标门槛**：在独立标注的 **≥ 60 条**评测集（≥40 条范围内 + ≥20 条越界/版本错配）上，要求 `Recall@3 ≥ 0.85`、越界 `no_match` 正确率 `≥ 0.95`、版本不兼容拦截率 `100%`、命中引用可回溯率 `100%`；
3. **工程零破坏对接**：100% 兼容 `dsh/context-manager.mjs`（L84–88 240 字符压缩投影）与 `macro_agent/knowledge.py`（版本校验与回执落盘协议）。

---

## 二、首批专家知识库 v1 构建与结构分布（48 条）

由可复现脚本 [build_kb_v1.py](../scripts/build_kb_v1.py) 实时读取本地 `EDAgent` 源码/知识文档、V4 设计方案及 `EDA-PD-01` 服务器实测回执哈希构建 [knowledge_base_v1.json](../data/knowledge_base_v1.json)（48 条活跃条目）与 [source_registry.json](../data/source_registry.json)（43 处唯一来源锚点）。

### 2.1 六类来源与极性分布

| 知识来源 (`source_type`) | 条目数 | 极性分布 (`positive / neutral / negative`) | 版本绑定策略 | 证据门禁状态 |
| :--- | ---: | :---: | :--- | :--- |
| `literature`（权威文献与教材） | **8** | 3 / 4 / 1 | `["*"]`（后端无关理论） | `reviewed` + 完整 DOI/ISBN/arXiv 引文 |
| `expert_heuristic`（专家启发式与形式化规则） | **8** | 4 / 1 / 3 | `["*"]`（通用物理规则） | `reviewed` + 关联 `MS-*` 规则 + 文档快照 SHA-256 |
| `backend_doc`（iEDA / OpenROAD 后端文档） | **8** | 2 / 5 / 1 | 显式 `backend_versions`（禁止 `*`） | `reviewed` + 本地文档实时 LF-SHA-256 |
| `project_api`（EDAgent 核心 API 与宿主门禁） | **10** | 5 / 5 / 0 | 显式 `backend_versions`（禁止 `*`） | `reviewed` + 源码路径/行号/实时 LF-SHA-256 |
| `success_case`（宿主实测成功基线） | **7** | 5 / 2 / 0 | 显式 `backend_versions`（禁止 `*`） | `verified_from_run` + `host_verified=true` + `state_id` + 64位回执 SHA-256 |
| `failure_postmortem`（实测失败复盘与负样本） | **7** | 0 / 0 / 7 | 显式 `backend_versions`（禁止 `*`） | `verified_from_run` + `host_verified=true` + `state_id` + 64位回执 SHA-256 |
| **合计** | **48** | **20 / 16 / 12** | **无越权通配符泄漏** | **48/48 通过 `pd02` + `pd03` 双重强校验** |

### 2.2 工具阶段、工艺与评价层级覆盖

- **9 个标准阶段全覆盖**（1:1 同步 `dsh/tool-library.mjs`）：`input` (11)、`floorplan` (22)、`placement` (22)、`clock` (8)、`routing` (13)、`optimization` (8)、`verification` (28)、`diagnosis` (23)、`evolution` (8)。
- **PDK 覆盖**：`nangate45` (28)、`sky130` (21)、`pdk_agnostic` (18)、`asap7` (6)、`ics55` (1，明确记录 7 案例缺库边界)。
- **评价层级覆盖**：`L0_toy_geometry` (10)、`L1_real_macro_legal` (32)、`L2_std_placement_proxy` (32)、`L3_full_backend` (36)。
- **上下文压缩无损保障**：全部 48 条知识 `content.summary` 最大长度 **209 字符**（严控 ≤ 240 字符），确保 `dsh/context-manager.mjs` 压缩截断时核心结论与数值不丢尾。
- **100% 来源可回溯核验**：[kb_validator.py](../src/kb_validator.py) 实测核验 48/48 条目（100%），其中 31 项本地仓库/文档引用实时重算 LF-SHA-256 **31/31 零漂移**，10 项服务器证据路径与 `EDA-PD-01` `stage_matrix.json` 64 位回执哈希完全一致，7 项学术文献均附完整权威引文与 DOI/ISBN/arXiv 版本标识。

---

## 三、检索引擎升级机理（`EDA-PD-03` vs `EDA-PD-02`）

在 `EDA-PD-02` 的极简契约原型基础上，[pd03_retriever.py](../src/pd03_retriever.py) 完成了四项原则性升级（纯 Python 标准库实现，完全确定性、可审计、不依赖向量库黑盒）：

1. **全量 7 维元数据硬过滤 + 入库门禁**：补齐 `pd02-retrieval-request-v1` 全部 7 维硬过滤（`pdk`、`stage`、`case_id`/`include_cross_case`、`macro_count`、`source_types`、`polarity`、`evaluation_level`），并强制过滤未复核/拒绝/退役/越权草稿（`unverified_entry_blocked`）。
2. **Fail-Closed 版本不兼容拦截与影子相关度诊断**：
   - 发现 `EDA-PD-02` 原型存在严重架构漏洞：当 `include_cross_case=true` 且知识库同时包含 `backend_versions=["*"]` 的通用文献条目时，用过期/不兼容后端版本查询后端专有知识会导致 `scope_eligible_count > 0`，从而错误降级为 `no_match` 甚至泄漏通用文献命中（如实测 `Q-VER-05` 泄漏 3 条无关文献）。
   - `EDA-PD-03` 对被版本拦截的条目计算只读影子得分（绝不加入 `hits`）；一旦不存在显式版本兼容命中且被版本拦截的后端条目显著优于任意 `["*"]` 通用条目（或所有范围内条目均被版本拦截），立即以 `status="incompatible_version"` 与空 `hits` 失败关闭拦截，将版本拦截率从 **10.0%** 提升至 **100.0%**。
3. **双语物理设计概念组归一化分词**：基于 [bilingual_aliases.json](../data/bilingual_aliases.json) 130+ 组中英映射，对中文领域短语执行最长优先匹配并打包为双语等价概念组（如 `{"宏占比", "macro_area_ratio"}`），同时规范化英文 API 符号（如 `pin_metrics.measure`）与连字符专业短语（如 `integer-DBU`、`pin-based`），消除旧版中文字元 bigram 稀释问题。
4. **字段加权 BM25 + IDF 查询概念覆盖率门控**：
   - 字段权重分级：`entry_id / case_ids / related_rule_ids / tags / aliases` (3.0) > `title` (2.5) > `summary` (1.7) > `preconditions` (1.4) > 正文与来源 (0.9–1.1)。
   - 未登录领域词（OOV，如 `TSV`、`EUV`、`OPC`、`共质心`、`Innovus`、`Vivado`、`HSPICE`）在查询覆盖率分母中自动赋予最大 OOV-IDF 权重，因此即便越界查询恰好夹带 1–2 个泛词（如“布线”“签核”“规则”），其 `idf_coverage` 仍远低于门控阈值，**即便撤除全部元数据过滤也能 100% 稳定拒答为 `no_match`**。

---

## 四、76 题独立评测与基线消融结果

在 [benchmark_v1.json](../eval/benchmark_v1.json)（76 条查询：**51 条范围内**覆盖全部 48/48 活跃条目，含 4 条纯英文/口语化跨语言改写；**15 条越界**含近邻工艺/规模陷阱；**10 条版本错配**）上，固定同一 48 条知识库开展 `EDA-PD-02` vs `EDA-PD-03` 控制变量消融，完整原始结果见 [eval_results_v1.json](../eval/eval_results_v1.json)：

| 评测指标 | 验收门槛 | `EDA-PD-02` 朴素基线 | **`EDA-PD-03` 升级检索 v1** | 对比增益 |
| :--- | :---: | :---: | :---: | :---: |
| **Recall@3（51 题范围内）** | ≥ 0.85 | 0.9216 (47/51) | **1.0000 (51/51)** | **+7.84 pp** |
| **Hit@1（首位命中率）** | — | 0.9216 (47/51) | **1.0000 (51/51)** | **+7.84 pp** |
| **Full-Recall@3（全标准答案召回）** | — | 0.9216 (47/51) | **0.9608 (49/51)** | **+3.92 pp** |
| **MRR@3（平均倒数排名）** | — | 0.9216 | **1.0000** | **+0.0784** |
| **跨语言/口语改写子集（4 题）** | — | 0.2500 (1/4) | **1.0000 (4/4)** | **+75.0 pp** |
| **越界 `no_match` 正确率（15 题）** | ≥ 0.95 | 1.0000 (15/15) | **1.0000 (15/15)** | 0 误召回 |
| **零过滤纯越界压力测试（11 题）** | — | — | **1.0000 (11/11)** | 0 泄漏 |
| **版本不兼容拦截率（10 题）** | **100%** | **0.1000 (1/10)** | **1.0000 (10/10)** | **+90.0 pp** |
| **命中引用可回溯率** | **100%** | 1.0000 (58/58) | **1.0000 (84/84)** | 100% 可回溯 |
| **未复核/越权草稿门禁阻断率** | **100%** | — | **1.0000 (5/5)** | 0 泄漏 |

### 4.1 边界与细节诚实分析

1. **多标准答案召回细节（Full-Recall@3 = 0.9608）**：51 道范围内查询中有 3 道标注了双标准答案（`Q-IN-13`、`Q-IN-38`、`Q-IN-44`）。其中 `Q-IN-38` 同时召回双金标（`KB-SUC-003` + `KB-FP-001`）；`Q-IN-13` 与 `Q-IN-44` 均在首位精准命中主标准答案（`KB-HEU-004`、`KB-FAIL-003`），另一条次关联条目因得分略低于高覆盖门控而被过滤，属于“宁缺毋滥”高精准拒答策略的预期权衡，不影响 `Recall@3 = 1.0000` 与 `Hit@1 = 1.0000`。
2. **知识库覆盖范围边界**：当前 48 条为期末前 v1 基线，聚焦 `Sky130`、`Nangate45`、`OpenROAD Hier-RTLMP`、通用版图规划理论与 `EDAgent` 工程接口；尚未纳入 `ASAP7` / `ICS55` 实测数据与 `EDA-PD-05` 参数扫描实证条目，后续将在寒假与中期前扩充至 **≥ 120 条**。
3. **评测集独立性说明**：当前 76 条评测集由本板块独立构建并开源自检，后续将交付测评板块补充盲测/留出查询复核，进一步检验跨表述泛化能力。

---

## 五、与智能体及测评板块对接说明

- **给智能体板块（高熙辰）**：
  - `Dispatcher` 可直接实例化 `PD03Retriever(entries)` 并调用 `.retrieve(request)`，返回严格满足 `pd02-retrieval-response-v1` 的 JSON；
  - `dsh/context-manager.mjs` 压缩接口已通过 `project_for_context_manager()` 100% 单元测试验证；
  - 现有 `macro_agent/knowledge.py` 调用方可直接使用 `retrieve_legacy_compatible(retriever, folder, state, query, version)` 无缝替换，完整保留版本冲突拦截与 `<folder>/retrieval/<hash>.json` 回执落盘。
- **给测评板块**：
  - 可运行 `py -3 .\scripts\run_all.py` 一键复算全部 48 条知识库哈希审计、76 题评测指标、PD-02 消融结果及 9 项单元测试，并核对 [SHA256SUMS.txt](SHA256SUMS.txt)。
