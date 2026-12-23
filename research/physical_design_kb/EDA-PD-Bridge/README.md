# EDA-PD-Bridge：物理设计与知识库 <-> EDAgent 零侵入联调桥接层

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 版本：`v1.0.0` ｜ 零第三方依赖（Python 3.11+ 标准库 + Node.js 24 内置 ESM）

本桥接包在不改动 `EDAgent` 现有主流程与 `EDA-PD-01`~`EDA-PD-08` 冻结产物的前提下，提供可直接对接 `EDAgent` 五个核心模块的 Python + Node.js ESM 双端适配器，用于加速 `EDA-PD-02` 跨板块接口签认与全链路联调：

| `EDAgent` 目标模块 | 桥接入口 | 核心能力 |
| :--- | :--- | :--- |
| `macro_agent/knowledge.py` & `dsh_host.py` | [python/kb_bridge.py](python/kb_bridge.py) | **`122` 条**已核验知识库（48 基线 + 36 M4 静扩 + 2 Demo + 36 真机扫描沉淀）1:1 兼容 `retrieve(folder, state, query, version)` 与 `knowledge(query)`，强制 Fail-Closed 版本拦截与 `no_match` 拒答 |
| `macro_agent/algorithm_agent.py` & `geometry.py` | [python/modelspec_bridge.py](python/modelspec_bridge.py) | `tool_request_v1` ↔ `pd02-modelspec-v1` ↔ `EDA-PD-04` 独立检查器 ↔ `algorithm_agent.check_spec()` 全链路校验；处理 `L0` 玩具用例 `abstract_units <-> grid_unit` 单位映射，严格拒绝 `L1`–`L3` 降级与 `unsupported_metric` |
| `dsh/context-manager.mjs` | [node/context_manager_bridge.mjs](node/context_manager_bridge.mjs) | 只读直调 `EDAgent/dsh/context-manager.mjs` 的 `compactMessages()` 与 `taskContext()`，验证压缩后 `chunk_id / source_ref / section_or_page / excerpt(<=240)` 与 `reflections[].evidence` 零丢失 |
| `dsh/decision-context.mjs` | [node/decision_context_bridge.mjs](node/decision_context_bridge.mjs) | 1:1 复刻任务作用域隔离与反思防伪协议，隔离存储目录防止污染 `EDAgent/.cache`，直调真实 `goalStatus()` 并打通 `mp_task_retrieve` + `EDA-PD-06` 8 重准入门禁（全 36 个 `EDA-PD-07` 留出集别名防泄漏） |
| `dsh/tool-library.mjs` | [node/tool_library_bridge.mjs](node/tool_library_bridge.mjs) | 只读直调 `catalog()`，实时验证 9/9 `stage` 枚举 1:1 一致并提供 `UNKNOWN_STAGE` 前置拦截 |

## 一键双端复现与自检

```powershell
cd EDA-PD-Bridge
py -3 -B .\scripts\run_all.py
```

或分别运行：
```powershell
py -3 -B -m unittest discover -s tests -v
node --test .\tests\test_node_bridge.mjs
```
