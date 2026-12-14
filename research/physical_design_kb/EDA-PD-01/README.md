# EDA-PD-01「设计数据与物理基线」复现包

> 负责人：汤彬武 ｜ 板块：4. 物理设计与知识库 ｜ 工作区：`D:\YT\SRTP-EDA\EDA-PD-01\`

## 目录结构

- `docs/`：人读版指导书（`.docx`）与 AI 执行规程（`.md`）
- `scripts/`：全部可复跑脚本（默认对办公室服务器零写入纯只读）
- `data/inputs/`：4 个含宏案例输入冻结与 SHA-256 清单（`pd01-inputs-v1`）
- `data/profile/`：4 个含宏案例静态物理特征与双次复算哈希（`pd01-profile-v1`）
- `data/matrix/`：40 格可运行阶段矩阵、卡点清单与全量问题日志
- `data/roundtrip/`：4 个案例 DEF 回读三层验证记录（`pd01-roundtrip-v1`）
- `reports/`：汇总报告、CSV、飞书验收记录、第 1 期双周报告与 `SHA256SUMS.txt`
- `logs/run_log.md`：每步执行时间、磁盘余量与检查门记录

## 前置条件

- Windows 本机已安装 Python 3.11+（`py -3`）
- SSH 免密别名 `office` 可用：`ssh -o BatchMode=yes office "id -u"` 返回 `1015`

## 一键复跑命令（在 `D:\YT\SRTP-EDA\EDA-PD-01` 下执行）

```powershell
# E0：环境、磁盘与部署版本核查
Get-Content -Raw .\scripts\e0_env_check.sh | ssh -o BatchMode=yes office "tr -d '\r' | bash -s"

# E1：4 案例输入冻结与目录哈希比对（服务器零写入）
py -3 .\scripts\run_e1.py

# E2：静态物理特征提取 + 两遍独立复算哈希校验（服务器零写入）
py -3 .\scripts\run_e2.py

# E3 & E3.5：40 格可运行阶段矩阵、卡点清单与飞书验收记录（服务器零写入）
py -3 .\scripts\run_e3.py

# E4（只读 L1 + L3 + 门禁检查，服务器零写入）
py -3 .\scripts\run_e4.py

# E4-L2（仅当服务器可用磁盘 >= 20 GB 且 lxq_intern 无其他 iEDA 进程时允许执行）
py -3 .\scripts\run_e4.py --run-l2
```

## 校验和核对

所有数据与报告产出的 SHA-256 见 `reports/SHA256SUMS.txt`。
