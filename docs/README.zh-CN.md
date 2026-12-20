# 在自己的电脑上运行 EDAgent

EDAgent 的工作台和主 Agent 在 Windows 上运行，Linux 服务器执行 iEDA。第一次使用可以选择已登记的 SWERV 设计。它有 6,777 个标准单元和 3 个 SRAM 宏，能在已配置的研究服务器上从映射网表跑到布线 DEF 和抽象 GDS。

## 安装工作台

在 Windows 上安装带启动器的 Python 3.11+、Node.js 24+（含 npm）和 Windows OpenSSH 客户端。[下载源码 ZIP](https://github.com/EasonGao0728/EDAgent/archive/refs/heads/main.zip)，解压后双击 **Open EDAgent.cmd**。首次启动会安装项目依赖并打开浏览器，再次双击会复用当前工作台。使用已授权的远端算力时，用户的电脑无需安装 Linux、WSL 或 Docker。

如果 Windows 提示下载的脚本未经签名，可以通过 Git 克隆官方仓库，再从克隆目录双击启动器。受组织管理的电脑请遵循本单位的脚本策略。

开发者也可以安装 Git，从 PowerShell 运行以下命令。

```powershell
git clone https://github.com/EasonGao0728/EDAgent.git
cd EDAgent
py -3 -m venv .venv-agent
.\.venv-agent\Scripts\python.exe -m pip install -e ".[chatgpt]"
npm.cmd ci --ignore-scripts
npm.cmd start
```

保持终端运行，打开[本地工作台](http://127.0.0.1:4173/)。按照界面中的模型连接指引填写服务地址、协议、模型 ID 和 API 密钥，选择支持工具调用的模型。以后在同一个目录运行 `npm.cmd start` 即可再次启动。

## 运行完整案例

1. 使用管理员提供的 SSH 别名，把 `ssh -o BatchMode=yes eda-worker id -u` 中的 `eda-worker` 换成该别名，确认返回本账号的 UID。在 PowerShell 中设置 `$env:EDAGENT_REMOTE_PROFILE = "$env:USERPROFILE\.edagent\worker.json"`，指向自己的工作台连接配置，再在同一窗口启动工作台。案例目录可用配置中的 `benchmark_root` 指定。全新安装默认关闭远程执行，独立部署还需匹配的原生工具、案例包和工艺库。[部署说明](DEPLOYMENT.md)
2. 服务器在线后，新建对话，打开「选择现有案例」，将任务类型筛为「完整后端」，选中 `swerv_nangate45`。
3. 在对话中输入「请从映射网表运行这个 SWERV 案例的完整后端，保留三个 SRAM 宏，交付布线 DEF、版图预览和 DRC 报告。」
4. 从当前任务查看布局、时钟树、布线和后续检查。打开交付卡片，核对宏数量、DEF 回读、GDS 验证和剩余 DRC。当前公开目录列出 50 个设计，其中 5 个已登记完整后端入口。逐项状态见[案例矩阵](CASE_MATRIX.md)。

「自定义输入案例」会列出映射网表、工艺及单元 LEF、匹配的 Liberty、SDC 和案例元数据要求。完整后端目前按登记输入包验证。

## 本地教学实验

[多算法组合 V0.1 开发记录与复现步骤](../research/algorithm_combiner/README.md)介绍如何用同一份布局比较邻域移动和宏交换。在仓库根目录运行 `python examples/run_algorithm_combiner.py` 即可生成两个教学案例的 JSON 报告。该实验不需要账号或远程执行环境。

[V0.2 固定顺序接力实验](../research/algorithm_combiner/RELAY.md)让下一种算法从上一阶段保留的布局继续优化。运行 `python examples/run_algorithm_combiner.py --compare-relay --rounds 2` 可比较两种先后顺序、独立择优和单算法对照。工作台的教学工具 `mp_combine` 通过 `mode=relay` 启用接力。

[V0.3 自适应调度与消融实验](../research/algorithm_combiner/ADAPTIVE.md)按近期每次评估带来的改善分配移动和交换预算。运行 `python examples/run_algorithm_combiner.py --adaptive --budget 40`，或在独立教学会话中设置 `mp_combine` 的 `mode=adaptive`。默认仍为同起点独立择优。

[V0.3.1 探索预算与验证记录](../research/algorithm_combiner/SCHEDULER.md)检验在连接排序下缩短探索批量的效果。运行 `python examples/run_algorithm_combiner.py --adaptive --policy budget_aware`，原序下自动沿用 V0.3。

[V0.4 连接分区与邻区联合优化](../research/algorithm_combiner/REGIONS.md)提供跨区网络冲突案例。运行 `python examples/run_algorithm_combiner.py --regional --case cases/toy/coupled_rows.json --region-size 2`，或在工作台用 `mode=regional`。每个动作按整图合法性与线长验收。

[方向三 V0.3 共享网络修正](../research/placement_rules/SHARED.md)在 [V0.2 局部试摆与规则提炼](../research/placement_rules/LOCAL.md) 的基础上改进了交换排序，并让不同规则复用试摆结果。运行 `python research/placement_rules/run_rule.py --case cases/toy/blocked_channel.json --budget 8 --out runs/rule-demo-v03` 可离线试用。输出目录须为新路径。

[方向三 V0.4 多步试摆](../research/placement_rules/ITERATIVE.md)将同一条冻结规则用于连续改善。运行 `python research/placement_rules/run_rule.py --mode iterative --case cases/toy/blocked_channel.json --budget 8 --out runs/rule-demo-v04`，查看 8 次总预算内的逐步决策。省略 `--mode iterative` 保留原来的单快照模式。

## 工具测评（建议性）

评测子 agent 度量生成算法工具的**质量、效率与代价**，输出建议性报告（run 目录下的 `tool-evaluation.json` / `.md`）。它不改变交付与验收：验收权始终在宿主评估器，LLM 判断也会被宿主规则钳制。

报告汇总三层证据：

1. **快照代理**：候选只在 Windows AppContainer 沙箱中执行；受信任的宿主评估器在冻结的请求快照上计算宏中心 HPWL 与合法性。
2. **代价核算**：模型调用数、prompt/output token 与墙钟时间取自留存的响应记录；沙箱耗时与「每 1% 改进的 token」由记录推导，不做估算。
3. **原生单阶段回放**：只读纳入服务器上已评审的实验回执，并对候选 DEF 重新哈希核验。例如已记录的 AES met3 实验在冻结 308-net 邻域内 DRC 从 3876 升到 5266，报告如实展示回退，不晋升、不改生产产物。

交付的工具只在请求快照上测试过。**跨设计泛化**是另一次显式复测：在另一个设计快照上只读测量，不修改主设计；认证按复测记录给出，宏作用域不匹配会如实记录为能力缺口。

```powershell
# 生成建议性报告（不调用模型、不执行原生工具）
.\.venv-agent\Scripts\python.exe -m macro_agent evaluate runs\generalization-demo

# 追加一次建议性 LLM 判断（宿主规则钳制每条结论）
.\.venv-agent\Scripts\python.exe -m macro_agent evaluate runs\generalization-demo --judge

# 在另一个设计快照上复测已交付工具
.\.venv-agent\Scripts\python.exe -m macro_agent generalize runs\generalization-demo <tool_id> --case cases\toy\connected_groups_variant.json
```

### 工具测评与算法演化

在「工具测评 → 全流程调度」选择案例。逐阶段选择已登记的工具，点击「运行服务器全流程」。工作台冻结配置，显示服务器作业编号。关闭浏览器后，桌面调度进程继续执行。返回「最近调度」查看已验收的阶段、连接同一作业或取消剩余流程。普通网表案例按服务器当前准入运行至布线 DEF、网表与抽象 GDS。

打开「工具测评 → 全流程调度」，选择 **Sky130 双 SRAM**。布局输入、宏单元布局、标准单元布局、布局检查、详细布线、DRC 与连通检查、时序与功耗分析均可逐项选择服务器上的 iEDA 或 Innovus。点「运行服务器全流程」提交配置。已有实验的 iMP、iPL 版本也可用于对应的布局阶段。其他案例保留各自的输入、阶段和已登记工具。

如果某一步失败，点「从失败阶段重试」。工作台会建立新的运行记录，核验前面各步的 DEF 和报告哈希，只执行余下阶段。阶段表标出「已核验沿用」并保留原始失败记录。iPower 报告记录显式设置的 0.1 翻转率和活动来源。

每个阶段读取前一步的设计。测评报告提供布线 DEF 和逐阶段回执，其中包含实际工具、执行时间、输入与输出 DEF 哈希及原生报告哈希。iSTA / iPower 使用单元延时诊断和无矢量功耗，Innovus 分析选项使用布线后 RC 提取。比较 DRC 时请使用同一个检查器及规则范围。

存档协议仍使用原有测量工具，保留历史算法版本之间的可比性。

「算法演化」使用和「工具测评 → 布局工具测评」相同的服务器目录、种子和测评器。选择案例、宏种子和标准单元种子，设定 1 至 20 轮并点击「开始演化」。每个子代的谱系节点都链接到独立测评报告。无硬宏案例跳过宏阶段。历史实验保留原始选代目标、提案与回执。

短期反思读取本任务双亲的实测结果。交叉测评完成后才生成精英变异，下一轮继续读取这次反馈。长期经验仅在独立任务完成后入库，每个任务贡献一次。工作台按测量协议、工艺和硬宏规模归集优于、持平和劣于本任务种子的结果。调度者可选择经验中的种子复测。未来的新工具生成器可以读取 `GET /api/lab/evolution/knowledge?case=<case>` 返回的策略、反例与来源任务。经验存在外部记录中，模型权重保持原样。

iBench 布局优化从已核验的 DEF 副本开始。基准中的硬宏可重新布局，标准单元阶段再固定宏坐标，并验证其余固定实例与顶层引脚。服务器优先核对端点、固定实例与合法性，布局综合分按原生引脚 HPWL 45%、Steiner 估计 35%、峰值密度 20% 对所选种子归一化。双 SRAM 布线后协议保留自己的门槛与多指标评分。两种分数分别比较。登记布局输入表示可以发起试验，每个候选仍须实际完成测评。目录也会显示缺失输入、工艺授权和多层设计的状态。

对接自己的双 SRAM 环境时，在桌面和 worker 上准备哈希匹配的 `cases/sky130_sram_pair` 工艺、网表和时序输入。worker 需要相邻的 `bp-multi-official-build-v1/{source,build}`（原始 iEDA 源码、CMake 编译数据库、静态库及 Ninja 链接配方）、已配置的 iEDA 运行时和有许可的 Innovus。将已验证的输入 DEF、config、script 和 readback.tcl 按原目录结构放在 worker 的 `qualification-evidence/placement-fixtures/sky130_sram_pair`。运行账户通过 worker 的 `environments/remote-server.json` 配置。程序校验种子、输入、布局版本和测量协议。

将已有的完整布线后实验档案及原始父档放在桌面 `runs/`，或在已配置环境中用 `python -m macro_agent.placement_maker continue-ppa runs/<实验名> --rounds 3` 初始化，再用 `python -m macro_agent.placement_maker evolve runs/<实验名>` 通过现有本地提案模型迭代。同一档案中的版本应由同一测量协议产生。工艺库、商业工具和个人运行结果由部署方提供。

边界：快照指标是宏中心 HPWL 代理，不是布线后 PPA；原生证据只覆盖一个已评审的单阶段邻域，不是全芯片；跨设计认证只对所复测的快照有效。详见报告自带的 limitations 段落。

## 两人协作与 Pull Request

`main` 用来保存双方已评审、能运行的版本。你和伙伴都按功能开分支，例如 `feature/placement-evolution`。PR 是从源分支向目标分支提出的一次合并请求。在同一源分支继续提交并推送，GitHub 会把改动追加到原 PR。

1. 开始独立任务前，运行 `git switch main` 和 `git pull --ff-only`，再运行 `git switch -c feature/<功能名>`。代码在项目的 Git 检出目录中提交，实验网表、私有工艺库和大体积运行产物留在工作目录或服务器。
2. 提交本地改动后，用 `git push -u origin feature/<功能名>` 发布分支。在 GitHub 新建 PR，选择自己的分支作为源、`main` 作为目标，说明用什么案例和测试验证了什么结果。
3. 对方查看 **Files changed**、测试状态和案例回执，然后选择 **Approve** 或 **Request changes**。发生冲突时，作者在自己的功能分支运行 `git fetch origin` 和 `git merge origin/main`，解决冲突、测试并普通推送。原 PR 会随之更新。
4. 合并并验证后，删除已合并的功能分支，下一项任务从更新后的 `main` 起步。当两个未合并功能互相依赖时，可以临时建 `integration/...` 联调。先合入依赖，再合后续功能。若保留了嵌套分支的提交历史，后一个 PR 只需评审剩余差异。

只有仓库维护者需要设置主分支保护。两人项目可要求一位其他成员批准，并让 Linux 与 Windows 检查都通过。[GitHub 的分支协作说明](https://docs.github.com/en/get-started/using-github/github-flow)

[原始架构图](images/agent-architecture.png) · [三个开发阶段](../README.md#development-roadmap) · [验收记录](QUALIFICATION.md)
