# EDA-PD-Bridge 跨板块零侵入联调验收报告

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 验收工具：`py -3 -B .\scripts\run_all.py` ｜ 依赖：Python 3.11+ 标准库 + Node.js 24 ESM（零第三方依赖）

## 一、联调目标与零侵入边界
- **对接目标**：`EDAgent/dsh/{context-manager,decision-context,tool-library}.mjs` 与 `EDAgent/macro_agent/{knowledge,algorithm_agent,geometry,adapters/toy}.py`。
- **零侵入保障**：不修改 `EDAgent` 现有源码，不向 `EDAgent/.cache` 写入运行缓存，全程强制 `PYTHONDONTWRITEBYTECODE=1`（`-B`）防止在只读目录产生 `.pyc` 文件，且不触动上游 `EDA-PD-01`~`08` 冻结校验和。

## 二、双端自动化联调验收结果
1. **Python 端真实联调（`tests/test_python_bridge.py`，7/7 测试项）**：
   - 122 条整合知识库（48 基线 + 2 Reflexion Demo + 36 M4 静扩 + 36 真机扫描沉淀）100% 准入，`retrieve()` 兼容回执持久化、显式版本不兼容拦截（`incompatible_version`）与越界 `no_match` 拒答；
   - `knowledge_for_dsh_host()` 兼容 `algorithm_agent.py` 知识检索契约；
   - 直调真实 `EDAgent` 玩具算例（`connected_groups.json`、`blocked_channel.json`）与 `algorithm_agent.check_spec()`：合法性 100% 一致、HPWL 误差 `< 1e-9`、自动完成 `abstract_units <-> grid_unit` L0 映射；
   - 拦截 `L1->L0` 越级降级、`unsupported_metric` 与静态冲突（`ABORT_SPEC_CONFLICT`, `relaxed=false`）；
   - 拦截 `L1` 虚报下游 DRC/时序的反馈载荷，验证跨任务短期隔离与 `EDA-PD-07` 全 36 个留出集别名 Gate 3 阻断。
2. **Node.js ESM 端真实联调（`tests/test_node_bridge.mjs`，6/6 测试项）**：
   - `python_rpc` 健康自检核验 122 条知识库、36 个留出集别名与 140 份上游文件完整性；
   - 直调真实 `EDAgent/dsh/tool-library.mjs:catalog()` 验证 9/9 `stage` 枚举 100% 一致并拦截 `UNKNOWN_STAGE`；
   - 直调真实 `EDAgent/dsh/decision-context.mjs:goalStatus()` 验证 `mp_task_retrieve` 驱动子目标达标及跨任务反思报错 `UNKNOWN_OR_CROSS_TASK_EVIDENCE`；
   - 直调真实 `EDAgent/dsh/context-manager.mjs:compactMessages()` 触发真实压缩并核验所有检索命中字段（`chunk_id/source_ref/section_or_page/excerpt <= 240`）零丢失；
   - Node -> Python RPC 端到端通过真实玩具算例对账、反馈校验与留出集 Gate 3 拦截，且存储防越界守卫生效。

详见实时运行回执：`reports/integration_verification_report.json` 与 `reports/SHA256SUMS.txt`。
