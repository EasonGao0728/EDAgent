# EDA-PD-07 验收记录（可直接贴入飞书任务页）

- **任务编号**：`EDA-PD-07`（留出集隔离冻结、三组消融实验协议与统一指标统计脚手架）
- **负责人**：汤彬武（4. 物理设计与知识库）
- **计划截止**：`2027-03-05` ｜ **更新日期**：`2026-12-23`（协议、冻结锁、真机产物扩展隔离审计、54 集执行计划与 `ablation_runner.py` 编排器 100% 完成；真实 LLM 三组对照待跨板块联调）
- **工作区路径**：`D:\YT\SRTP-EDA\EDA-PD-07\`

## 一、交付物清单

1. **隔离冻结与协议规范**：`docs/EDA-PD-07_留出集三组消融实验协议_v1.md`、`data/holdout_freeze_manifest_v1.json`（`freeze_bundle_sha256 = 0a7f03e0469b...`）、`data/ablation_protocol_v1.json`、`data/ablation_execution_plan_v1.json`（54 集配对种子计划）、`schemas/*.schema.json`（4 套）
2. **审计、统计、适配与编排**：`src/{schema_check,holdout_isolation,ablation_protocol,edagent_adapter,metrics_aggregator,ablation_runner}.py`、`scripts/run_all.py`
3. **测试与报告**：`tests/test_pd07_ablation_and_isolation.py`（10/10 PASS）、`reports/isolation_audit_report_v1.json`、`reports/smoke_ablation_summary_v1.json`（标明 `SIMULATED_DRY_RUN_SMOKE_ONLY`）、`reports/EDA-PD-07_留出集消融协议与统计脚手架验收报告.md`、`reports/SHA256SUMS.txt`

## 二、核心验收指标达成情况

| 验收项 | 指标要求 | 实测结果 | 结论 |
| :--- | :---: | :--- | :---: |
| 留出集按家族隔离与变体去重 | 禁止泄漏、禁止 PDK/尺寸变体虚增 $N$ | 实时审计 `PD-03`(48 条)/`PD-05`(矩阵 36+标定 5+真机扫描 36+真机标定 36)/`PD-06`(Demo 2+真机 Overlay 36 条) 留出集泄漏 = **0**；`5/5` 留出探针被 Gate 3 拦截；透明分离 **Tier-A(`ariane`)** 与 **Tier-B(`blackparrot`)** 并实现 RTL 家族去重折叠 | **PASS** |
| 基线防漂移与反回流锁定 | 锁定知识库/规则/早停哈希 | 锁定 `PD-01/03/04/05/06` 9 份基线文件 SHA-256（`0a7f03e0469b`），漂移篡改与回流写回均抛出异常熔断 | **PASS** |
| 三组受控不变量与防作弊门禁 | 同模型/工具/预算/层级、$\ge 3$ 次重复 | 7 类违规（跨阶段混算、模型/预算不一致、L1 伪造 DRC、Token 账目错配、种子错配、重复 $< 3$）全部拦截报错 | **PASS** |
| 统一统计、适配器与编排器 | 描述统计+配对检验+原生对接 | 精确配对符号翻转置换检验 + Bootstrap 95% CI + Holm-Bonferroni + 右删失惩罚 + `EDAgent` `acceptance_v2` 适配器 + `ablation_runner.py` 54 集计划，**10/10 单测 PASS**；45 条冒烟数据链路验证通过 | **PASS（脚手架）** |
| 真实服务器三组对照实测 | 在留出设计完成 $\ge 3$ 次真实运行 | 磁盘与账号阻塞已解除（`2026-12-23` `/home` `208+ GB`, `PD-05` 36/36 完成）；当前 `office` 服务端无 LLM API Key 环境变量且 `ariane133`/`ariane136`/`bp_quad` 缺 `import.def`，待跨板块协同配置 LLM 与目标留出用例后以 `ablation_runner.py --ingest-manifest` 汇总 | **待跨板块 LLM 联调** |
