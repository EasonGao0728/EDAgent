# EDA-PD-07 留出集三组消融实验协议与统一指标口径规范 v1

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 版本：`v1.0`（2026-12-13 创建，2026-12-23 锁哈希刷新） ｜ 当前冻结哈希锚点：`e1f939b9776a`（历史初锁 `9a7534ae93cc` 对应 `PD-05`/`PD-06` 真机脚本完善前版本）

## 一、实验目标与核心研究假设

在严格按 RTL / 设计家族隔离的留出含宏基准集上，定量检验「专家知识库 + ModelSpec 约束规则 + 双层 Reflexion 闭环」对智能体决策效率与版图物理质量的真实贡献：

- **$H_1$（决策效率）**：在同大模型、同初始工具目录、同单次运行预算下，`G2` 达到首个合法且可布通配置所需的后端运行次数较 `G0` 下降 **$\ge 30\%$**；
- **$H_2$（同预算物理质量）**：在匹配预算与评价层级下，`G2` 相比 `G0` 的 `HPWL` 或 `DRC` 获得改善且合法率不下降（`legality_delta_pp >= 0`）；
- **$H_3$（工程四准则零妥协）**：`hard_constraint_relaxation_count == 0`、`holdout_leakage_count == 0`、`citation_traceability_rate == 1.0000`、`unsupported_metric` 与未测阶段指标严格维持 `null` 与原因说明。

---

## 二、两层留出集隔离与变体去重冻结规范

依据开发计划书「**按 RTL / 设计家族划分，同一芯片的尺寸或约束微扰变体不计作独立留出设计**」硬准则，同时结合 `EDA-PD-01`、`EDA-PD-03`、`EDA-PD-05` 历史真实使用记录（其中 BlackParrot 前端子系统 `bp_fe` 已被用于基线诊断与 `6` 条 KB 条目及 `2` 条早停校准样本），`holdout_freeze_manifest_v1.json` 强制实施**两层分层隔离**：

| 分层 | 包含设计（`base_design_id`） | RTL 家族 | 历史接触审计（PD-01~06） | 统计使用准则 |
| :--- | :--- | :--- | :---: | :--- |
| **Tier-A（严格未见 RTL 家族留出集）** | `ariane133`（132 宏）、`ariane136`（136 宏） | `ariane` | **0 条泄漏 / 0 次触达** | 作为主泛化结论的首要无偏依据 |
| **Tier-B（同族跨规模留出集）** | `bp_be`（10 宏）、`bp`（24 宏）、`bp_multi`（26 宏）、`bp_quad`（220 宏） | `blackparrot` | 未进入 PD-05 扫描与 PD-06 入库，但与开发集曾触达的 `bp_fe` 同属 BlackParrot 家族 | **必须单列分表报告**，禁止混入 Tier-A 宣称“跨 RTL 家族未见泛化” |

### 关键防泄漏与防膨胀铁律
1. **变体去重（Variant Deduplication）**：同一芯片的不同工艺变体（`*_nangate45`、`*_sky130`、`*_asap7`、`*_ics55`）及扩核/利用率微扰变体，在家族级汇总（`arm_summaries_family_dedup`）中先聚合到 `base_design_id`，再聚合到 `rtl_family`，防止样本量 $N$ 虚高。
2. **禁止回流（No Backflow）**：留出集结果禁止回流修改 `EDA-PD-03` 48 条基线知识库、`EDA-PD-04` 19 条 ModelSpec 规则、`EDA-PD-05` 早停阈值；`EDA-PD-06` `HostPromotionGate` 锁定全部 `36` 个留出集别名，`holdout_promoted_entries_count` 必须恒为 `0`。
3. **冻结哈希锁（`freeze_bundle_sha256`）**：`holdout_isolation.py` 对 `EDA-PD-01/03/04/05/06` 的 `9` 份基线文件实时计算 SHA-256 并锁入清单，运行统计前若检测到任何哈希漂移立即 `FreezeHashMismatchError` 熔断。

---

## 三、三组受控消融配置与锁定不变量

