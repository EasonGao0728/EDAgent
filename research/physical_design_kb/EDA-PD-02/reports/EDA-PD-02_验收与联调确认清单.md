# EDA-PD-02 验收与跨板块联调确认清单（v1）

> 负责人：汤彬武 ｜ 计划截止：`2026-12-20`（当前已提前于 `2026-12-12` 完成初版与单测，待智能体负责人评审签认）

## 一、飞书「验收记录与证据」可填报文本（待高熙辰确认后提交）

```text
EDA-PD-02 验收记录（v1 初版完成于 2026-12-12）
1. 接口规范文档：docs/EDA-PD-02_接口约定_v1.md（对齐 context-manager.mjs、tool-library.mjs、decision-context.mjs、knowledge.py、algorithm_agent.py）
2. 三套 JSON Schema（Draft 2020-12）：schemas/knowledge_entry.schema.json、schemas/retrieval_api.schema.json、schemas/model_spec_template.schema.json
3. 正反例集与参考校验器：examples/（含 bp_fe 真实失败负样本、tinyram DRC 基线、iEDA 接口与 7 个负例）+ src/pd02_contracts.py
4. 单元测试：tests/test_pd02_contracts.py 全部通过（覆盖证据门禁拒入、no_match、incompatible_version、unsupported_metric、混量纲拦截、legacy 降级兼容）
状态：代码与文档自测通过，待智能体负责人（高熙辰）最终评审确认字段后关闭验收。
```

## 二、待智能体 / 算法 / 测评三方评审确认项（发送给高熙辰等队友核对）

| 序号 | 确认项 | 对应位置 | 默认方案 | 评审意见 |
| :---: | :--- | :--- | :--- | :--- |
| 1 | `dsh/context-manager.mjs` 压缩接口兼容 | `RetrievalHit` | 保留 `chunk_id / source_ref / section_or_page / text`，且 `summary <= 240` 字符 | [ ] 确认 |
| 2 | `Dispatcher` 阶段枚举对齐 | `applicability.stages` | 1:1 复用 `dsh/tool-library.mjs` 全部 9 个 stage 字符串 | [ ] 确认 |
| 3 | `Semantic Evolution / Reflexion` 准入门禁 | `verification` | 短期 `unverified` 严禁入库；运行衍生条目强制 `host_verified=true` + `state_id` + 64位证据哈希 | [ ] 确认 |
| 4 | `Tool Maker` `ModelSpec` 扩展与兼容 | `pd02-modelspec-v1` | 包含原 7 项 toy 约束 + 7 项物理扩展（halo/通道/靠边/宏占比/利用率/长宽比/引脚避障）；`L0` 可无损降级为 `model_spec_v1` | [ ] 确认 |
| 5 | 布局算法与测评板块反馈回传字段 | 规范第六节 | 算法/测评运行结果按 `{case_id, state_id, metrics_snapshot, evidence_refs}` 回传沉淀，未测指标显式记 `null` | [ ] 确认 |
