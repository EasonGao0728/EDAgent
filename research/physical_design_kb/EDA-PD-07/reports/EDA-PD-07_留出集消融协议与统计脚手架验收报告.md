# EDA-PD-07 留出集隔离冻结、三组消融协议与统一统计脚手架验收报告

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 初版完成：2026-12-13 ｜ 最近审计刷新：2026-12-23 ｜ 当前冻结哈希：`e1f939b9776a`（初版历史记录 `9a7534ae93cc`） ｜ 模式：纯本地隔离冻结、协议、编排器与真机产物扩展审计验收（2026-12-23 `/home` 可用 `206 GB` 且 `PD-05`/`PD-06` 已收官；真实 LLM 三组对照待跨板块配置 API Key 与留出集输入）

## 一、执行背景与服务器红线核查事实

- 启动 `EDA-PD-07` 前，已于 `2026-12-13` 对办公室服务器（`ssh office`，账号 `lxq_intern`）执行只读检查：
  - `/home` 分区可用空间仅余 **`12G`**（总 `3666G`，已用 `100%`），仍低于 `< 20 GB` 禁跑红线；
  - `lxq_intern` 下仍有他人在跑的活跃 `python3 -> timeout -> bwrap -> ld-linux-x86-64`（已运行 `47:14`）作业。
