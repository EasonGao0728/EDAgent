# 多算法组合 V0.1 开发记录

物理设计文件接口预研见 [V0.5 双宏 LEF / DEF 候选与回读](DEF_PREVIEW.md)。样例使用简化输入，生产接入仍待验证。

后续版本见 [V0.2 固定顺序接力](RELAY.md)、[V0.3 自适应调度](ADAPTIVE.md)、[V0.3.1 探索预算与复验](SCHEDULER.md)、[V0.4 连接分区与邻区联合优化](REGIONS.md) 和 [V0.4.1 区域收益调度](REGIONAL_GAIN.md)。下文保留独立择优模式的原始记录。

2026 年 12 月 16 日 · 基于 `cdb4322` · 本地分支 `feature/multi-algorithm-combination-v0.1`

同一个布局分别交给邻域移动和宏交换，两种策略共用评估预算。程序从宿主判定合法且严格改善的候选中选出加权 HPWL 最低的一个。两个验收案例分别选中了不同策略。小预算下，提前按网络连接排序有时能更快找到好候选，也有漏选的情况。

## V0.1.1 工作台接入

2026 年 12 月 16 日在 V0.1 提交 `59c72fd` 上接入教学工具。保留该版本组合算法及实验数据。在加载本分支源码的工作台中新建空会话，不附加设计文件、不选择服务器案例。模型连接可用时，可以发送下面的请求。

> 请在教学案例 connected_groups 上，用多算法组合工具从同一布局比较邻域移动和宏交换。总预算 40 次，种子 7，采用连接加权排序。请报告每种策略的合法率、加权 HPWL、耗时和最终选择，结束教学任务。

1. 使用 `mp_tools_search` 检索“教学宏布局 多算法组合”，或用 `mp_tools_load` 加载 `toy-combination`。也可从 `teaching-toy` 访问组合工具。
2. `mp_start` 接受 `connected_groups` 或 `blocked_channel`。用它返回的当前 `state_id` 调用一次 `mp_combine`。以下为参数示例，调用前需替换状态标识。

```json
{
  "state_id": "<mp_start 返回值>",
  "reason": "同一起点对比两类教学布局策略",
  "algorithms": ["neighbor_v1", "swap_v1"],
  "total_budget": 40,
  "seed": 7,
  "order": "guided"
}
```

3. 从 `trials` 和 `winner` 读取结果。实际评估上限取请求值、当前会话剩余额度和单次上限三者的最小值。只扣除实际评估次数，重复提交相同调用编号和参数会复用收据。旧布局标识会返回 `stale_state`。使用返回的新标识执行 `mp_finish`。教学会话保留 `checkpoint.json`，换案例或从初始布局重跑时请新建会话。

可在 Windows、Node.js 24+ 和项目 Python 虚拟环境下离线验证。首次运行前需按仓库锁文件安装 Node 依赖。仓库根目录执行以下命令。

```powershell
.\.venv-agent\Scripts\python.exe -m unittest tests.test_combiner_host tests.test_dsh_main tests.test_algorithm_combiner
node --test ic-workbench/test/combiner.test.mjs
```

本地 28 项 Python 测试和 3 项工作台组合测试通过。工作台测试包括检索、输入隔离、两例工具调用、收据计数和结束状态。模型的动作由离线测试脚本提供，使用真实工作台调度、Python 宿主和评测器，不证明联网模型会自主选对工具。两例的桌面桥接测试需要 `.venv-agent/Scripts/python.exe`，缺少时会显示跳过。该工具仅处理指定教学布局，未接入真实物理设计流程。

## V0.1 验收结果

使用 Python 3.12.10 在 Windows 本地运行。每个案例的总评估上限为 40，种子为 7，采用默认加权排序。两个案例都枚举了两种算子的全部一步动作。目标为教学宏中心加权半周长线长（HPWL），单位为 `abstract_units`，越低越好。

| 案例 | 初始值 | 移动最优值 | 交换最优值 | 选中动作 | 改善率 | 评估次数 | 总耗时 |
| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| connected_groups | 2145 | 2053 | **2037** | 交换 d 和 e 的左下角坐标 | 5.03% | 40/40 | 5.066 ms |
| blocked_channel | 1157 | **1107** | 1108 | large 从 (70, 50) 左移到 (65, 50) | 4.32% | 30/40 | 3.091 ms |

