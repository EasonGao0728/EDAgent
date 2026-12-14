# EDA-PD-06：双层 Reflexion 复盘与长期沉淀系统

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 计划截止：`2027-02-15` ｜ 状态：引擎、8 重门禁与全链路闭环已 100% 完成（30+ 真实运行批量灌入待 `EDA-PD-05` 磁盘解锁后通过本引擎批处理入库）

## 目录结构
- `docs/EDA-PD-06_双层Reflexion架构与准入协议_v1.md`：双层隔离架构、8 重准入门禁与失败返工协议
- `schemas/`：3 套 Draft 2020-12 JSON Schema（短期复盘、失败返工单、准入审计回执）
- `src/`：`short_term_memory.py`、`rework_protocol.py`、`promotion_gate.py`、`long_term_store.py`、`closed_loop_demo.py`
- `tests/test_pd06_dual_reflexion.py`：短期隔离、失败返工、10 类对抗拦截（未复核入库 = 0）与全链路跨任务命中单测
- `reports/`：闭环实测回执、增量 Overlay 示例、审计日志、验收报告与 `SHA256SUMS.txt`

## 一键复现
```powershell
cd D:\YT\SRTP-EDA\EDA-PD-06
py -3 .\scripts\run_all.py
```
