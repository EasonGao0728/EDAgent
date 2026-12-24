# EDA-PD-02 接口约定 v1：知识条目、检索 API 与 ModelSpec 模板规范

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 版本：`v1.0`（2026-12-12）
> 对接对象：1. 智能体板块（高熙辰：上下文管理 / Dispatcher / Tool Maker / Semantic Evolution）、2. 布局算法板块、3. 测评板块
> 配套机器校验文件：`schemas/*.schema.json`、`src/pd02_contracts.py`、`examples/*.json`、`tests/test_pd02_contracts.py`

---

## 一、设计目标与四项铁律

本接口约定冻结了「4. 物理设计与知识库」向全组其他三个板块供给数据与约束的统一契约，严格贯彻以下四条红线，并保证对 `EDAgent` 现有源码**向后兼容、零破坏**：

1. **01 可追溯**：每条知识条目与每次检索命中必须携带 `source_ref`、`section_or_page`、`content_version` 及审核记录；来自真实运行的经验必须绑定 `state_id` 与 64 位证据文件 SHA-256。
2. **02 可拒答**：超出知识库覆盖范围的查询必须返回 `status = "no_match"` 与空 `hits`；后端版本不兼容必须返回 `status = "incompatible_version"`；请求当前评价层不支持的指标必须返回 `unsupported_metric`。
3. **03 不越界**：所有知识条目强制锁定 `authority = "reference_data_only"`，永远只是决策参考，绝不允许覆盖宿主契约、权限边界或实时设计状态；约束冲突时遵循 `conflict_policy = "report_and_abort_never_relax_hard_constraints"`。
4. **04 可沉淀（证据门控）**：`dsh/decision-context.mjs` 的任务内短期复盘（`validation = "unverified"`）禁止直接进入长期知识库；只有 `verification.status` 为 `reviewed`（文献/文档/API/专家规则）或 `verified_from_run` 且 `host_verified = true`（成功案例/失败复盘）的条目方可准入。

---

## 二、与 EDAgent 现有源码的逐项对齐

| 现有源码文件 | 现有字段 / 机制 | 本接口约定 v1 如何无缝衔接 |
| :--- | :--- | :--- |
| `dsh/context-manager.mjs` (L84–88) | 压缩历史上下文时读取检索结果的 `query`、`status`、`evidence_ref` 以及 `hits[].{chunk_id, source_ref, section_or_page, text.slice(0,240)}` | `RetrievalResponse` 与 `RetrievalHit` **100% 保留上述字段名**；并约束 `content.summary <= 240` 字符，确保上下文压缩截断后仍完整保留核心结论 |
| `macro_agent/knowledge.py` (L7–39) | 当前仅按 14 行纯文本切块、`case_id` 硬匹配并返回 `matched / no_match / incompatible_version` | 保留同一状态枚举与 `excluded` 诊断结构，升级为「结构化元数据过滤（PDK / stage / macro_scale / backend_version）+ 领域双语别名 + 评分阈值」 |
| `dsh/tool-library.mjs` (L12–39) | 工具卡使用 9 个标准阶段标签：`input / floorplan / placement / clock / routing / optimization / verification / diagnosis / evolution` | 知识条目 `applicability.stages` 与检索过滤 `filters.stage` **1:1 复用完全相同的 9 个阶段枚举**，供高熙辰 `Dispatcher` 联合检索工具卡与专家知识 |
| `dsh/decision-context.mjs` (L50–59) | 现有 `reflect()` 仅做任务内短期复盘（`validation: 'unverified'`、`promotion: 'none'`） | 为寒假 `EDA-PD-06`（双层 Reflexion 长期沉淀）预留 `verification.{status, host_verified, state_id, evidence_refs, metrics_snapshot}` 门禁字段，明确短期→长期晋升门槛 |
| `macro_agent/algorithm_agent.py` (L20–26, L77–84) | 当前冻结 7 项 toy 硬约束与 `SPEC_SCHEMA`（仅支持 `weighted_macro_center_hpwl`） | `pd02-modelspec-v1` 完整包含原有 7 项硬约束并扩展 7 项真实物理约束（halo/通道/靠边/宏占比/利用率/长宽比/引脚避障）；`to_legacy_algorithm_agent_spec()` 可无损降级对接现有 `algorithm_agent.py` |

---

## 三、接口一：专家知识条目 Schema（`pd02-knowledge-entry-v1`）

完整 JSON Schema 见 [knowledge_entry.schema.json](../schemas/knowledge_entry.schema.json)。

