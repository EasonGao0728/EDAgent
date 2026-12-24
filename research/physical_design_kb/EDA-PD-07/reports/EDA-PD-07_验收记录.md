# EDA-PD-07 验收记录（可直接贴入飞书任务页）

- **任务编号**：`EDA-PD-07`（留出集隔离冻结、三组消融实验协议与统一指标统计脚手架）
- **负责人**：汤彬武（4. 物理设计与知识库）
- **计划截止**：`2027-03-05` ｜ **更新日期**：`2026-12-24`（协议、冻结锁、真机扩展审计、闭环驱动与 **`20/20` 零 LLM 真机留出集规则对照 & `ES-03b` 跨族验证**全部完成；三组 LLM 消融待免个人登录公共模型接口到位）
- **工作区路径**：`research/physical_design_kb/EDA-PD-07/`

## 一、交付物清单

1. **隔离冻结与协议规范**：`docs/EDA-PD-07_留出集三组消融实验协议_v1.md`、`data/holdout_freeze_manifest_v1.json`（`freeze_bundle_sha256 = e1f939b9776a...`）、`data/ablation_protocol_v1.json`、`data/ablation_execution_plan_v1.json`（54 集配对种子计划）、`schemas/*.schema.json`（4 套）
2. **审计、统计、适配、真机执行与闭环驱动**：`src/{schema_check,holdout_isolation,ablation_protocol,edagent_adapter,metrics_aggregator,ablation_runner,holdout_remote_worker,live_ablation_driver,deterministic_holdout_ablation,sync_detached_holdout}.py`、`scripts/{run_all.py,open_aieda_login.cmd,start_live_ablation_45.ps1}`
3. **测试与报告**：`tests/{test_pd07_ablation_and_isolation,test_live_ablation_driver,test_deterministic_holdout_ablation}.py`（**19/19 PASS**）、`reports/holdout_preflight_live_2026-12-24.json`、`reports/live_deterministic_holdout_v1.json`、`reports/EDA-PD-07_零LLM真机留出集对照与ES03b泛化验证报告.md`、`reports/isolation_audit_report_v1.json`、`reports/smoke_ablation_summary_v1.json`（标明 `SIMULATED_DRY_RUN_SMOKE_ONLY`）、`reports/EDA-PD-07_留出集消融协议与统计脚手架验收报告.md`、`reports/SHA256SUMS.txt`（31 项）

## 二、核心验收指标达成情况

| 验收项 | 指标要求 | 实测结果 | 结论 |
| :--- | :---: | :--- | :---: |
| 留出集按家族隔离与变体去重 | 禁止泄漏、禁止 PDK/尺寸变体虚增 $N$ | 实时审计 `PD-03`(48 条)/`PD-05`(矩阵 36+标定 5+真机扫描 36+真机标定 36)/`PD-06`(Demo 2+真机 Overlay 36 条) 留出集泄漏 = **0**；`5/5` 留出探针被 Gate 3 拦截；透明分离 **Tier-A(`ariane`)** 与 **Tier-B(`blackparrot`)** 并实现 RTL 家族去重折叠 | **PASS** |
| 基线防漂移与反回流锁定 | 锁定知识库/规则/早停哈希 | 锁定 `PD-01/03/04/05/06` 9 份基线文件 SHA-256（`e1f939b9776a`），漂移篡改与回流写回均抛出异常熔断 | **PASS** |
| 三组受控不变量与防作弊门禁 | 同模型/工具/预算/层级、$\ge 3$ 次重复 | 7 类违规（跨阶段混算、模型/预算不一致、L1 伪造 DRC、Token 账目错配、种子错配、重复 $< 3$）全部拦截报错 | **PASS** |
| 统一统计、适配器与闭环驱动 | 描述统计+配对检验+原生对接 | 精确配对符号翻转置换检验 + Bootstrap 95% CI + Holm-Bonferroni + 右删失惩罚 + `EDAgent` `acceptance_v2` 适配器 + `ablation_runner.py` 54 集计划 + `live_ablation_driver.py`（`mp_*` 协议 + `--resume` + 回环 HTTP），**19/19 单测 PASS** | **PASS（脚手架与驱动）** |
| 零 LLM 真机留出集规则对照（`2026-12-24` 完成） | 真机 `bwrap iEDA` 跨族实测 | 5/6 就绪用例（Tier-A `ariane133`/`ariane136` + Tier-B `bp_be`/`bp_multi`/`bp`）× 4 开发集冻结策略 = **`20/20` 完成**（`LIVE_SERVER_DETERMINISTIC_NO_LLM`）：`D0=3/5 (60%)` vs **`D1/D2/D3=5/5 (100%)`**，`18/18` `iPL` 零违例，`ES-03b` **`18/18` 零误停（`FSR=0.0000`）**；`O(N)` 宏冻结实现 **`6.94×` 提速**，远端仅占 `21 MB`、`0` 残留 `.def` | **PASS（零 LLM）** |
| 真实 LLM 三组对照实测（`G0/G1/G2`） | 同模型在留出设计完成 $\ge 3$ 次运行 | 本机与 `office` 均无免个人登录公共 LLM 接口（用户明确不使用个人登录），`reports/live_ablation_summary_v1.json` 诚实保持未写入，不伪造 token；待团队共享 API 到位后直接运行 `live_ablation_driver.py` | **诚实待机** |
