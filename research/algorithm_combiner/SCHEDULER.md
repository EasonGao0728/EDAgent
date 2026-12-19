# V0.3.1 限制自适应调度的探索开销

2026 年 12 月 18 日 · 基于 [V0.3](ADAPTIVE.md) 的 `46e4e1f` · 分支 `feature/multi-algorithm-scheduler-v0.3.1`

**结论**　在规则确定后保留的 18 个新布局上，连接加权排序的 360 组比较中，新策略平均把初始加权 HPWL 降低了 36.386%，V0.3 为 36.342%。差距为 0.044 个百分点。新策略 76 胜、241 平、43 负。默认 40 次预算这一档平均落后 0.209 个百分点。因此本版提供可选策略，保留独立择优和原有自适应调用的默认行为。

## 试用

在仓库根目录运行下面的命令，输出分别写入 `runs/algorithm_combiner/budget-aware.json` 和 `runs/algorithm_combiner/adaptive.json`。

```console
python examples/run_algorithm_combiner.py --adaptive --policy budget_aware --budget 40 --seed 7
python examples/run_algorithm_combiner.py --adaptive --budget 40 --seed 7
```

Python 调用为 `combine(case, mode="adaptive", policy="budget_aware", order="guided")`。在加载本分支的工作台中新建独立教学会话，无需附加设计文件。模型可用时可发送下面的请求。

> 在教学案例 blocked_channel 上调用一次 mp_combine，使用 V0.3.1 的 mode=adaptive、policy=budget_aware、order=guided。总预算 40 次，种子 7，允许邻域移动和宏交换。报告实际生效的策略、支出、线长变化和停止原因，然后结束教学任务。

工作台支持 `connected_groups` 和 `blocked_channel`。上述条件下，两例的 V0.3 → V0.3.1 最终加权 HPWL 分别为 1090 → 950 和 779 → 734，均花完 40 次。两例均参与开发，不代表新布局上的典型效果。

## 为什么要改变探索规则

回看 V0.3 的 600 组自适应轨迹，探索奖励共 699 次改变按平均收益得到的选择，442 次没有带来严格改善。目标批量为 8 的 263 次里，195 次没有改善。V0.3 的收益估计和探索依据都按每个阶段衰减。即便一个动作没有改变布局，另一个算法在同一布局上的已有评估也会被折减。

在旧输入上用种子 7、20/40/80 次预算和两种排序比较了多种衰减和奖励方案。选择规则时兼顾平均收益、变差次数以及失败后该布局上已有信息的有效性。开发集结果只用于调试。以下三个调整共用原有试探顺序、实际评估计费、缓存和严格接受条件。

1. **分开计算近期收益与有效评估量。** [调度器](../../macro_agent/adaptive_scheduler.py)保留 V0.3 的近期单位成本收益均值。额外维护每种算法的有效评估量 E。当前批接受新布局时，把所有 E 乘以 0.75，随后给执行的算法加上本批实际评估数。未接受时只累加实际评估数。这样失败会更新收益率，其他算法在未变布局上的评估量保持有效。
2. **让探索奖励随预算和目标批量缩小。** 剩余预算 R，算法 i 的目标批量 Wᵢ。首次试探结束后使用下式。分数、有效评估量和系数存入每阶段的 `scores`，仅依据先前的试验记录计算。

```text
factor(i) = min(1, R / 8) × 2 / Wᵢ
score(i)  = mean(i) + 0.01 × factor(i) × sqrt(ln(1 + Σ E) / Eᵢ)
```

3. **限制试探损失。** 如果加上奖励后改变了平均收益首选，标为 `budget_probe`，最多支付 2 次评估。其他正常选择标为 `budget_score`，仍遵守原有批量、容量和剩余预算。初始试探为 `initial_probe`。缩短一批后继续使用已付费前缀的偏移量，避免在同一布局上重复评估。连续两批没有改善的算法仍会暂停，因此短批也可能造成提前停止。

## 数据划分与一次规则修正

[实验脚本](scheduler_experiment.py)把布局生成种子和搜索种子分开。每个布局使用原序 `host` 和连接加权排序 `guided`，预算为 8、20、40、80，搜索种子为 3、7、19、41、97。以相同起点、排序、预算上限和种子配对。每条记录先计算相对初始 HPWL 的降幅，再对各组等权求平均，最终 HPWL 越小越好。

