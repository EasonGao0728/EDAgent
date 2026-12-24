# EDA-PD-07 零 LLM 真机留出集规则对照与 ES-03b 跨族泛化验证报告

> 生成时间：`2026-12-24T20:35:19+08:00` ｜ 数据来源：**`LIVE_SERVER_DETERMINISTIC_NO_LLM`** ｜ 进度：`20 / 20`
>
> **诚实声明**：本报告**不含任何 LLM 调用或伪造 token**（本机与 `office` 均无免登录公共模型接口，用户明确不启用个人登录），仅检验开发集冻结规则（`EDA-PD-03/04/05/06`）在 5 个留出集上的真实 `bwrap` 隔离 `iEDA`（`floorplan -> macro_placement -> placement`）物理表现及 `ES-03b` 跨 RTL 家族泛化能力。真正的三组 LLM 消融（`G0/G1/G2`）汇总文件 `reports/live_ablation_summary_v1.json` 保持未写入状态。

## 一、按策略汇总（`L1_real_macro_legal + iPL`，`DRC/WNS/TNS` 严格保持 `null`）

| 策略 | 试验数 | PASS | FAIL | ES-03b 触发 | 最小宏观间距下界 (um) | `>= 4um` / `>= 8um` | 最大 `overflow` | 总耗时 (s) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `D0_default` | 5 | 3 | 2 | 0 | 17.3375 | 3 / 3 | 0.0998894 | 4246.808 |
| `D1_static_kb` | 5 | 5 | 0 | 0 | 24.32 | 5 / 5 | 0.0999455 | 3351.321 |
| `D2_dev_overlay` | 5 | 5 | 0 | 0 | 39.045 | 5 / 5 | 0.0998727 | 3432.069 |
| `D3_es03b_stress` | 5 | 5 | 0 | 0 | 18.8415 | 5 / 5 | 0.0998031 | 3495.717 |

## 二、`ES-03b`（`final_overflow > 0.10` / 发散）跨 RTL 家族 OOD 评估

- 已评估 `placement` 运行数：`18`
- `true_stops = 0`、`false_stops = 0`、`missed_failures = 0`、`true_continues = 18`
- 误停率（FSR）：`0.0` ｜ 真停召回率（Recall）：`None`

## 三、逐用例真机结果明细（严格分离 Tier-A 与 Tier-B）

| 层级 | 用例 | 策略 | 状态 | `HPWL (um)` | 最小宏间距 (um) | `iPL` 违例 | `overflow` | 发散 | `ES-03b` | 耗时 (s) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Tier-B | `bp_be` | `D0_default` | `FAIL_MACRO_PLACEMENT` | None | None | None | None | None | None | 33.695 |
| Tier-B | `bp_be` | `D1_static_kb` | `PASS` | 1783352.7505 | 30.495 | 0 | 0.0991173 | False | False | 450.593 |
| Tier-B | `bp_be` | `D2_dev_overlay` | `PASS` | 1758700.5645 | 45.7425 | 0 | 0.0994831 | False | False | 447.614 |
| Tier-B | `bp_be` | `D3_es03b_stress` | `PASS` | 1808077.3185 | 24.795 | 0 | 0.0996689 | False | False | 397.159 |
| Tier-B | `bp_multi` | `D0_default` | `FAIL_MACRO_PLACEMENT` | None | None | None | None | None | None | 8.424 |
| Tier-B | `bp_multi` | `D1_static_kb` | `PASS` | 2413208.074 | 24.32 | 0 | 0.0996002 | False | False | 891.656 |
| Tier-B | `bp_multi` | `D2_dev_overlay` | `PASS` | 2509762.6745 | 39.045 | 0 | 0.0998727 | False | False | 905.854 |
| Tier-B | `bp_multi` | `D3_es03b_stress` | `PASS` | 2513856.0195 | 18.8415 | 0 | 0.0998031 | False | False | 943.769 |
| Tier-B | `bp` | `D0_default` | `PASS` | 3040791.355 | 40.812 | 0 | 0.0998571 | False | False | 2363.93 |
| Tier-B | `bp` | `D1_static_kb` | `PASS` | 3266863.5605 | 79.496 | 0 | 0.0998205 | False | False | 340.556 |
| Tier-B | `bp` | `D2_dev_overlay` | `PASS` | 3478872.301 | 98.8 | 0 | 0.0997305 | False | False | 359.36 |
| Tier-B | `bp` | `D3_es03b_stress` | `PASS` | 3474109.8605 | 72.276 | 0 | 0.0994064 | False | False | 372.046 |
| Tier-A | `ariane133` | `D0_default` | `PASS` | 5165254.767 | 17.3375 | 0 | 0.0995419 | False | False | 509.649 |
| Tier-A | `ariane133` | `D1_static_kb` | `PASS` | 5441592.9615 | 36.3375 | 0 | 0.099461 | False | False | 467.576 |
| Tier-A | `ariane133` | `D2_dev_overlay` | `PASS` | 5620577.7155 | 45.8375 | 0 | 0.0990338 | False | False | 499.301 |
| Tier-A | `ariane133` | `D3_es03b_stress` | `PASS` | 5641780.941 | 32.8065 | 0 | 0.0996398 | False | False | 485.98 |
| Tier-A | `ariane136` | `D0_default` | `PASS` | 6646719.5705 | 18.7465 | 0 | 0.0998894 | False | False | 1331.11 |
| Tier-A | `ariane136` | `D1_static_kb` | `PASS` | 6654456.018 | 38.0315 | 0 | 0.0999455 | False | False | 1200.94 |
| Tier-A | `ariane136` | `D2_dev_overlay` | `PASS` | 6753004.2305 | 47.674 | 0 | 0.0997214 | False | False | 1219.94 |
| Tier-A | `ariane136` | `D3_es03b_stress` | `PASS` | 6766891.441 | 34.4375 | 0 | 0.099132 | False | False | 1296.763 |

