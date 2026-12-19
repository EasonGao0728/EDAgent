# 多算法组合 V0.2 开发记录

2026 年 12 月 16 日 · 基于 V0.1.1 的 `5efe733` · 分支 `feature/multi-algorithm-relay-v0.2`

**实验问题**　同样的评估上限下，把交换后的布局交给移动算法继续优化，能否优于从同一起点只选一步？把两种算法混合，能否胜过连续使用同一种算法？

在 `blocked_channel` 上，先交换再移动、最多两轮，把加权 HPWL 从 1157 降到 928。只移动最多四次得到 992，只交换最多四次得到 1028。在 `connected_groups` 上，连续移动反而更好。保留 [V0.1 独立择优](README.md) 作为默认模式，用户可以显式选择接力顺序和轮数。

## 试用

在仓库根目录用 Python 3.11 或更高版本执行。命令行实验只用本地教学数据，不需要模型、账号或远程执行环境。

```console
python examples/run_algorithm_combiner.py --relay --algorithms swap_v1 neighbor_v1 --rounds 2 --budget 40 --seed 7 --order guided
python examples/run_algorithm_combiner.py --compare-relay --rounds 2 --budget 8 40 --output runs/algorithm_combiner/compare-relay.json
```

第一条命令生成两个教学案例的阶段报告，可与[参考 JSON](relay-reference.json) 比较，运行耗时因机器而异。第二条命令对每个案例和预算运行七种配置，生成 JSON 和同名 CSV。

在加载本分支的工作台中新建空会话，不附加真实设计文件。模型可用时，可以发送下面的请求。

> 请在教学案例 blocked_channel 上使用 mp_combine，先交换再移动，按这个顺序接力两轮，共用 40 次评估，种子 7，按连接加权排序。逐阶段报告加权 HPWL、合法率、实际评估次数和停止原因，然后结束教学任务。

加载 `toy-combination` 工具卡，用 `mp_start` 启动 `connected_groups` 或 `blocked_channel`。取回当前布局标识后只需调用一次 `mp_combine`。最后将返回的 `state_id` 交给 `mp_finish`。同起点对照须重开独立教学会话。

```json
{
  "state_id": "<mp_start 返回的 state_id>",
  "reason": "在教学布局上检验先交换再移动的效果",
  "algorithms": ["swap_v1", "neighbor_v1"],
  "mode": "relay",
  "rounds": 2,
  "total_budget": 40,
  "seed": 7,
  "order": "guided"
}
```

## 实现与边界

1. [组合器](../../macro_agent/algorithm_combiner.py)保留 `independent` 的输入与输出格式。`relay` 按 `algorithms` 里的顺序执行，`rounds` 是最多完整遍历次数，默认 1。只传一个算法即可做多轮单算法对照。`order` 只控制阶段内的候选排序，`guided` 参考连接加权位置，`host` 保留宿主枚举顺序。
2. 设可移动宏数为 n。[宿主](../../macro_agent/dsh_host.py)按 6n 和 n(n−1)/2 计算移动和交换的候选容量，不提前在旧布局上生成下一阶段的动作。每轮将剩余预算除以剩余轮数并向上取整。在预算允许时，保证每个有候选的算法至少分到一次。按列表顺序轮流分配，容量用完后把余量分给还有候选的算法。无法均分时，排在前面的算法先拿名额，因此小预算实验也受到分配顺序的影响。
3. 每次调用[宿主评估器](../../macro_agent/evaluator.py)扣一个名额，非法动作同样计费。每阶段仅接受合法且加权 HPWL 降幅大于 `1e-9` 的最佳动作。接受后重新生成下一阶段的候选并更新排序依据。未接受时保留当前布局，可复用连接加权位置，按固定种子跳过该布局上本算法已评估的前缀。宿主另按会话剩余额度和工具上限截断预算，相同动作标识的重复请求只扣一次。
4. `stages` 保存起止布局摘要、动作、实际评估量、非法原因和分数。`accepted_path` 只列被采纳的算法。预算耗尽、没有候选、整轮没有改善、达到轮数上限分别记录为 `evaluation_budget`、`no_candidates`、`no_improvement` 和 `round_limit`。提前停止可能留下预算，整轮没有改善也不能证明没有更好的布局。

## 同上限对照

种子 7，连接加权排序，评估上限 40。下表每格为 **最终加权 HPWL（实际评估次数）**，数值越低越好。前两种接力各执行最多两轮，单算法对照也允许最多四个阶段。

| 教学输入 | 初始值 | V0.1 独立择优 | 移动→交换 | 交换→移动 | 只移动 | 只交换 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| connected_groups | 2145 | 2037（40） | 1870（40） | 1870（40） | **1858（40）** | 2027（30） |
| blocked_channel | 1157 | 1107（30） | 1029（40） | **928（40）** | 992（40） | 1028（18） |
| connected_groups_variant | 2633 | 1953（40） | 1765（40） | **1717（40）** | 2163（40） | 1871（40） |

