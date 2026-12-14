# EDA-PD-07：留出集隔离冻结、三组消融实验协议与统一指标统计脚手架

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 计划截止：`2027-03-05` ｜ 当前状态：纯本地协议、隔离冻结、统一统计与单测已 100% 就绪（服务器真实三组运行待 `/home` 磁盘恢复 ≥20 GB 并完成 `EDA-PD-05` 与留出集资格化后注入）

## 目录结构
- `docs/EDA-PD-07_留出集三组消融实验协议_v1.md`：留出集两层分层隔离准则、三组受控消融变量、统一指标口径、配对统计检验与诚实报告规范
- `schemas/`：4 套 Draft 2020-12 JSON Schema（冻结清单、消融协议、单次运行记录、消融汇总报告）
- `data/holdout_freeze_manifest_v1.json`：对 `EDA-PD-01` ~ `EDA-PD-06` 现存基线产物实算 SHA-256 并锁定的留出集隔离冻结清单（`freeze_bundle_sha256`）
- `data/ablation_protocol_v1.json`：机器可读的三组消融实验锁定协议
- `data/smoke_ablation_records_v1.json`：显式标注 `SIMULATED_DRY_RUN_SMOKE_ONLY` 的端到端冒烟验证数据集（45 条记录，仅用于脚手架与统计链路自检）
- `src/`：`schema_check.py`、`holdout_isolation.py`、`ablation_protocol.py`、`edagent_adapter.py`、`metrics_aggregator.py`
- `tests/test_pd07_ablation_and_isolation.py`：隔离防泄漏、反漂移哈希校验、反作弊可比性门禁、RTL 家族去重、统计检验与适配器单测
- `reports/`：隔离审计报告、冒烟统计汇总、验收报告、飞书验收记录与 `SHA256SUMS.txt`

## 一键复现与真实数据接入
```powershell
cd D:\YT\SRTP-EDA\EDA-PD-07
py -3 .\scripts\run_all.py
```

真实三组实验产出收集后，可直接调用统计脚手架产出 `LIVE_SERVER_VERIFIED` 汇总报告：
```powershell
py -3 .\src\metrics_aggregator.py --input <live_records.json> --output .\reports\live_ablation_summary_v1.json
```
