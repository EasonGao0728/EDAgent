# EDA-PD-02 接口约定 v1（物理设计与知识库 ↔ 智能体 / 算法 / 测评）

> 负责人：汤彬武 ｜ 工作区：`D:\YT\SRTP-EDA\EDA-PD-02\`

## 目录结构
- `docs/EDA-PD-02_接口约定_v1.md`：完整接口规范与现有 `EDAgent` 源码逐行对齐说明
- `schemas/`：3 套 JSON Schema（Draft 2020-12）
  - `knowledge_entry.schema.json`
  - `retrieval_api.schema.json`
  - `model_spec_template.schema.json`
- `examples/`：正反例测试集（引用 `EDA-PD-01` 服务器真实回执哈希）
- `src/pd02_contracts.py`：零依赖校验器、参考检索实现与 `algorithm_agent.py` 降级桥接
- `tests/test_pd02_contracts.py`：全套单元测试
- `reports/EDA-PD-02_验收与联调确认清单.md`：跨板块联调签认表与飞书验收栏文本

## 运行全部单元测试

```powershell
cd D:\YT\SRTP-EDA\EDA-PD-02
py -3 -m unittest discover -s tests -v
```
