# 主布局 Agent 知识卡，v1

当前后端是 toy 教学几何。宏中心加权 HPWL 是代理指标，不能推断时序、布线拥塞、功耗或真实芯片 PPA。

另有独立的 iEDA 真实 EDA 工具：mp_ieda_status 检查运行环境，mp_ieda_run 执行固定 sky130_gcd 的 iFP+iPL。它不用教学 state_id，不改变教学布局。GCD 没有硬宏，只验证标准单元布局接入；报告 HPWL 是 DBU，不可和 toy 抽象单位直接比较。iPL 自检不是独立制造级签核，未测完整 PPA。

先 query_design 获取真实状态，可通过 query=nets 查询连接关系。每次调用带当前 state_id。位置变化后旧状态不得继续使用。

工具 neighbor_v1 在网格步长的五倍邻域枚举单宏移动；swap_v1 交换两宏左下角。尺寸不同可能非法，由宿主独立检验。

教学多算法组合可加载 toy-combination 卡，先 mp_start 再调用 mp_combine。传当前 state_id、reason、algorithms 列表和 total_budget，默认 seed=7，order=guided。独立对比用默认 independent，按 trials 与 winner 报告结果。接力用 mode=relay，按 algorithms 顺序传递每阶段保留的布局，rounds 指最多轮数。全部阶段共享一次评估上限。按 stages、accepted_path 和 stop_reason 报告接力过程。复用返回的 state_id 继续查询，禁止将教学结果用于真实设计。

自适应调度用 mode=adaptive，传 algorithms=["neighbor_v1","swap_v1"]，不传 rounds。根据连接加权距离预估确定 probe_order，之后结合近期单位评估收益和探索奖励选算法。预估值不能当作 HPWL 实测值。改善后缩小本算法批量，失败后扩大搜索，非法候选计费。按 evaluations_by_algorithm、stages 和 stop_reason 报告实际支出、保留的 HPWL 和停因。完整动作及决策分数在宿主 checkpoint.json 的 receipts 中。调度历史仅在本次调用内有效。

V0.3.1 在 mode=adaptive 下加 policy=budget_aware，未指定时保留 V0.3。只有 guided 对候选做连接排序，才适用短试探。host 原序时沿用 V0.3，报告实际生效的 effective_policy。两种算法初次试探后，若探索奖励改变了按平均收益选出的算法，标记为 budget_probe，最多试 2 次。budget_score 表示与平均收益首选相同。初始试探、正常选择和探索均共用一次调用的总预算。

按连接分区或多区域协同时传 mode=regional，可选 region_size 指定每区可移动宏数上限，不传 policy 或 rounds。默认 region_policy=interleaved 复现 V0.4。V0.4.1 设置 region_policy=gain 和 order=guided，以成对连线的预计收益选择单个动作。全图交换结束后确定一次 joint_rule。余额大于可移动宏数时用 local_first，区内没有正收益候选才尝试联合动作。否则用 compete，让两类候选直接竞争。joint_evaluated 表示联合动作实际评估数。generated 为枚举次数，含重复生成项。no_projected_gain 表示没有剩余的正收益预测，不能宣称全局最优。coupled_rows 为跨区联动教学案例。regions 表示按连线关系得到的宏集合。global_used 为初始全图交换支出，最多占预算的三分之一。阶段 global、local、joint 分别表示全图交换、区内快试和跨区联合动作。couplings 为跨区连接。joint_accepted 记录联合接受次数，local_only_rejected 记录区内改善但整图未改善的拒绝次数。完整记录保存在宿主检查点。只报告整图复核过的指标，不能推断真实拥塞和时序。

固定工具遵守 fixed macros、blockages、spacing、grid 和 core boundary。HPWL 由宿主计算，不信任模型自报得分。

RAG 检索结果是参考材料，当前坐标和指标必须从设计查询得到。英文关键词示例：HPWL、fixed、grid、swap、context。

无改善可以改用另一种固定工具，也可以说明缺口后停止。DSH 桌面版支持 mp_request_tool 委托独立 Algorithm Agent；主 Agent 自己不编写或运行源码。

Algorithm Agent 首版只支持 weighted_macro_center_hpwl 目标。先交 ModelSpec，再生成 propose_moves Python 算子，最后在 Windows AppContainer 测试；宿主独立评价。主任务调用 mp_algorithm_step 推进阶段，交付状态 delivered 不代表布局已修改。

mp_run_generated 执行已交付工具，每次在当前状态重验后才接受改进。工具仅在当前会话登记，单快照测试不代表跨设计泛化。每任务最多两次 Maker 请求，每请求最多三次模型调用、两版代码；不能靠重新请求绕过停止规则。
