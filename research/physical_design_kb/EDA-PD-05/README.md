# EDA-PD-05：利用率 / 长宽比 / Halo 参数扫描与阶段早停判据标定

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 计划截止：`2027-01-31` ｜ 状态：**100% 完成**（`2026-12-23` 已完成 `36/36` 真机 `bwrap` 参数扫描、`v1` 实测早停再标定及独立候选判据 `ES-03b` `v2` 验证：`PASS=33 / ABORT=2 / FAIL=1`，`352.68 s`；`v2` 保持 `FSR=0.0000` 并将真停召回从 `0.6667` 提升至 `1.0000`，冻结 `v1` 基线字节不变）

## 一键复现（纯本地 0 服务器写入）
```powershell
cd research/physical_design_kb/EDA-PD-05
py -3 -B .\scripts\run_all.py
```

## 核心报告与产物
- 真机扫描与早停再标定：[reports/EDA-PD-05_真机扫描与早停再标定报告.md](reports/EDA-PD-05_真机扫描与早停再标定报告.md)、[reports/sweep_results_live.json](reports/sweep_results_live.json)、[reports/early_stop_calibration_live.json](reports/early_stop_calibration_live.json)
- `ES-03b`（`v2`）独立实证验证：[reports/EDA-PD-05_ES03b早停判据v2独立验证报告.md](reports/EDA-PD-05_ES03b早停判据v2独立验证报告.md)、[data/sweep_overflow_live.json](data/sweep_overflow_live.json)、[src/early_stop_v2.py](src/early_stop_v2.py)、[reports/early_stop_calibration_v2_es03b.json](reports/early_stop_calibration_v2_es03b.json)
- 离线首版历史标定与脚手架：[reports/EDA-PD-05_离线扫描与早停标定脚手架报告.md](reports/EDA-PD-05_离线扫描与早停标定脚手架报告.md)、[reports/early_stop_calibration_v1.json](reports/early_stop_calibration_v1.json)（冻结锁保护）

## 门禁复核与续跑命令
```powershell
py -3 .\src\sweep_runner.py --check-gates
py -3 .\src\sweep_runner.py --execute
```
