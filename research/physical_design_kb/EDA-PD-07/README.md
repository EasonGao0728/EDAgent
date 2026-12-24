# EDA-PD-07：留出集隔离冻结、三组消融实验协议与统一指标统计脚手架

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 计划截止：`2027-03-05` ｜ 当前状态：隔离冻结（`freeze_bundle_sha256 = e1f939b9776a`）、真机产物扩展审计（0 泄漏）、54 集 LLM 执行计划、`holdout_remote_worker.py`（`O(N)` 线性宏冻结 **`6.94×` 提速**，5/6 齐备）、`live_ablation_driver.py` 与 **`20/20` 零 LLM 真机留出集规则对照 & `ES-03b` 跨族验证**（`LIVE_SERVER_DETERMINISTIC_NO_LLM`，`ES-03b` **`18/18` 零误停 `FSR=0.0`**，`D1/D2/D3` `5/5` 通过 vs `D0` `3/5`）均已完成，`19/19` 单测 PASS；三组 LLM 消融（`G0/G1/G2`）维持诚实待机（不启用个人登录、`reports/live_ablation_summary_v1.json` 保留未写入）。

## 目录结构
- `docs/EDA-PD-07_留出集三组消融实验协议_v1.md`：留出集两层分层隔离准则、三组受控消融变量、统一指标口径、配对统计检验与诚实报告规范
- `schemas/`：4 套 Draft 2020-12 JSON Schema（冻结清单、消融协议、单次运行记录、消融汇总报告）
- `data/holdout_freeze_manifest_v1.json`：对 `EDA-PD-01` ~ `EDA-PD-06` 现存基线产物实算 SHA-256 并锁定的留出集隔离冻结清单（`freeze_bundle_sha256`）
- `data/ablation_protocol_v1.json`：机器可读的三组消融实验锁定协议
- `data/ablation_execution_plan_v1.json`：54 集配对种子执行计划（6 留出用例 × 3 重复 × 3 组，绑定 `EDAGENT_ABLATION_ARM`）
- `data/smoke_ablation_records_v1.json`：显式标注 `SIMULATED_DRY_RUN_SMOKE_ONLY` 的端到端冒烟验证数据集（45 条记录，仅用于脚手架与统计链路自检）
- `src/`：`schema_check.py`、`holdout_isolation.py`、`ablation_protocol.py`、`edagent_adapter.py`、`metrics_aggregator.py`、`ablation_runner.py`、`holdout_remote_worker.py`、`live_ablation_driver.py`、`deterministic_holdout_ablation.py`、`sync_detached_holdout.py`
- `tests/`：`test_pd07_ablation_and_isolation.py`（10 项）、`test_live_ablation_driver.py`（6 项）、`test_deterministic_holdout_ablation.py`（3 项，含 `O(N)` DEF 冻结单测）
- `reports/`：`live_deterministic_holdout_v1.json`、`EDA-PD-07_零LLM真机留出集对照与ES03b泛化验证报告.md`、`holdout_preflight_live_2026-12-24.json`、隔离审计报告、冒烟统计汇总、验收报告、飞书验收记录与 `SHA256SUMS.txt`（31 项）

## 一键复现与真实数据接入
```powershell
cd research/physical_design_kb/EDA-PD-07
py -3 -B .\scripts\run_all.py
```

真机零写入预检（检查 `office` 磁盘/进程/工具 SHA 与 5/6 留出集只读资产）：
```powershell
Get-Content -Raw -Encoding UTF8 .\src\holdout_remote_worker.py | ssh -o BatchMode=yes office "tr -d '\r' | python3 - --preflight"
```

真机三组闭环消融一键启动（支持 `edagent_chatgpt` 复用本机 DPAPI 登录态，或 `openai_compat` 读取环境变量 API Key；加 `--wait-for-idle` 可自动等待 `lxq_intern` 当前活动进程清零）：
```powershell
py -3 -B .\src\live_ablation_driver.py --provider edagent_chatgpt --model-id <MODEL_ID> --cases ariane133 ariane136 bp_be bp_multi --repeats 3 --wait-for-idle --out-dir .\runs\live_ablation_v1
```

若已有独立运行目录清单，也可直接调用编排器或统计脚手架产出 `LIVE_SERVER_VERIFIED` 汇总报告：
```powershell
py -3 .\src\ablation_runner.py --ingest-manifest <live_manifest.json> --summary-out .\reports\live_ablation_summary_v1.json
py -3 .\src\metrics_aggregator.py --input <live_records.json> --output .\reports\live_ablation_summary_v1.json
```