### 3.1 核心字段与约束
- **标识与分类**：`entry_id`（`^KB-[A-Z]{2,6}-[0-9]{3,5}$`）、`source_type`（6 类：`literature` / `backend_doc` / `project_api` / `expert_heuristic` / `success_case` / `failure_postmortem`）、`polarity`（`positive` / `negative` / `neutral_reference`）、`authority`（恒为 `"reference_data_only"`）。
- **来源追溯 (`source`)**：`source_ref`、`section_or_page`、`content_version`（文件 SHA-256 / Git commit / 论文年份）、可选 `citation`。
- **适用范围 (`applicability`)**：`pdks`、`stages`、`backend_versions`（仅与后端无关的通用理论可用 `["*"]`）、`case_ids`、`macro_scale.{min_macros, max_macros}`、`evaluation_levels`（`L0`–`L3`）。
- **内容 (`content`)**：`summary`（≤240 字符）、`recommendation`、`rationale`、`parameter_hints`、`related_rule_ids`（关联 `MS-*` 约束规则）、`limitations`（必填）。
- **证据门禁 (`verification`)**：
  - 静态知识（`literature / backend_doc / project_api / expert_heuristic`）：准入要求 `status = "reviewed"` + `reviewed_at` + `reviewed_by`。
  - 运行衍生知识（`success_case / failure_postmortem`）：准入**强制要求** `status = "verified_from_run"`、`host_verified = true`、`state_id` 非空且至少 1 条带 64 位 SHA-256 的 `evidence_refs`；未测指标在 `metrics_snapshot` 中必须显式记 `null`。

---

## 四、接口二：知识检索 API（`pd02-retrieval-request-v1` / `pd02-retrieval-response-v1`）

完整 JSON Schema 见 [retrieval_api.schema.json](../schemas/retrieval_api.schema.json)。

### 4.1 过滤与拒答流水线（确定性顺序）
1. **入库门禁过滤**：剔除一切 `unverified / rejected / retired` 条目（`excluded.reason = "unverified_entry_blocked"`）；
2. **元数据硬过滤**：依次检查 `pdk`、`stage`、`case_id`、`macro_count`；
3. **版本硬过滤**：检查请求 `backend_version` 是否在条目 `applicable_backend_versions` 中（或 `"*"`）；若所有元数据匹配的条目均因版本被拦截，返回 **`status = "incompatible_version"`** 与空 `hits`；
4. **双语别名扩展 + 关键词打分**：命中得分 `< min_score`（默认 `0.2`）的条目被过滤；若无任何条目达标，返回 **`status = "no_match"`** 与空 `hits`，绝不强行凑数返回无关条目。

---

## 五、接口三：版图规划 `ModelSpec` 模板（`pd02-modelspec-v1`）

完整 JSON Schema 见 [model_spec_template.schema.json](../schemas/model_spec_template.schema.json)。

### 5.1 评价层级与指标支持矩阵（Fail-Closed）

| 评价层级 (`evaluation_stage`) | 允许的 `primary_metric` / `secondary_terms` | 单位要求 |
| :--- | :--- | :--- |
| `L0_toy_geometry` | `weighted_macro_center_hpwl`、`mean_boundary_distance_um`、`boundary_coverage_ratio` | `grid_unit` / `um` |
| `L1_real_macro_legal` | `weighted_macro_center_hpwl`、`pin_based_hpwl_um`、`mean_boundary_distance_um`、`boundary_coverage_ratio` | 必须提供正整数 `dbu_per_micron` |
| `L2_std_placement_proxy` | `pin_based_hpwl_um`、`mean_boundary_distance_um`、`boundary_coverage_ratio` | 必须提供正整数 `dbu_per_micron` |
| `L3_full_backend` | `pin_based_hpwl_um`、`mean_boundary_distance_um`、`boundary_coverage_ratio` | 必须提供正整数 `dbu_per_micron` |

*请求矩阵之外的任何指标（例如在 `L0` 请求 `pin_based_hpwl_um`，或请求未接入的 `routed_tns_ps`）一律触发 `ContractError("unsupported_metric: ...")`。*

### 5.2 硬约束集合（14 类，涵盖原 7 类 + 7 类版图规划扩展）
- **原 `algorithm_agent.py` 7 类**：`core_boundary`、`grid`、`fixed_macros`、`non_overlap`、`min_spacing`、`blockages`、`target_scope`；
- **版图规划物理扩展 7 类（将在 `EDA-PD-04` 交付独立检查器）**：`macro_halo`、`channel_width`、`boundary_affinity_ratio`、`macro_area_ratio_cap`、`core_utilization_range`、`aspect_ratio_target`、`pin_access_keepout`。

### 5.3 多目标组合与冲突防线
- `movable_macro_ids` 与 `fixed_macro_ids` 必须互不相交，否则直接报错拒绝；
- `combination_mode = "weighted_normalized"` 时，每个次级目标必须同时显式指定 `weight` 与 `normalization_ref`，从接口层杜绝不同量纲直接相加；
- `conflict_policy` 锁定为 `"report_and_abort_never_relax_hard_constraints"`。

---

## 六、跨板块协作字段约定（给布局算法与测评板块）

- **给布局算法板块**：从 `ModelSpec.hard_constraints` 读取全部硬约束参数与单位；若算法在某设计上产生合法新最优解或明确失败边界，回传 `{case_id, state_id, metrics_snapshot, evidence_refs}` 即可按 `pd02-knowledge-entry-v1` 经宿主复核后沉淀入长期库。
- **给测评板块**：统一评价器按 `evaluation_stage` 与 `units.dbu_per_micron` 独立重算 `ModelSpec` 指标，并核验检索评测集（`EDA-PD-03`）中的 `Recall@3`、`no_match` 正确率与版本拦截率。
