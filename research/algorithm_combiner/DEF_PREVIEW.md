# V0.5 预研 · 双宏 LEF / DEF 候选与回读

2026 年 12 月 19 日 · 基于 V0.4.1 的 `21dbf85` · `feature/multi-algorithm-def-preview-v0.5`

目标是验证移动和交换能否生成可回读的独立 DEF，量化接入实际设计需要补齐的接口。目录中的[样例](def_preview/)为本次手写的简化双宏数据，包括两个存储宏和两个固定信号锚点。当前克隆中有 [tinyram 的历史汇总](../../docs/pilot-tinyram.json)，缺少该次实验可重放的设计文件。此处没有运行原生 iEDA、生产 Dispatcher、布局布线或签核。

## 接口差异

| 环节 | 现有接口 | 本次新增与适用边界 | 接到真实案例前需要核对 |
| --- | --- | --- | --- |
| 快照 | [read_def / lef_cells](../../macro_agent/def_validation.py) 解析平坦 DEF 与单元摘要 | 校验原始未布局 floorplan、已放置 baseline、LEF 和约束清单，保存四份输入的 SHA-256 | 绑定同一原生运行产生的两个快照、库版本和单位 |
| 作用域 | [accept_macro_candidate](../../macro_agent/macro_stages.py) 核对原始硬宏集合、核心区和语义 | 仅对清单列出的 N 向硬宏生成坐标。固定锚点保留，禁止修改其他组件和连线 | 核对工具输出中的未布局标准单元标记、已有固定宏、朝向和合法变换 |
| 移动与交换 | [candidates](../../macro_agent/dsh_host.py) 产生六种五格平移和成对交换 | 只投影宏 ID、原坐标和步距。轮流从两条流取一个动作。每个候选从同一完整父快照构造，交换两端一起校验 | 增加原生物理步距、合法区、宏间距和阻挡的输入映射 |
| 评估 | 教学布局使用宏中心加权线长 | 以 LEF 单矩形引脚中心为锚点，用双倍 DBU 保存半格中心，计算样例信号网未加权 HPWL。没有投影为 toy 案例 | 多形状、多端口、IO、标准单元未定位时的计量口径须与评测接口对齐 |
| 交付 | [原生宏阶段](../../macro_agent/macro_stages.py) 验收 PLACED 结果后再冻结为 FIXED | 只在新目录写出有严格改善且回读一致的 PLACED 候选。保留输入和已有输出。记录未执行原生流程 | 经团队宿主准入后交由原有阶段冻结宏并续接 iPL，验证下游结果和成本 |

[预研程序](def_candidate.py)只支持样例所示的格式子集。DEF 含两个普通段 COMPONENTS 和 NETS，所有端点均为已知实例引脚，LEF 与 DEF 单位一致。约束清单给出微米核心区、整数 DBU 网格、最小间距和矩形保留区。程序拒绝多矩形引脚、旋转、未识别的约束字段、网权、原生 DEF BLOCKAGES 等输入。保留区检查仅覆盖清单给出的矩形。本程序不充当通用 LEF / DEF 解析器或生产入口。

## 可复现对照

在仓库根目录执行。输出必须是新目录，重跑时更换路径。脚本固定枚举次序，没有随机选择。

```console
python research/algorithm_combiner/def_candidate.py --tools neighbor_v1 --output runs/def-demo/move
python research/algorithm_combiner/def_candidate.py --tools swap_v1 --output runs/def-demo/swap
python research/algorithm_combiner/def_candidate.py --output runs/def-demo/both
python -m unittest discover -s tests -p test_def_candidate.py -v
```

三个实验均从相同布局和 13 次评估上限出发，初始线长为 204,000 DBU，1,000 DBU 等于 1 微米。非法候选也计费。用尽某种动作后，其余动作继续使用可用名额。每个结果都已重新生成并与第一次的报告和 DEF 逐字节比对。

| 策略 | 实际评估 | 合法 | 选中动作 | 最终 HPWL（DBU） | 降幅 | 回读 |
| --- | ---: | ---: | --- | ---: | ---: | --- |
| 只移动 | 12 | 11 | mem_right 到 (65000, 15000) | 188,000 | 7.84% | 通过 |
| 只交换 | 1 | 1 | 交换两宏 | 76,000 | 62.75% | 通过 |
| 轮流快试 | 13 | 12 | 交换两宏 | 76,000 | 62.75% | 通过 |

样例有意让两个宏分别远离相连锚点。单独交换只需一次，组合在此例没有额外收益。mem_left 移至 (20000, 25000) 会侵入保留区，已拒绝。不能把本例的降幅外推至 tinyram，也无法用两个宏评判多区域策略。

[10 项新增测试](../../tests/test_def_candidate.py)覆盖两种动作、分配上限、无改善回退、固定对象、重复动作、整格坐标、重叠、间距、保留区、越界、未支持格式、文件损坏、输入变化和确定性复现。先在临时目录回读，逐项比较完整语义，重新检查宿主约束和引脚线长，再发布候选。回读失败时不发布候选，原始基线不变。最终本地回归包含 224 项 Python 测试，另有 V0.4.1 的 Windows AppContainer 和工作台验收记录。