| 划分 | 布局数 | 配对组数 | V0.3 平均降幅 | 两种排序均启用新规则 | 发布策略平均降幅 |
| --- | ---: | ---: | ---: | ---: | ---: |
| development，原有布局 | 15 | 600 | 28.5385% | 29.0489% | 28.9235% |
| diagnostic，通道、交叉连接、树、环 | 12 | 480 | 23.9881% | 23.8811% | 24.3130% |
| confirmation，重新生成，还加入网格与分组互连 | 18 | 720 | 25.2252% | 25.2080% | 25.2472% |

原型在诊断集的 `guided` 组平均多降低 0.650 个百分点，在 `host` 组少降低 0.864 个百分点。例如 `tree_9` 的原序 80 次预算下，原型 52 次就停在 4689.5，V0.3 用完 80 次后为 3443.5。原序的前几个动作可能仅涉及同一个宏，短批容易错过后续改善。根据这一结果，发布策略仅在 `guided` 启用新规则，`host` 完整复用原策略，报告中 `policy` 是请求值，`effective_policy` 是实际生效值。诊断集由此参与了设计。之后固定规则，使用 8、11、14 个宏的新布局复验。主表中的原型列保留了该反例。

## 最终复验与消融

[汇总 CSV](scheduler-v0.3.1.csv) 共 1,800 组、每组 8 个配置，合计 14,400 次运行。每个方法的列值为最终 HPWL，后缀 `_used` 表示评估支出。`probe_cost`、`probe_accepts`、`move_used` 分别表示发布策略的额外探索评估数、其中被接受的批数和移动评估总数。下面单列最终复验中会改变策略的 360 组 `guided` 数据。

| 配置 | 条件 | 平均降幅 | 平均评估次数 |
| --- | --- | ---: | ---: |
| adaptive | V0.3 | 36.342% | 36.994 |
| greedy | V0.3 关闭探索 | 36.289% | 36.861 |
| no_decay | V0.3 关闭历史衰减 | 35.944% | 36.989 |
| single_clock | 评估量每阶段都衰减 | 36.398% | 36.544 |
| unscaled_bonus | 去掉奖励缩放，保留短批 | 36.475% | 36.561 |
| full_probe | 允许完整探索批量 | 36.417% | 36.839 |
| unconditional | 原型，在两种排序都启用 | 36.386% | 36.556 |
| budget_aware | 发布策略 | 36.386% | 36.556 |

- 18 个布局按各自的平均降幅比较，12 个提升、1 个持平、5 个下降。双方实际支出相等的 342 组中，76 胜、234 平、32 负。按实际支出筛选会改变样本组成。
- 按 8、20、40、80 次预算分别比较，平均降幅差为 0、+0.080、−0.209、+0.305 个百分点。40 次、种子 3 的 `confirm_ring_11` 从 2182.5 变为 2441.5，两者都花了 40 次。不能把所有退步都归因于提前停止。
- 在该复验集上，三项调整分别取消后均值都略高于完整策略。现有数据无法证明每个组件独立有效。含两种排序时，V0.3 和发布策略的本机运行时间中位数分别约 7.26 ms 和 7.36 ms，平均评估次数分别为 35.30 和 35.08。时间不进入确定性汇总。
- 固定排序和共享候选前缀使多个种子或预算产生相同结果。这些组不是独立物理设计样本。实验仅使用教学宏中心线长，尚不能推断真实芯片的面积、功耗、时序或布线质量。

## 复现与测试

```console
python -m unittest discover -s tests -p test_budget_scheduler.py -v
node --test ic-workbench/test/combiner.test.mjs
python research/algorithm_combiner/scheduler_experiment.py
python research/algorithm_combiner/scheduler_experiment.py --verify-only
git diff --no-index --ignore-cr-at-eol -- research/algorithm_combiner/scheduler-v0.3.1.csv runs/algorithm_combiner/scheduler/summary.csv
```

[独立核验](verify_adaptive.py)按历史记录重建均值、有效评估量、奖励缩放、算法选择、预算和终止条件，再用宿主重放接受动作。核对了 157,483 个阶段和 99,432 个接受动作，含对照组。原始压缩报告保存在本地 `runs/algorithm_combiner/scheduler/reports.jsonl.gz`。开发集的三个 V0.3 基线及实际支出均与原表一致。首轮 1,080 组原型结果也由正式实验的 `unconditional` 列复现。

本地通过 189 项 Python 和 74 项 Node.js 测试及工作台语法检查。新增 [10 项 Python 测试](../../tests/test_budget_scheduler.py)和 [2 项工作台测试](../../ic-workbench/test/combiner.test.mjs)。工作台使用脚本模拟模型决策，实际执行桌面桥接、宿主评估和存档，未调用在线模型。
