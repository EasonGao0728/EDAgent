# EDA-PD-05：利用率 / 长宽比 / Halo 参数扫描与阶段早停判据标定

> 负责人：汤彬武（4. 物理设计与知识库） ｜ 计划截止：`2027-01-31` ｜ 状态：离线 36 组扫描矩阵、PD-04 预检、安全护栏调度器与首版历史早停标定已就绪（实测执行待服务器 `/home` ≥ 20 GB 且 `lxq_intern` 空闲后一键 `--execute`）

## 一键复现（纯本地 0 写入）
```powershell
cd D:\YT\SRTP-EDA\EDA-PD-05
py -3 .\scripts\run_all.py
```

## 磁盘解锁后发跑命令
```powershell
py -3 .\src\sweep_runner.py --check-gates
py -3 .\src\sweep_runner.py --execute
```
