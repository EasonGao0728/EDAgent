# EDA-PD-03：版图规划专家知识库 v1 与升级版检索评测

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 版本：`v1.0`（2026-12-13）
> 运行环境：纯本地 Python 3.10+ 标准库（零第三方依赖，不占用办公室服务器磁盘与算力）
> 上游契约：`D:\YT\SRTP-EDA\EDA-PD-02`（`pd02-knowledge-entry-v1` / `pd02-retrieval-api-v1`）

## 一、核心交付指标总览

| 验收维度 | 计划书目标 | 本次实测 | 达标状态 |
| :--- | :---: | :---: | :---: |
| 已复核活跃知识条目数 | ≥ 40 条（6 类来源） | **48 条**（6 类全覆盖、9 阶段全覆盖） | **PASS** |
| 检索评测集规模 | ≥ 60 条（≥40 范围内 + ≥20 越界/版本错配） | **76 条**（51 范围内 + 15 越界 + 10 版本错配） | **PASS** |
| `Recall@3`（51 条范围内） | ≥ 0.85 | **1.0000**（Hit@1 = 1.0000，MRR@3 = 1.0000，FullR@3 = 0.9608） | **PASS** |
| 越界查询 `no_match` 正确率（15 条） | ≥ 0.95 | **1.0000**（15/15；零过滤压力测试亦为 0 泄漏） | **PASS** |
| 版本不兼容拦截率（10 条） | **100%** | **1.0000**（10/10，较 PD-02 朴素基线提升 +90.0 pp） | **PASS** |
| 命中引用可回溯率 | **100%** | **100%**（84/84 命中全量溯源，31/31 本地文件实时 SHA-256 零漂移） | **PASS** |
| 未复核/越权草稿门禁阻断率 | **100%** | **100%**（5/5 隔离样本 0 泄漏） | **PASS** |
| `dsh/context-manager.mjs` 240 字符压缩兼容 | 100% | **100%**（最大 `summary` 209 字符 ≤ 240） | **PASS** |

## 二、目录结构

- `data/knowledge_base_v1.json`：48 条全量通过强校验的专家知识条目（兼容 `EDA-PD-02`）
- `data/source_registry.json`：43 处唯一来源（本地源码/规范/实测回执/学术文献）的哈希与行号登记表
- `data/bilingual_aliases.json`：中英双语物理设计与 EDA 术语词表（130+ 组规范映射与英文同义词）
- `data/quarantine_unverified_samples.json`：5 条未复核/拒绝/退役/越权测试样本（验证入库门禁）
- `src/kb_validator.py`：知识库 Schema、入库门禁与实时文件 SHA-256 溯源审计器
- `src/pd03_retriever.py`：升级版确定性检索器 v1（含 `project_for_context_manager` 与 `retrieve_legacy_compatible` 兼容桥接）
- `src/eval_runner.py`：76 题自动评测与 `EDA-PD-02` 朴素基线消融脚本
- `eval/benchmark_v1.json` & `eval/eval_results_v1.json`：独立标注评测集与完整评测结果
- `tests/test_pd03_kb_and_retrieval.py`：9 项全覆盖单元测试
- `reports/EDA-PD-03_知识库构建与检索评测报告.md`、`reports/EDA-PD-03_验收记录.md`、`reports/SHA256SUMS.txt`

## 三、一键复现命令

```powershell
cd D:\YT\SRTP-EDA\EDA-PD-03
py -3 .\scripts\run_all.py
```

单跑单元测试：
```powershell
py -3 -m unittest discover -s tests -v
```