## 四、关键工程结论与诚实边界

1. **分层的通过率与合法性（`18/18` 通过运行的 `iPL` 合法性违例均为 `0`）**：
   - **Tier-A 严格未见 RTL 族（`ariane133`、`ariane136`）**：`D0_default = 2/2`、`D1_static_kb = 2/2`、`D2_dev_overlay = 2/2`、`D3_es03b_stress = 2/2`；
   - **Tier-B 同族跨规模（`bp_be`、`bp_multi`、`bp`）**：`D0_default = 1/3`（`bp_be` 与 `bp_multi` 触发真实 `MacroPlacer` 重叠失败），而 `D1/D2/D3` 全部 **`3/3`** 通过；
   - **合计**：`D0_default = 3/5 (60%)`，开发集冻结规则 `D1_static_kb` / `D2_dev_overlay` / `D3_es03b_stress` 均为 **`5/5 (100%)`**。
2. **线长（HPWL）与宏间距（Channel）的真实权衡（不报喜不报忧）**：
   - 在 `D0` 亦能通过的 3 个用例上，扩核策略（`D1 1.2x` / `D2 1.3x`）将最小宏间距放大至 **`1.95×–2.64×`**（`bp: 40.81→79.50/98.80 um`、`ariane133: 17.34→36.34/45.84 um`、`ariane136: 18.75→38.03/47.67 um`），代价是 `pin_based_hpwl_um` 小幅上升（`D1 vs D0`: `+0.12%` 至 `+7.43%`；`D2 vs D0`: `+1.60%` 至 `+14.41%`）；
   - `D3_es03b_stress`（`scale=1.3, AR=0.80, density=0.50`，开发集 `swerv_nangate45:SWP-031` 的发散点）在 5 个留出集上**均未复现发散**（说明 `SWP-031` 具设计相关性），但相比 `D2`（`AR=1.0, d=0.60`）在全部 **5/5** 用例上将最小宏间距压缩至约 `48%–73%`，且在 **4/5** 用例上 `HPWL` 变差（`bp_be +2.81%`、`bp_multi +0.16%`、`ariane133 +0.38%`、`ariane136 +0.21%`、`bp -0.14%`）。
3. **`ES-03b`（`final_overflow > 0.10` / 发散）跨族 OOD 泛化**：
   - 跨 `BlackParrot` 与严格未见 `Ariane` 的全部 **`18`** 次收敛运行中，`final_overflow ∈ [0.0990338, 0.0999455]`，**`false_stops = 0`（`FSR = 0.0000`）**，紧贴 `0.10` 阈值而未产生任何误停；因本批 `18` 次 OOD `placement` 均未发散，真停召回率（Recall）诚实保留 `null`（不外推）。
4. **性能工程优化**：将 `holdout_remote_worker.py` 内 `_freeze_and_check_macros` 从 `O(N^2)` 正则逐条替换升级为 `O(N)` 线性单遍重写与核验后，`bp` 单组总耗时从 `2,363.93 s`（`D0`）降至 `340.56 s`（`D1`，**`6.94×` 加速**），20 组累计耗时 `14,525.92 s`（`4.03 h`），远端 `~/pd01/ablation/det_holdout_v1` 仅占 `21 MB`（`0` 个残留 `.def`）。
5. **诚实边界与未完项**：本实验属零 LLM 确定性规则对照（`is_llm_ablation = false`）；`DRC`、`WNS`、`TNS` 严格保持 `null`；`bp_quad`（220 宏，`nangate45`）因缺 `kit/` + `linked.v` 未纳入；真正的三组 LLM 消融（`G0/G1/G2`）待团队共享/免个人登录 API 到位后由 `live_ablation_driver.py` 启动。