- 依据项目红线与任务分支要求，严格执行**服务器 0 写入 / 0 启动 EDA**，纯本地交付 `research/physical_design_kb/EDA-PD-07\` 全套留出集隔离冻结清单、三组受控消融实验协议、统一指标统计脚手架、EDAgent 结果适配器及自动化单元测试。

---

## 二、真实磁盘基线隔离审计与冻结锁定（Live Verified）

通过 [holdout_isolation.py](../src/holdout_isolation.py) 对 `research/physical_design_kb/` 下 `EDA-PD-01` ~ `EDA-PD-06` 真实文件执行逐条扫描与密码学锁定，生成 [holdout_freeze_manifest_v1.json](../data/holdout_freeze_manifest_v1.json) 与 [isolation_audit_report_v1.json](./isolation_audit_report_v1.json)：

1. **9 份跨模块基线产物哈希锁**：锁定 `PD-01` Profile 汇总（`8207422b867e`）、`PD-03` 知识库（`27a3bb7bb03c`）及源注册/评测集、`PD-04` 规则目录（`d9ee00273c1e`）、`PD-05` 扫描矩阵（`637041469961`）与早停校准（`03d67d29bf8d`）、`PD-06` Overlay 与审计日志；2026-12-13 初版指纹为 `9a7534ae93cc...`，2026-12-23 现行冻结指纹为 **`e1f939b9776afd648742dbe2dd8c0d98522aadb623862267ab722d42322e87d9`**（详见最新 [isolation_audit_report_v1.json](./isolation_audit_report_v1.json)）。
2. **零泄漏审计结果（100% PASS）**：
   - `EDA-PD-03` 知识库 `48/48` 条目：留出集泄漏 = **`0`**；
   - `EDA-PD-05` 开发集扫描 `36/36` 组 & 早停标定 `5/5` 样本：留出集泄漏 = **`0`**；
   - `EDA-PD-06` 增量 Overlay `2/2` 条目：留出集泄漏 = **`0`**；联动 `HostPromotionGate` 传入全部 `36` 个留出集别名，`5/5` 渗透探针（`ariane133`、`ariane133_holdout`、`ariane136_sky130`、`bp_quad_holdout`、`bp_be`）均被 Gate 3 精确以 `holdout_case_promotion_blocked` 拦截。
3. **BlackParrot 家族交叉透明披露（Tier-A / Tier-B 分层）**：
   - 实时审计检出 `bp_fe` 在 `EDA-PD-03` 中关联 `6` 条条目（`KB-LIT-006`、`KB-HEU-004`、`KB-SUC-003`、`KB-FP-001`、`KB-FAIL-001`、`KB-FAIL-004`）及 `EDA-PD-05` 中 `2` 条标定记录；
   - 因此冻结清单将 `ariane` 家族（`ariane133`、`ariane136`）划为 **Tier-A（严格未见 RTL 家族留出集）**，将 `bp_be / bp_multi / bp / bp_quad` 划为 **Tier-B（同族跨规模留出集）**，并从统计汇总层强制分表列示、禁止混池。

---

## 三、三组消融协议与统计脚手架能力验收

- **协议与 Schema**：[EDA-PD-07_留出集三组消融实验协议_v1.md](../docs/EDA-PD-07_留出集三组消融实验协议_v1.md) 与 [ablation_protocol_v1.json](../data/ablation_protocol_v1.json) 严格锁定 `G0_no_kb` / `G1_static_kb` / `G2_static_kb_plus_dual_reflexion` 三组同模型、同工具、同预算（`max_backend_runs=12`, `max_wall_seconds=5400`, `max_llm_calls=60`, `cpu_threads=4`, `memory_gb=8`）、同评价层级、同配对种子与 `repeats >= 3`。
- **防作弊与可比性门禁（`ComparabilityViolationError`）**：代码级拒绝混合 `evaluation_stage`（如 `L1` 混 `L3`）、不同 `model_id` / `budget` / `tool_catalog_sha256`、`L0/L1` 伪造非空 `drc_violations` / 时序、`prompt+completion != total_tokens`、`random_seed` 错配或 `< 3` 次重复。
- **RTL 家族去重与配对检验**：[metrics_aggregator.py](../src/metrics_aggregator.py) 同步输出用例级（`case_level`）与家族去重级（`rtl_family_dedup`）双口径统计，包含右删失惩罚统计（防幸存者偏差）、双侧精确符号翻转置换检验、Bootstrap 95% CI、Cohen's $d_z$、Cliff's $\delta$ 与 Holm-Bonferroni 校正。
- **EDAgent 原生格式适配器**：[edagent_adapter.py](../src/edagent_adapter.py) 直接兼容 `EDAgent` `acceptance_v2`、`metrics.json` 与 `decision-context.mjs` `memory.json`，保留未测阶段 `null` 并区分 `drc.passed`（工具已运行）与 `drc.violation_count`。
- **单元测试结果**：[test_pd07_ablation_and_isolation.py](../tests/test_pd07_ablation_and_isolation.py) **10/10 测试全部 PASS**（在初版 9/9 基础上新增 `ablation_runner.py` 编排器与真机产物扩展审计验证；涵盖 live 隔离审计、哈希漂移检测、4 类隔离渗透阻断、7 类可比性违例阻断、RTL 家族去重验证、精确置换检验 & Holm 校正、冒烟分层验证、`EDAgent` 适配器 `L1/L3` 边界及 `L3` DRC 汇总）。

---

## 四、离线冒烟流水线验证结果（`SIMULATED_DRY_RUN_SMOKE_ONLY`）

> [!WARNING]
> 下表数据来自确定性合成冒烟夹具 [smoke_ablation_records_v1.json](../data/smoke_ablation_records_v1.json)（`is_live_server_result = false`），**仅用于端到端验证统计脚手架、右删失处理、家族去重与校验逻辑，不代表真实服务器或大模型实测性能**。

- **输入规模**：`45` 条冒烟记录（`5` 用例：`ariane133`、`ariane133_sky130`、`ariane136`、`bp_be`、`bp_quad` × `3` 组 × `3` 重复；`L1_real_macro_legal` 层级；`drc_violations = null`）。
- **变体去重验证**：`case_level` 计 `5` 个用例（`n_pairs = 15`），`rtl_family_dedup` 自动合并 `ariane133` + `ariane133_sky130` + `ariane136` 为 `ariane`，最终准确折叠为 **`2` 个独立 RTL 家族**（`n_pairs = 2`）。
- **分组冒烟指标摘要（[smoke_ablation_summary_v1.json](./smoke_ablation_summary_v1.json)）**：
  - `G0_no_kb`：删失惩罚运行数 `10.1333`（范围 `9.0`–`13.0`，含 `1` 次右删失未达标）、合法率 `0.9333`、HPWL `175,077.25 um`、Tokens `23,640`、耗时 `508.00 s`；
  - `G1_static_kb`：运行数 `6.3333`（`6.0`–`7.0`）、合法率 `1.0000`、HPWL `157,792.23 um`、Tokens `26,240`、耗时 `345.75 s`；
  - `G2_static_kb_plus_dual_reflexion`：运行数 `4.3333`（`4.0`–`5.0`）、合法率 `1.0000`、HPWL `149,492.77 um`、Tokens `27,940`、耗时 `256.75 s`；
  - 脚手架里程碑输出状态：`SMOKE_PIPELINE_VERIFIED_PENDING_LIVE_SERVER_RUNS`（`hard_constraint_relaxations = 0`，`holdout_leakage_count = 0`，`citation_traceability_rate = 1.0`）。

---

## 五、后续服务器解锁后的实测接入路径

1. 管理员清理 `/home >= 20 GB` 且 `lxq_intern` 空闲后，先收官 `EDA-PD-01 E4-L2` 与 `EDA-PD-05` 开发集 `36` 组实测扫描并经 `EDA-PD-06` 门禁沉淀开发集 Overlay（注意：**在留出集启动前锁定新 Overlay SHA-256 并重跑 `holdout_isolation.py` 冻结清单**）。
2. 协同高熙辰（智能体）与潘岩/万俊翔（算法/测评）在 `Tier-A` 与 `Tier-B` 留出集上执行 `G0 / G1 / G2` × `>= 3` 次重复配对运行，并通过 `edagent_adapter.py` 导出实测 JSON。
3. 运行 `py -3 .\src\metrics_aggregator.py --input <live_records.json> --output .\reports\live_ablation_summary_v1.json` 生成真实 `LIVE_SERVER_VERIFIED` 消融验收报告，并如实报告 `L1/L2/L3` 各层实际通过情况。
