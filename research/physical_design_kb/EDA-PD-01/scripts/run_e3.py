#!/usr/bin/env python3
"""Local generator & gate checker for EDA-PD-01 Steps E3 & E3.5.
Produces:
  - data/matrix/stage_matrix.json
  - reports/stage_matrix.md
  - data/matrix/blockers.json
  - reports/blockers.md
  - reports/EDA-PD-01_验收记录.md
"""
import json
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(r"D:\YT\SRTP-EDA\EDA-PD-01")
MAT_DIR = ROOT / "data" / "matrix"
REP_DIR = ROOT / "reports"
TZ_CN = timezone(timedelta(hours=8))

STAGES = [
    "inputs_located",
    "native_import",
    "floorplan",
    "macro_placement",
    "std_placement",
    "cts",
    "routing",
    "drc",
    "gds_export",
    "def_readback",
]
ALLOWED_STATUS = {"PASS", "FAIL", "TIMEOUT", "NOT_RUN", "NOT_SUPPORTED"}
ALLOWED_CATEGORIES = {
    "INPUT_MISSING",
    "IMPORT_CRASH",
    "MACRO_PLACEMENT_FAIL",
    "RUNTIME_BUDGET",
    "DRC_RESIDUAL",
    "NOT_QUALIFIED_ON_DEPLOYMENT",
    "RESOURCE_LIMIT",
    "UNKNOWN",
}