| 案例 | 策略 | 已评估 | 合法数 | 改善数 | 合法率 | 策略耗时 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| connected_groups | neighbor_v1 | 30 | 30 | 10 | 100% | 3.560 ms |
| connected_groups | swap_v1 | 10 | 10 | 3 | 100% | 1.222 ms |
| blocked_channel | neighbor_v1 | 24 | 24 | 9 | 100% | 2.324 ms |
| blocked_channel | swap_v1 | 6 | 6 | 3 | 100% | 0.615 ms |

[两次验收的原始 JSON](reference.json)含父布局摘要、每种策略的最佳改善动作、最终布局摘要和指标。耗时为一次运行的计时，策略耗时包括生成、排序和评估，总耗时还包含公共准备与选择。文件读写不计入总耗时，机器负载会影响结果。实验没有调用模型或远程 EDA 后端。

## 如何运行

在仓库根目录打开 PowerShell。需要 Python 3.11 或更高版本，无需安装额外依赖。若使用系统 Python，可将第一行替换为 `$Python = 'python'`。

```powershell
$Python = '.\.venv-agent\Scripts\python.exe'
$Demo = 'examples\run_algorithm_combiner.py'
& $Python $Demo
& $Python -m unittest discover -s tests -p test_algorithm_combiner.py -v
```

默认运行两个验收案例，输出到 `runs/algorithm_combiner/report.json`。指定 `--algorithms swap_v1` 可只试交换，`--order host` 可保留原始枚举顺序。再次写入同名报告会替换原文件。

复现[54 行对照结果](comparison.csv)和完整扫描时，沿用上面的变量，依次运行以下命令。

```powershell
$Cases = @('--case','cases/toy/connected_groups.json',
           '--case','cases/toy/blocked_channel.json',
           '--case','cases/toy/connected_groups_variant.json')
& $Python $Demo @Cases --compare --budget 2 8 40 --seed 7 --output runs/algorithm_combiner/comparison.json
$Budgets = 1..40
& $Python $Demo @Cases --compare --budget @Budgets --seed 7 --output runs/algorithm_combiner/sweep.json
& $Python research/algorithm_combiner/verify_sweep.py
```

每个 JSON 旁会生成同名 CSV。运行目录由 Git 忽略，分支保存两例验收 JSON 和三档预算的对照 CSV。重跑时可核对 `parent_state_id`、`state_id`、策略、指标与评估次数，耗时允许波动。

## 组合接口与选择规则

```python
from macro_agent.adapters.toy import load_case
from macro_agent.algorithm_combiner import combine

case = load_case("cases/toy/connected_groups.json")
selected, report = combine(
    case, ["neighbor_v1", "swap_v1"], total_budget=8, seed=7, order="guided"
)
print(report["winner"], report["after"]["weighted_hpwl"])
```

1. **冻结起点。** [核心模块](../../macro_agent/algorithm_combiner.py)用现有 `validate_case` 复制和校验输入，再为每个算子复制独立快照。调用 [dsh_host.candidates](../../macro_agent/dsh_host.py) 生成动作。宿主始终从同一个父布局执行评估，单个候选的结果不会改动其他候选的起点。
2. **确定试跑次序。** `host` 按算子原顺序取候选。`guided` 对每个宏计算相连网络上其他端点的加权平均位置，包括固定宏和端口。每条网的权重平分给其他端点，避免大扇出网络仅靠端点数占优。缓存每条网的坐标和，扣掉当前端点就能求其余端点的均值，避免构造全连接点对。
3. **筛选并分配预算。** 按动作前后到上述位置的加权曼哈顿距离变化排序，优先尝试距离缩短较多的动作。交换时合计两个宏的变化。分数相同的动作使用独立的局部随机数流破同分，种子由用户种子和算法名组成。每种策略最多留存总预算大小的候选池。按传入顺序轮流分配评估名额，某种策略耗尽后，其余策略继续分配。预算为 25 时，首例的移动和交换分别得到 15 和 10 次。
4. **宿主裁决。** [evaluate](../../macro_agent/evaluator.py) 和 [geometry](../../macro_agent/geometry.py) 负责检查固定宏、作用域、网格、边界、重叠、间距和阻挡，并计算整图指标。交换一次提交两个坐标。每次评估都扣一个名额，含非法动作。改善必须大于宿主阈值 `1e-9`。同分先选改动宏数较少的动作，策略内部再按布局摘要、策略之间再按算法名确定顺序。
5. **返回与回退。** `selected` 是独立的布局对象。`report.trials` 记录各策略的生成量、评估量、合法率、改善数、错误分布和最佳改善动作。若合法候选都较差，`best_legal_weighted_hpwl` 保留实测值，`after_weighted_hpwl` 保留基线。零预算、无候选、全非法、无严格改善分别记录原因，`winner` 为 `null`。没有评估时合法率为 `null`，初始 HPWL 为零时相对改善率为 `null`。不合法的输入或配置直接报错。

