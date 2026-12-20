# 方向三 V0.4 · 多步试摆与逐步重排

2026 年 12 月 20 日，基于 [V0.3](SHARED.md) 的 `37ff189`。本版复用[冻结的评分规则](rule-v0.3.json)，改变宿主使用评估预算的方式。没有重新训练权重或调用在线模型。

**8 次总预算下，24 个新留出教学布局的平均线长降幅从单快照的 13.03% 提高到逐步重排的 35.26%。** 每次运行的中位耗时也从 4.16 毫秒增加到 16.95 毫秒。主要收益来自连续保留多次改善。其他规则同样逐步重排时，固定区间规则达到 34.86%，V0.2 达到 34.78%。

## 离线试用

在仓库根目录使用 Python 3.11 及以上版本，输出目录须为新路径。

```console
python research/placement_rules/run_rule.py --mode iterative --case cases/toy/blocked_channel.json --budget 8 --out runs/iterative-demo/toy
python research/placement_rules/run_rule.py --mode iterative --def-folder research/algorithm_combiner/def_preview --budget 8 --out runs/iterative-demo/def
```

省略 `--mode iterative` 可复现单快照行为。两种模式都接受 0 至 8 次预算。`report.json` 记录初始和最终线长、状态摘要及逐次尝试。只有严格改善才写出 `candidate.json` 或 `candidate.def`。

| 案例 | 初始线长 | 单快照 | 逐步重排 | 接受动作数 |
| --- | ---: | ---: | ---: | ---: |
| connected_groups 教学布局 | 2145 | 2037 | 1555 | 8 |
| blocked_channel 教学布局 | 1157 | 1107 | 852 | 8 |
| two_blocks 简化 DEF，引脚 HPWL（DBU） | 204000 | 76000 | 70000 | 2 |

## 每次评估怎样记账

1. [宿主循环](../../macro_agent/rule_refinement.py)在当前父布局上按冻结规则排序，最多取剩余预算对应的候选。固定宏、目标宏集合和种子在整个过程中保持不变。
2. 每评估一个动作就消耗一次预算，交换两个宏算一个联合动作。非法、持平和退化都保留原状态，接着尝试同一队列中的下一个动作。队列耗尽则停止，未使用的名额单独记录。
3. 一旦宿主确认合法且有严格改善，立即保留新布局，丢弃旧队列，使用剩余预算重新排序。对照方法 `batch2` 在同一父布局上最多试两个动作，再保留其中最好的改善。最后只剩一个名额时只试一次。
4. 教学布局由宿主测量加权宏中心 HPWL。[简化 DEF 适配器](../algorithm_combiner/def_candidate.py)按组件中心排序，逐步验证完整物理快照并按矩形引脚中心的未加权 HPWL 决定去留。只把最终保留布局写到临时 DEF，回读并核对语义、约束、输入摘要和线长后才发布。

在双宏 DEF 样例中，第一次交换将引脚线长从 204000 降到 76000 DBU。第二次尝试持平，继续沿用队列。第三次将 mem_right 移至 (10000, 15000)，线长降到 70000 DBU。后两次尝试的宏中心预估收益都为零，实际引脚收益却不同。余下五次没有改善，最终保留第三次的结果。

## 同预算实验

[实验清单](manifest-v0.4.json)冻结宿主循环摘要、规则、算子源码摘要和输入快照。24 个新布局由 8、14、20 个宏和环、树、高扇出、混合四类连接交叉生成，每种组合两个样本。与前几版的训练、验证和留出快照逐一检查重复。种子为 7、19、41，只用于同分排序。每种预算从相同原始布局重新开始。

下表按相对初始加权宏中心 HPWL 的降幅取均值。最后一列只统计 8 次预算时的本机单次中位耗时，包含所有重新排序和宿主评估。

| 评分与决策 | 1 次 | 2 次 | 4 次 | 8 次 | 全部平均 | 8 次耗时（毫秒） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| frozen，V0.3 单快照 | 13.0289% | 13.0289% | 13.0289% | 13.0289% | 13.0289% | 4.159 |
| v02，旧规则逐步重排 | 13.0158% | 20.9486% | 28.1863% | 34.7760% | 24.2317% | 29.487 |
| interval，固定区间逐步重排 | 13.0158% | 20.9322% | 28.2459% | 34.8641% | 24.2645% | 29.704 |
| batch2，V0.3 每两次择优 | 13.0289% | 13.0289% | 21.0470% | 28.4262% | 18.8827% | 9.950 |
| selected，V0.3 逐步重排 | 13.0289% | 21.0470% | 28.4018% | 35.2564% | 24.4335% | 16.945 |

[逐组结果](comparison-v0.4.csv)共 288 组、1440 次运行。每种方法实际评估 1080 次，合计 5400 次，均没有非法动作。逐步重排相对单快照 216 胜、72 平，持平全部来自单次预算。两者分别生成 180585 和 48384 个候选，保留 1077 和 288 次改善。相同宿主评估次数下，逐步重排需要更多排序计算。

**局部收益可能误导后续选择。** 逐步重排的 V0.3 相对同样逐步重排的固定区间规则为 42 胜、231 平、15 负，落后发生在 4 个高扇出布局。以 `rule_iterative_test_fan_8_2` 为例，第一步都交换 m1 和 m7，线长为 8194.5。第二步 V0.3 交换 m5 和 m7，降到 7711.5，固定区间交换 m3 和 m7，降到 7724。到第四步，V0.3 保留 7502，固定区间达到 7424。只保留当前最好的一个分支不能保证最终最优。不同预算和种子不增加独立设计数量。

## 复现与边界

```console
python -m unittest discover -s tests -p test_rule_refinement.py -v
python research/placement_rules/iterative_experiment.py --out runs/iterative-demo/study
python research/placement_rules/iterative_experiment.py --out runs/iterative-demo/study --verify-only
git diff --no-index --ignore-cr-at-eol -- research/placement_rules/manifest-v0.4.json runs/iterative-demo/study/manifest.json
git diff --no-index --ignore-cr-at-eol -- research/placement_rules/comparison-v0.4.csv runs/iterative-demo/study/summary.csv
```

[实验入口](iterative_experiment.py)将逐次结果写入 `reports.jsonl.gz`。[重放器](verify_refinement.py)独立核对父布局、候选顺序、实际测量、刷新时机、保留动作和总预算。DEF 对照会重新生成并逐字节核对结果。

在支持 Windows AppContainer 的环境下，首次生成时可加 `--sandbox`。两个教学示例共 16 个父快照的候选队列已在隔离环境中逐一复算，与宿主结果一致。该检查单独耗时约 5.81 秒。宿主不执行磁盘上的生成源码。现有 Algorithm Agent 交付范围仍限于请求快照。简化 DEF 样例仅验证文件与引脚回读，尚缺真实含宏设计的配套检查点，未运行原生 iEDA、布线、时序或 DRC 验证。