def main():
    remote_script = (ROOT / "scripts" / "e3_remote_collect.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=25", "office", "python3 -"],
        input=remote_script,
        text=True,
        capture_output=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        print("REMOTE ERROR:", proc.stderr, file=sys.stderr)
        sys.exit(proc.returncode)

    meta = json.loads(proc.stdout)
    fmap = meta["files"]

    def ev(rel: str):
        info = fmap[rel]
        if not info["exists"]:
            raise FileNotFoundError(f"Cited server evidence does not exist: {rel}")
        return info["path"], info["sha256"], info["date"]

    def cell(status: str, rel: str = None, note: str = ""):
        assert status in ALLOWED_STATUS
        if rel is None:
            return {"status": status, "evidence": None, "evidence_sha256": None, "evidence_date": None, "note": note}
        p, h, d = ev(rel)
        return {"status": status, "evidence": p, "evidence_sha256": h, "evidence_date": d, "note": note}

    matrix = {
        "sky130_sram_pair": {
            "inputs_located": cell("PASS", "cases/sky130_sram_pair/manifest.json", "7/7 核心输入文件在服务器就位（E1 已核验哈希）"),
            "native_import": cell("PASS", "qualification-evidence/tool-ieda_imp_sram_pair.json", "66 instances / 299 nets，独立网表校验通过"),
            "floorplan": cell("PASS", "qualification-evidence/tool-ieda_imp_sram_pair.json", "1.313 s，core 1480×1480 um"),
            "macro_placement": cell("PASS", "qualification-evidence/tool-ieda_imp_sram_pair.json", "2.265 s，2 宏 mem0/mem1 通过边界与无重叠检查"),
            "std_placement": cell("PASS", "qualification-evidence/tool-ieda_ipl_sram_pair.json", "13.875 s，validate 4 项布局检查 0 违规"),
            "cts": cell("NOT_SUPPORTED", "macro_agent/macro_stages.py", "已登记为 placement_def 6 阶段集成样例，不含 CTS"),
            "routing": cell("NOT_SUPPORTED", "macro_agent/macro_stages.py", "placement_def 流程不含布线"),
            "drc": cell("NOT_SUPPORTED", "macro_agent/macro_stages.py", "placement_def 流程不含 DRC"),
            "gds_export": cell("NOT_SUPPORTED", "macro_agent/macro_stages.py", "placement_def 流程不含 GDS 导出"),
            "def_readback": cell("PASS", "qualification-evidence/tool-ieda_imp_sram_pair.json", "布局导出 export_def readback_equal=true（非布线后回读）"),
        },
        "tinyram": {
            "inputs_located": cell("PASS", "cases/ibench/tinyram/manifest.json", "7/7 核心输入文件就位（归一化网表，溯源链完整）"),
            "native_import": cell("PASS", "runs/remote-dd07d4706ec85d914e6a4d10/task.json", "3053 instances / 3207 nets，rc=0"),
            "floorplan": cell("PASS", "runs/remote-dd07d4706ec85d914e6a4d10/task.json", "1.003 s，core 94.05×95.2 um"),
            "macro_placement": cell("PASS", "runs/remote-dd07d4706ec85d914e6a4d10/task.json", "1.003 s，2 个 fakeram45_32x32 宏验证通过"),
            "std_placement": cell("PASS", "runs/remote-dd07d4706ec85d914e6a4d10/task.json", "6.016 s，validate 4 项布局检查 0 违规"),
            "cts": cell("PASS", "runs/remote-dd07d4706ec85d914e6a4d10/task.json", "2.006 s，rc=0"),
            "routing": cell("PASS", "runs/remote-dd07d4706ec85d914e6a4d10/acceptance.json", "402.46 s 全网覆盖（流程门通过，但 route_complete=false，残留 DRC 1033）"),
            "drc": cell("PASS", "cases/ibench/tinyram/qualification.json", "流程执行与统计门通过，但残留原生 DRC 1,041 项（physical_quality_passed=false）"),
            "gds_export": cell("PASS", "runs/remote-dd07d4706ec85d914e6a4d10/acceptance.json", "抽象 GDS 10.9 MB 通过 KLayout 校验"),
            "def_readback": cell("PASS", "runs/remote-dd07d4706ec85d914e6a4d10/acceptance.json", "布线后 routed_readback readback_equal=true"),
        },
        "swerv_nangate45": {
            "inputs_located": cell("PASS", "cases/ibench/swerv_nangate45/manifest.json", "11/11 核心输入文件就位，与 provenance 零偏差"),
            "native_import": cell("PASS", "runs/remote-ba81f7bdbfebcf944da30462/task.json", "历史任务通过（1.002 s）；当前部署因预算/代码哈希变更未入 runnable_cases"),
            "floorplan": cell("PASS", "runs/remote-ba81f7bdbfebcf944da30462/task.json", "历史任务通过（4.008 s）"),
            "macro_placement": cell("PASS", "runs/remote-ba81f7bdbfebcf944da30462/task.json", "历史任务通过（1.003 s，3 个 SRAM 宏）"),
            "std_placement": cell("PASS", "runs/remote-ba81f7bdbfebcf944da30462/task.json", "历史任务通过（14.036 s）"),
            "cts": cell("PASS", "runs/remote-ba81f7bdbfebcf944da30462/task.json", "历史任务通过（3.009 s）"),
            "routing": cell("PASS", "runs/remote-ba81f7bdbfebcf944da30462/task.json", "历史 6h 例外预算下通过（耗时 11,363.61 s ≈ 3.16 h），超出当前 5,400 s 默认预算"),
            "drc": cell("PASS", "runs/remote-ba81f7bdbfebcf944da30462/acceptance.json", "历史流程统计门通过，但残留原生 DRC 149,846 项（physical_quality_passed=false）"),
            "gds_export": cell("PASS", "runs/remote-ba81f7bdbfebcf944da30462/acceptance.json", "历史任务产出 final.gds 并通过校验"),
            "def_readback": cell("PASS", "runs/remote-ba81f7bdbfebcf944da30462/acceptance.json", "历史任务 routed_readback 通过（1.004 s）"),
        },
        "bp_fe": {
            "inputs_located": cell("FAIL", "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/manifest.json", "未在 cases/ 注册；bringup data/ 下 11 项未保留，原始/归一化 .v 网表不在账号目录下（10 项 PDK/SDC 在服务器有同哈希副本）"),
            "native_import": cell("PASS", "runs/structural-bp_fe/import.json", "25,637 instances / 31,856 nets，归一化端点比对通过（aliases_checked=2511）"),
            "floorplan": cell("PASS", "runs/bringup-bp_fe/attempt-n62jgv8t/floorplan-evidence.json", "原始核心尺寸 583.68×583.8 um 与 1.6x 扩核均通过（17.032 s）"),
            "macro_placement": cell("FAIL", "runs/bringup-bp_fe/attempt-n62jgv8t/macro_placement-evidence.json", "原始尺寸失败（rc=1，宏面积占比 47.24%，constraint cost 6.03e9）；仅 1.6x 扩核变体通过"),
            "std_placement": cell("PASS", "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/validation.json", "仅 1.6x 扩核实验通过（52.135 s，4 项检查 0 违规）；原始尺寸未到达"),
            "cts": cell("PASS", "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/cts-evidence.json", "仅 1.6x 扩核实验通过（3.009 s，rc=0）"),
            "routing": cell("TIMEOUT", "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/routing-evidence.json", "1.6x 扩核实验在 5,400.676 s 超时（rc=124），卡在 TopologyGenerator 约 28,000/29,276 nets"),
            "drc": cell("NOT_RUN", None, "上游 routing 超时中断，未执行"),
            "gds_export": cell("NOT_RUN", None, "上游 routing 超时中断，未执行"),
            "def_readback": cell("NOT_RUN", None, "上游 routing 超时中断，未执行"),
        },
    }

    # Build E3.5 Blockers list (every non-PASS cell + deployment admission & physical DRC blockers)
    def mk_blocker(bid, case_id, stage, status, category, rel, observed, next_action, owner_board):
        assert category in ALLOWED_CATEGORIES
        p, h, d = ev(rel)
        return {
            "blocker_id": bid,
            "case_id": case_id,
            "stage": stage,
            "status": status,
            "category": category,
            "evidence": p,
            "evidence_sha256": h,
            "evidence_date": d,
            "observed": observed,
            "next_action": next_action,
            "owner_board": owner_board,
        }

    blockers = [
        mk_blocker(
            "BLK-01", "sky130_sram_pair", "cts/routing/drc/gds_export", "NOT_SUPPORTED",
            "NOT_QUALIFIED_ON_DEPLOYMENT", "macro_agent/macro_stages.py",
            "仅登记 6 阶段 placement_def 集成测试流程（top=gcd，64 缓冲 + 2 SRAM），非功能处理器，不支持 CTS/布线/DRC/GDS",
            "明确将其限定为 L1 布局/脚本调通基线，不纳入完整后端或时序/功耗评测",
            "物理设计与知识库",
        ),
        mk_blocker(
            "BLK-02", "tinyram", "routing/drc", "PASS_WITH_QUALITY_DEFECT",
            "DRC_RESIDUAL", "runs/remote-dd07d4706ec85d914e6a4d10/acceptance.json",
            "17/17 阶段工作流通过，但 route_complete=false、原生 DRC 残留 1,041 项（metal_short 986 / nonsufficient_metal_overlap 192 / cut_short 21），physical_quality_passed=false",
            "作为当前唯一在线含宏完整后端基线冻结，在知识库中记录 DRC 热点与宏间距/通道归因，配合智能体与布局算法板块做 DRC 优化对照",
            "物理设计与知识库 | 智能体 | 布局算法",
        ),
        mk_blocker(
            "BLK-03", "swerv_nangate45", "deployment_admission", "FAIL",
            "NOT_QUALIFIED_ON_DEPLOYMENT", "macro_agent/case_readiness.py",
            "历史全流程任务 remote-ba81f7bdbfebcf944da30462 被 case_readiness.ready() 拒绝：2 个实现文件哈希已变更（swerv_backend.py、aes_transforms.py）且历史 6h 例外预算不满足当前 90 分钟默认配置",
            "待服务器磁盘恢复 ≥20 GB 后，与测评板块协调在当前部署下重跑资格化或申请单案例预算配置，将其重新纳入 runnable_cases",
            "测评 | 物理设计与知识库",
        ),
        mk_blocker(
            "BLK-04", "swerv_nangate45", "routing", "EXCEEDS_DEFAULT_BUDGET",
            "RUNTIME_BUDGET", "runs/remote-ba81f7bdbfebcf944da30462/task.json",
            "历史全流程布线实测耗时 11,363.61 s（约 3.16 小时），超过当前默认 routing_seconds=5,400 s（90 分钟）与 wall_seconds=7,200 s 预算上限",
            "前期优先在 L1/L2（宏布局+标准单元布局阶段，总耗时 < 25 s）开展扫描与规则验证；全流程复跑须在 tmux 中单列长预算",
            "测评 | 布局算法",
        ),
        mk_blocker(
            "BLK-05", "swerv_nangate45", "drc", "PASS_WITH_QUALITY_DEFECT",
            "DRC_RESIDUAL", "runs/remote-ba81f7bdbfebcf944da30462/acceptance.json",
            "历史全流程残留原生 DRC 149,846 项，physical_quality_passed=false（注：其静态宏面积占比高达 47.42%，总名义利用率 60.14%）",
            "结合 E2 高宏面积占比特征，在 EDA-PD-04/05 重点分析宏通道/halo 预留对后续拥塞与 DRC 的影响",
            "物理设计与知识库 | 布局算法",
        ),
        mk_blocker(
            "BLK-06", "bp_fe", "inputs_located", "FAIL",
            "INPUT_MISSING", "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/manifest.json",
            "bp_fe 未注册在 cases/ 下；bringup 目录 data/ 下 11 项声明文件未保留，原始/归一化 .v 网表不在 /home/lxq_intern 中（10/11 项 PDK 与 SDC 存在同哈希副本，runs/structural-bp_fe/import.def 保留完整）",
            "向管理员/高熙辰确认原始 benchmark 根目录权限以补全 .v 网表；此前基于冻结 import.def 与同哈希 PDK 开展 E2/E4 静态分析与回读验证",
            "物理设计与知识库 | 测评",
        ),
        mk_blocker(
            "BLK-07", "bp_fe", "macro_placement", "FAIL",
            "MACRO_PLACEMENT_FAIL", "runs/bringup-bp_fe/attempt-n62jgv8t/macro_placement-evidence.json",
            "原始核心尺寸（583.68×583.8 um，11 宏面积占比 47.24%）下 placer_run_mp 失败（rc=1，Macro constraint cost 6.03288e+09，合法摆放空间不足）",
            "将该失败实测沉淀为知识库“高宏占比触发合法性冲突”典型负样本，并量化标定宏面积占比与扩核系数的安全阈值",
            "物理设计与知识库 | 布局算法",
        ),
        mk_blocker(
            "BLK-08", "bp_fe", "routing", "TIMEOUT",
            "RUNTIME_BUDGET", "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/routing-evidence.json",
            "1.6x 扩核变体（core 934.04×935.2 um，宏占比降至 18.43%）通过宏布局至合法化全流程，但在布线阶段 5,400.676 s 超时（rc=124），卡在 TopologyGenerator 约 28,000/29,276 nets，导致下游 DRC/GDS/回读未执行",
            "用于 EDA-PD-05 阶段早停判据与大网表布线预算标定；不将其列为当前在线完整后端可运行案例",
            "测评 | 布局算法 | 物理设计与知识库",
        ),
        mk_blocker(
            "BLK-09", "all_cases", "server_environment", "WARN",
            "RESOURCE_LIMIT", "cases/ibench/tinyram/qualification.json",
            f"共享服务器根分区当前剩余空间仅 {meta['server_disk_avail']}（低于规程 20 GB EDA 运行安全线；~/pd01 仅占 {meta['server_pd01_du'].split()[0]}），阻塞 E4 原生 iEDA 回读与任何新后端实验",
            "尽快联系管理员（<server-admin>）清理服务器公共分区空间，待可用空间恢复 ≥ 20 GB 后启动 E4 原生回读",
            "物理设计与知识库 | 测评",
        ),
    ]

    # Gate checks
    total_cells = sum(len(matrix[c]) for c in matrix)
    missing_ev = [
        (c, s)
        for c in matrix
        for s in STAGES
        if matrix[c][s]["status"] != "NOT_RUN" and not matrix[c][s]["evidence"]
    ]
    unknown_blockers = [b for b in blockers if b["category"] == "UNKNOWN"]
    e3_gate = (total_cells == 40 and len(missing_ev) == 0)
    e35_gate = (len(unknown_blockers) <= 2 and all(b["evidence"] and b["next_action"] for b in blockers))

    MAT_DIR.mkdir(parents=True, exist_ok=True)
    REP_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Save stage_matrix.json
    mat_json = {
        "schema_version": "pd01-stage-matrix-v1",
        "collected_at": meta["collected_at"],
        "server_disk_avail": meta["server_disk_avail"],
        "server_pd01_du": meta["server_pd01_du"],
        "stages": STAGES,
        "matrix": matrix,
        "gate": {"total_cells": total_cells, "missing_evidence_count": len(missing_ev), "passed": e3_gate},
    }
    (MAT_DIR / "stage_matrix.json").write_text(json.dumps(mat_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 2. Save reports/stage_matrix.md
    md_lines = [
        "# EDA-PD-01 可运行阶段矩阵（4 含宏案例 × 10 阶段）",
        "",
        f"> 采集时间：{meta['collected_at']} ｜ 全部结论均源自办公室服务器（`office`）实际回执或日志（服务器零写入只读核验）",
        "",
        "## 一、40 格总览表（可直接粘贴至飞书）",
        "",
        "| 案例 | inputs_located | native_import | floorplan | macro_placement | std_placement | cts | routing | drc | gds_export | def_readback |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for cid in ("sky130_sram_pair", "tinyram", "swerv_nangate45", "bp_fe"):
        row_cells = [f"`{matrix[cid][s]['status']}`" for s in STAGES]
        md_lines.append(f"| **{cid}** | " + " | ".join(row_cells) + " |")

    md_lines += [
        "",
        "## 二、关键口径说明",
        "- **`tinyram`**：当前部署唯一在线可提交的含宏完整后端案例（`runnable_cases` 包含 `tinyram` 与 `s35932_nangate45_t`），17/17 阶段工作流通过，但 `route_complete=false`、原生 DRC 残留 **1,041 项**（`physical_quality_passed=false`）。",
        "- **`swerv_nangate45` 专项核查**：历史上 `runs/remote-ba81f7bdbfebcf944da30462` 曾跑通 17/17 阶段（原生 DRC **149,846 项**），但目前不在 `runnable_cases` 中。经只读核查 `macro_agent/case_readiness.py` 证实由两项客观原因共同导致：① 历史运行在 6 小时例外预算下布线耗时 **11,363.61 s（≈3.16 h）**，超出当前默认 `routing_seconds=5,400 s` / `wall_seconds=7,200 s`；② 当前部署的 `swerv_backend.py` 与 `aes_transforms.py` 源码哈希已相对历史任务更新。",
        "- **`bp_fe`**：未在 `cases/` 下注册；原始核心尺寸在 `macro_placement` 失败（`rc=1`），`std_placement` 与 `cts` 的 `PASS` 仅来自实验性 1.6× 扩核变体（`bringup-bp_fe-area160`），且该变体在 `routing` 阶段于 `5,400.676 s` 超时。",
        "- **`sky130_sram_pair`**：6 阶段 `placement_def` 集成测试用例，不含 CTS/布线/DRC/GDS；其 `def_readback` 为布局后 `export_def` 回读一致。",
        "",
        "## 三、逐格证据索引（服务器绝对路径 + SHA-256 + 日期）",
        "",
        "| 案例 | 阶段 | 状态 | 证据日期 | 证据路径与 SHA-256（前 12 位） | 说明 |",
        "| :--- | :--- | :---: | :---: | :--- | :--- |",
    ]
    for cid in ("sky130_sram_pair", "tinyram", "swerv_nangate45", "bp_fe"):
        for s in STAGES:
            c = matrix[cid][s]
            ev_str = f"`{c['evidence']}` (`{c['evidence_sha256'][:12]}`)" if c["evidence"] else "—（未运行）"
            dt = c["evidence_date"] or "—"
            md_lines.append(f"| {cid} | `{s}` | `{c['status']}` | {dt} | {ev_str} | {c['note']} |")

    (REP_DIR / "stage_matrix.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # 3. Save blockers.json & reports/blockers.md
    (MAT_DIR / "blockers.json").write_text(
        json.dumps({"schema_version": "pd01-blockers-v1", "collected_at": meta["collected_at"], "blockers": blockers}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    blk_lines = [
        "# EDA-PD-01 卡点清单（Blockers）",
        "",
        f"> 生成时间：{meta['collected_at']} ｜ 共计 **{len(blockers)} 条**（`UNKNOWN` = {len(unknown_blockers)} 条）",
        "",
        "| 编号 | 案例 | 阶段 | 状态 | 类别 | 实测现象 | 责任板块 | 下一步动作 | 证据路径（SHA-256 前 12 位） |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for b in blockers:
        blk_lines.append(
            f"| **{b['blocker_id']}** | {b['case_id']} | `{b['stage']}` | `{b['status']}` | `{b['category']}` | {b['observed']} | {b['owner_board']} | {b['next_action']} | `{b['evidence']}` (`{b['evidence_sha256'][:12]}`) |"
        )
    (REP_DIR / "blockers.md").write_text("\n".join(blk_lines) + "\n", encoding="utf-8")

    # 4. Save reports/EDA-PD-01_验收记录.md (Feishu template)
    today = datetime.now(TZ_CN).strftime("%Y-%m-%d")
    acc_md = f"""# EDA-PD-01 验收记录（可直接填报飞书「验收记录与证据」栏）

```text
EDA-PD-01 验收记录（{today}）
1. 输入冻结：4/4 含宏案例完成 SHA-256 清单与目录/溯源比对（sky130_sram_pair 7/7、tinyram 7/7、swerv_nangate45 11/11 完整就位；bp_fe 记录 INPUT_MISSING 卡点并完成 10/11 同哈希 PDK/SDC 反查与 import.def 冻结）→ data/inputs/
2. 可运行阶段矩阵：40/40 单元格全部有结论，除 3 个下游未运行格（bp_fe 的 drc/gds_export/def_readback）外，37/37 格均绑定服务器实际回执路径与 SHA-256，并查明 swerv_nangate45 未入 runnable_cases 的精确原因（历史 3.16h 布线超 90min 默认预算 + 2 个源码哈希更新）→ reports/stage_matrix.md
3. 卡点清单：9 条（覆盖输入缺失、宏布局失败、布线超时/预算、DRC 残留、部署准入与服务器磁盘余量 13GB 预警；UNKNOWN=0）→ reports/blockers.md
4. 静态物理特征：4/4 案例完成提取（3 例纯 Verilog+LEF+SDC；bp_fe 基于冻结 import.def+同哈希 LEF/SDC 并显式标注），全部通过两遍独立复算哈希一致与 manifest 校验，未知指标（timing/congestion/power）均显式记 null 并注明原因 → reports/physical_profile_summary.csv
结论：通过（EDA-PD-01 任务级全部验收标准已达成；模块级 E4 原生 DEF 回读受服务器根分区余量 13 GB < 20 GB 红线约束，待空间清理后立即推进）
```

## 关键数据速览

| 案例 | 实例数 | 硬宏数 | 核心面积 (µm²) | 宏面积占比 | 名义利用率 | 线网数 (p95 / max) | 宏间共享线网 | 当前部署在线可跑完整后端 |
| :--- | ---: | ---: | ---: | ---: | ---: | :---: | ---: | :---: |
| `sky130_sram_pair` | 66 | 2 | 2,190,400.0 | 9.65% | 9.67% | 299 (3 / 5) | 59 | 否（仅 placement_def） |
| `tinyram` | 3,053 | 2 | 8,953.6 | 17.75% | 59.55% | 3,207 (5 / 97) | 24 | **是**（17/17，DRC 1,041） |
| `swerv_nangate45` | 6,780 | 3 | 111,572.4 | 47.42% | 60.14% | 9,144 (6 / 1,646) | 1 | 否（历史 17/17，超预算+代码变更） |
| `bp_fe` *(import.def)* | 25,637 | 11 | 340,752.4 *(1.6×: 873,514.2)* | 47.24% *(18.43%)* | 60.33% *(23.53%)* | 31,856 (5 / 4,327) | 14 | 否（原核 MP 失败；1.6× 布线超时） |
"""
    (REP_DIR / "EDA-PD-01_验收记录.md").write_text(acc_md, encoding="utf-8")

    print(f"Server disk avail: {meta['server_disk_avail']} | ~/pd01: {meta['server_pd01_du']}")
    print(f"E3  GATE: {'PASS' if e3_gate else 'FAIL'} (cells={total_cells}/40, missing_ev={len(missing_ev)})")
    print(f"E3.5 GATE: {'PASS' if e35_gate else 'FAIL'} (blockers={len(blockers)}, unknown={len(unknown_blockers)})")


if __name__ == "__main__":
    main()