预算单位是宿主候选评估次数。`guided` 会先扫描所有一步动作，`generated` 可能大于 `evaluated`。预处理成本随网络端点总数线性增长，交换枚举量随可移动宏数量呈平方增长。当前教学适配器最多支持 100 个宏。小预算下评估次数相同也可能消耗不同的墙钟时间。

## 对照实验与反例

每个案例使用同一个父布局和种子。移动单独运行、交换单独运行、两者共享预算三种方式各测原始顺序与加权排序，共六组。单策略独享总预算，组合策略共用同样的上限。候选耗尽可以提前结束。下表为预算为 8 时各组保留的 HPWL。

| 案例 | 原序移动 | 加权移动 | 原序交换 | 加权交换 | 原序组合 | 加权组合 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| connected_groups | 2053 | 2053 | 2129 | 2037 | 2080 | 2037 |
| blocked_channel | 1107 | 1107 | 1108 | 1108 | 1107 | 1107 |
| connected_groups_variant | 2553 | 2503 | 1953 | 1953 | 1991 | 1991 |

**一次反例。** 变体中单独交换可用 8 次评估，找到 1953。组合给交换分了 4 次，结果为 1991。固定份额会挤占更有效策略的试跑机会。完整扫描还表明，第二个案例在预算为 3 或 4 时原序组合更好。缓存的目标位置无法完整反映交换后两个端点同时改变带来的包围盒变化。

**完整预算扫描。** 每个案例测试 1 到 40 的所有整数上限，合计 720 次运行。下表只比较两种组合排序。首次命中指首次达到两种算子全部一步候选中的最优值。

| 案例 | 加权更优 | 持平 | 加权更差 | 原序首次命中 | 加权首次命中 |
| --- | ---: | ---: | ---: | ---: | ---: |
| connected_groups | 19 | 21 | 0 | 20 | 6 |
| blocked_channel | 2 | 36 | 2 | 3 | 5 |
| connected_groups_variant | 5 | 33 | 2 | 12 | 10 |

在 120 组同预算比较中，加权组合对原序组合为 26 胜、90 平、4 负。若事后取两种加权单策略各自独享预算时的较优值，加权组合有 106 组持平、14 组较差。这个事后参照需要先分别运行两种策略。各档预算使用同一批候选的不同前缀，不能视作独立随机试验。变体只改变布局与网权，不能充当独立物理设计。

## 验证记录与下一步

- [14 项新增测试](../../tests/test_algorithm_combiner.py)通过，覆盖策略隔离、硬预算、非法动作计费、同分、回退、种子重放、全量与截断对照及命令行输出。已加入 `.github/workflows/check.yml` 的 Python 检查步骤。
- 本地另通过 136 项已有 Python 测试和 16 项 Node.js 测试。范围涵盖仓库持续集成列出的 Python 用例、教学宿主、反馈控制和三组 DSH 测试。Windows 临时路径过长时，在测试进程中将 `TMPDIR` 指向仓库的 `runs`。两项真实 AppContainer 测试在外层沙箱之外单独通过，保留 EDAgent 自身隔离。未运行全套工作台安装或远程流程。
- [独立核验脚本](verify_sweep.py)核对 720 份结果的覆盖范围、父布局、动作来源、预算和选择，并用宿主重放了 921 个各策略保留的改善动作（含跨预算重复动作）。抽查缺失、重复、预算、动作、最终赢家和父布局摘要异常，六种情况均被拒绝。
- 结果仅适用于 `toy_macro_center_proxy`。未测真实引脚线长、布线、时序、功耗、拥塞或 DRC，未接入生产 Dispatcher。V0.2 可把选中布局作为下一轮父布局，扣除已用预算，比较两种固定接力顺序。后续按收益动态分配、分区协调和真实宏接入分别验证。生成算法需先经已有沙箱，再把候选交回宿主。
