# EDA-PD-Bridge × EDAgent 零侵入联调接入指南（v1.0）

> 面向：智能体负责人（高熙辰）、布局算法与测评负责人（潘岩 / 万俊翔）  
> 编写：汤彬武（4. 物理设计与知识库） ｜ 目标：零侵入实测验证 `EDA-PD-02` 全部 5 项跨板块接口约定，一键接入 122 条已核验专家知识库、19 条 ModelSpec 检查器与双层 Reflexion 8 重门禁。

---

## 一、联调中实测发现并已就地解决的 2 个真实边界问题

在直接加载真实 `EDAgent` 源码开展双端联调时，桥接层提前捕获并消除了两类隐蔽集成隐患：

1. **`algorithm_agent.py` `L0` 玩具单位别名差异（`abstract_units` vs `grid_unit`）**
   - 实测现象：`EDAgent/cases/toy/connected_groups.json` 与 `blocked_channel.json` 声明 `"units": "abstract_units"`，而 `EDAgent/macro_agent/algorithm_agent.py:check_spec()` 要求 `spec["units"] == request["units"]`；`EDA-PD-02` `pd02-modelspec-v1` 则规范化为 `distance_unit = "grid_unit"`。
   - 桥接方案：`python/modelspec_bridge.py:downgrade_to_algorithm_agent_spec()` 仅在 `evaluation_stage == "L0_toy_geometry"` 时自动完成 `grid_unit <-> request["units"]` 双向适配，并实时调用 `EDAgent/macro_agent/algorithm_agent.py:check_spec()` 验证返回 `host_status == "accepted_template"`；对 `L1`–`L3` 物理阶段仍严格拒绝对接 `L0` 接口，不放松任何约束。
2. **`decision-context.mjs` 缓存目录零侵入隔离**
   - 实测现象：`EDAgent/dsh/decision-context.mjs:8` 将内存日志写入 `<EDAgent>/.cache/decision-memory/`。
   - 桥接方案：`node/decision_context_bridge.mjs` 将存储根目录参数化（默认隔离在 `EDA-PD-Bridge/.cache/decision-memory/`），同时直接导入并执行真实 `EDAgent/dsh/decision-context.mjs:goalStatus()`、`EDAgent/dsh/context-manager.mjs:compactMessages()` 与 `EDAgent/dsh/tool-library.mjs:catalog()`，实现**对现有 `EDAgent` 代码零改动、零缓存污染**。

---

## 二、`EDA-PD-02` 五项联调确认项实测对账表

| 序号 | 确认项（对应 `EDA-PD-02` 签认清单） | 桥接实现入口 | 实测验证结果 |
| :---: | :--- | :--- | :--- |
| 1 | `dsh/context-manager.mjs` 压缩接口兼容（`chunk_id/source_ref/section_or_page/text <= 240`） | `node/context_manager_bridge.mjs` | 实调 `compactMessages()` 触发真实压缩（`compacted=true`），全部命中字段与 `excerpt <= 240` 100% 保留 |
| 2 | `Dispatcher` 9 个 stage 枚举 1:1 对齐 `dsh/tool-library.mjs` | `node/tool_library_bridge.mjs` | 实时对比 `tool-library.mjs:catalog().stages` 与 122 条知识库，**9/9 完全一致**，非法 stage 返回 `UNKNOWN_STAGE` |
| 3 | `Semantic Evolution / Reflexion` 8 重准入门禁 & 短期隔离 | `node/decision_context_bridge.mjs`、`python/reflexion_bridge.py` | 短期反思标 `unverified`、跨任务抛 `UNKNOWN_OR_CROSS_TASK_EVIDENCE`；全 36 个 `PD-07` 留出集别名在 Gate 3 被拦截 |
| 4 | `Tool Maker` `ModelSpec` 扩展与 `L0` 无损降级 | `python/modelspec_bridge.py` | `connected_groups` 与 `blocked_channel` 合法性 100% 一致、HPWL 误差 `< 1e-9`、`algorithm_agent.check_spec()` 通过；`L1` 拒绝降级、`11` 类冲突 `relaxed=false` |
| 5 | 算法 / 测评反馈回传 `{case_id, state_id, metrics_snapshot, evidence_refs}` | `python/reflexion_bridge.py:validate_feedback_payload` | 强制 64 位 SHA-256 证据校验；`L0/L1/L2` 填报非空 `drc_violations/wns_ns/tns_ns` 直接抛 `unmeasured_downstream_metric_must_be_null` |

---

## 三、推荐最小改动接入方式（待签认后可按需启用）

### Python 侧（`macro_agent/knowledge.py` 或 `dsh_host.py`）
```python
from research.physical_design_kb.EDA_PD_Bridge_loader import retrieve  # 或将 EDA-PD-Bridge 加入 sys.path
from python.kb_bridge import retrieve, knowledge_for_dsh_host
from python.modelspec_bridge import validate_and_check_modelspec, downgrade_to_algorithm_agent_spec
```

### Node.js ESM 侧（`dsh/`）
```js
import {
  retrieveKnowledgeIntoDecisionContext,
  verifyToolLibraryStageParity,
  compactDecisionConversation,
} from '../research/physical_design_kb/EDA-PD-Bridge/node/index.mjs';
```