`blocked_channel` 的初始布局只有 6 个交换和 24 个移动候选，独立择优用完这 30 个就停止。先交换再移动只做一轮也用 30 次，得到 1058。两轮时每轮预算为 20，交换用 6 次、移动用 14 次。四个阶段依次保留 1108、1058、978、928，两次非法移动也包含在 40 次之内。跨轮收益中包含新增评估的贡献。

**反例**　在变体上将预算降到 8，独立择优得到 1991。先交换再移动两轮得到 2267，先移动再交换两轮得到 1771。固定顺序会改变后续布局，增加阶段数也会减少每个阶段可筛选的候选。

## 完整扫描与复现

三个输入分别扫描预算 1 到 40、两种候选排序、接力轮数 1 和 2，共 480 组。每组有七条记录，包括一步移动、一步交换、独立择优、两个接力顺序，以及允许相同阶段数的纯移动和纯交换。共 3360 条记录，其中 720 条为不同轮数组之间重复的独立基线。原始报告保存在本地 `runs/algorithm_combiner/relay/`。

[汇总 CSV](relay-v0.2.csv) 的 `move`、`swap`、`independent` 是三种一步基线，`move_swap` 与 `swap_move` 是两种接力，`move_only` 与 `swap_only` 是最多执行 2 × rounds 个阶段的单算法。每个方法的 `_used` 列表示实测评估次数。以下每行统计 120 个案例与预算组合，按最终 HPWL 与同排序、同预算上限的独立择优结果比较。

| 候选排序 | 最多轮数 | 接力顺序 | 更低 | 持平 | 更高 |
| --- | ---: | --- | ---: | ---: | ---: |
| guided | 1 | 移动→交换 | 115 | 5 | 0 |
| guided | 1 | 交换→移动 | 117 | 1 | 2 |
| guided | 2 | 移动→交换 | 114 | 4 | 2 |
| guided | 2 | 交换→移动 | 113 | 2 | 5 |
| host | 1 | 移动→交换 | 94 | 21 | 5 |
| host | 1 | 交换→移动 | 102 | 15 | 3 |
| host | 2 | 移动→交换 | 95 | 6 | 19 |
| host | 2 | 交换→移动 | 106 | 6 | 8 |

**把阶段数相同的单算法作为参照。** 在 `guided` 两轮的 120 组里，分别运行纯移动和纯交换，事后取较低的 HPWL。与此参照相比，先交换再移动有 68 组更低、1 组持平、51 组更高。先移动再交换有 36 组更低、4 组持平、80 组更高。事后取较好结果需要分别运行两次，不能当作一次调用即可获得的成绩。

从仓库根目录执行以下 PowerShell 命令，可重新生成四份原始报告及汇总。若已激活虚拟环境，可直接把 `$Python` 设为 `'python'`。

```powershell
$Python = '.\.venv-agent\Scripts\python.exe'
$Cases = @('--case','cases/toy/connected_groups.json',
           '--case','cases/toy/blocked_channel.json',
           '--case','cases/toy/connected_groups_variant.json')
$Budgets = 1..40
foreach ($Order in 'guided','host') {
    foreach ($Rounds in 1,2) {
        $OutputFile = "runs/algorithm_combiner/relay/$Order-$Rounds.json"
        & $Python examples/run_algorithm_combiner.py @Cases --compare-relay --order $Order --rounds $Rounds --budget @Budgets --seed 7 --output $OutputFile | Out-Null
        if ($LASTEXITCODE) { throw "Experiment failed for $Order-$Rounds" }
    }
}
& $Python research/algorithm_combiner/verify_relay.py
if ($LASTEXITCODE) { throw 'Replay failed' }
git diff --no-index --ignore-cr-at-eol -- research/algorithm_combiner/relay-v0.2.csv runs/algorithm_combiner/relay/summary.csv
```

## 验收记录

- [核验脚本](verify_relay.py)不调用组合器或排序逻辑。它按输入、预算和配置核对覆盖范围，逐段检查父布局、动作来源、宿主重放结果、支出与最终布局。共检查 5247 个接力阶段，重放了其中 4588 次接受的动作，含单算法多阶段对照。它不重新搜索未被保留的候选，不能证明全局最优。
- 独立重复完整扫描，两次汇总文件逐字节一致。与之前留存的 720 条 V0.1 记录逐条比较，除计时外全部字段一致。
- 本地通过 165 项 Python 和 70 项 Node.js 测试，以及工作台语法检查。新增 [11 项 Python 测试](../../tests/test_algorithm_relay.py)覆盖双向重放、拒绝回退、预算、重复请求、空候选、错误记录和命令行对照。新增 [2 个工作台接力用例](../../ic-workbench/test/combiner.test.mjs)，脚本模拟模型决策，实际执行工具加载、桌面桥接、宿主评估及存档。未调用在线模型或远程 iEDA。
- 本次只测量教学布局的宏中心加权半周长线长（HPWL）。变体与原例相关，不同预算也共享候选前缀，胜负计数不能解释成独立样本上的成功概率。评估上限不包含排序耗时。实验不支持对真实布线、时序、功耗或面积作结论。

后续可让算法依据每次评估带来的改善调整分配。在新的输入和多个种子上，同时与两种固定顺序及同阶段数的单算法比较，保留相同评估上限、实际支出和运行时间记录。