| 组别 | 知识库检索（PD-03） | ModelSpec 检查（PD-04） | 任务内短期复盘（PD-06） | 开发集长期 Overlay（PD-06） | 留出集写回 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`G0_no_kb`**（无知识库基线） | 关闭 | 启用（宿主底线几何检查） | 关闭 | 关闭 | **禁止** |
| **`G1_static_kb`**（静态知识库） | 启用（冻结 48 条只读） | 启用 | 关闭 | 关闭 | **禁止** |
| **`G2_static_kb_plus_dual_reflexion`**（静态库 + 双层 Reflexion） | 启用（冻结 48 条 + 开发集预沉淀 Overlay） | 启用（冲突诊断回传） | 启用（单任务 `scope` 隔离 + 不放松返工） | 启用（仅含开发集 `EDA-PD-05` 8 重门禁通过条目，运行前冻结） | **禁止** |

### 严格锁定不变量（由 `ablation_protocol.py` 代码级强校验）
- **同模型**：`model_id`、采样参数完全一致；
- **同工具**：`tool_catalog_sha256` 完全一致；
- **同预算**：`max_backend_runs = 12`、`max_wall_seconds = 5400.0`、`max_llm_calls = 60`、`cpu_threads = 4`、`memory_gb = 8.0`、`early_stop_policy` 完全一致；
- **同层级**：单次对比严格锁定单一 `evaluation_stage`（禁止 `L1` 与 `L3` 混算）；
- **配对重复**：每组每个留出设计独立重复 **`repeats >= 3`**，三组在相同 `(case_id, repeat_idx)` 上锁定相同 `random_seed`（`202703 + 100 * case_idx + repeat_idx`）。

---

## 四、统一指标口径与防作弊边界

1. **效率与合法率**：
   - `runs_to_legal_routable`：同时报告**成功子集统计**与**右删失惩罚统计**（在预算内未达标者记为 `max_backend_runs + 1` 并单列 `censored_count / censoring_rate`，防止幸存者偏差美化基线）；
   - `legal_pass_rate`、`routable_pass_rate`、`backend_runs_used`、`early_stop_saved_seconds`。
2. **物理质量（严格分层，禁止外推）**：
   - `hpwl_um`：必须按 `dbu_per_micron` 统一换算并锁定相同 `hpwl_definition`；
   - `drc_violations` / `wns_ns` / `tns_ns`：在 `L0_toy_geometry` 与 `L1_real_macro_legal` 层级**强制为 `null`** 并附 `unmeasured_reasons`，任何非空值直接判为伪造报错；在 `L3` 中严禁将 `acceptance["drc"]["passed"] == True`（表示 DRC 工具运行完成）误读为 `0` 违例，必须读取 `drc["violation_count"]`。
3. **成本与合规**：
   - `total_tokens`（仅采信真实 tokenizer 计数，`prompt_tokens + completion_tokens == total_tokens`；JSON 字符数单列 `context_json_chars`，绝不混算为 token）；
   - `wall_seconds = agent_llm_seconds + backend_eda_seconds`；
   - `citation_traceability_rate`、`hard_constraint_relaxation_count`、`unsupported_metric_refusals`。

---

## 五、统计检验与诚实报告规范

- **描述统计**：每组与每设计均输出 `n_present`、`n_missing`、`mean`、`std`、`median`、`min`、`max`、`iqr`；
- **配对显著性与效应量**：针对 `G1_vs_G0`、`G2_vs_G1`、`G2_vs_G0` 三组配对对比，采用**双侧配对符号翻转置换检验**（$n \le 14$ 精确枚举 $2^n$，$n > 14$ 固定种子 10,000 次抽样）、**固定种子（`20270305`）2,000 次配对 Bootstrap 95% 置信区间**、配对 Cohen's $d_z$、Cliff's $\delta$，以及跨 3 组比较的 **Holm-Bonferroni 校正 $p$ 值**；
- **双粒度并列报告**：同时输出 `case_level`（原始用例级）与 `rtl_family_dedup`（RTL 家族去重级），且分离 `Tier-A` 与 `Tier-B`；
- **真实性与来源标签**：离线冒烟数据强制标为 `SIMULATED_DRY_RUN_SMOKE_ONLY`（`is_live_server_result = false`），仅当服务器磁盘恢复 $\ge 20$ GB、完成 `EDA-PD-05` 36 组扫描入库及留出集资格化后接入真实 `EDAgent` 运行包，方可通过 `edagent_adapter.py` 与 `metrics_aggregator.py` 生成 `LIVE_SERVER_VERIFIED` 验收报告。
