# EDA-PD-04：版图规划 ModelSpec 规则库 v1 与独立几何检查器

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 计划截止：`2027-01-10` ｜ 状态：纯本地可复现

## 目录结构
- `docs/EDA-PD-04_ModelSpec规则库_v1.md`：19 条规则（14 硬约束 + 1 软簇约束 + 4 形式化目标）定义文档
- `data/modelspec_rules_v1.json`：机器可读规则目录（19 条规则、量纲、数学公式、`KB-*` 溯源与 iEDA 等价映射）
- `schemas/`：4 套 Draft 2020-12 JSON Schema（规则目录、ModelSpec 实例、规范布局状态、检查结果报告）
- `src/`：零第三方依赖检查器核心（`schema_validator.py`、`rule_registry.py`、`def_adapter.py`、`geometry_checker.py`、`ieda_consistency.py`）
- `examples/`：`tinyram` 全约束正例、`L0` 玩具正例与 11 组静态冲突集
- `tests/test_pd04_modelspec_and_checker.py`：全规则正反例、8 朝向引脚 HPWL 对账、冲突归因与 iEDA 一致性单测
- `reports/`：iEDA 一致性报告、验收报告、验收记录与 `SHA256SUMS.txt`

## 一键复现命令
```powershell
cd D:\YT\SRTP-EDA\EDA-PD-04
py -3 .\scripts\run_all.py
```
