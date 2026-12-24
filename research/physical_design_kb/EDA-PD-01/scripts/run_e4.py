#!/usr/bin/env python3
"""Local driver for EDA-PD-01 Step E4 (DEF roundtrip consistency).
Usage:
  py -3 scripts/run_e4.py           # Read-only L1 + L3 + L2 gate check (0 server writes)
  py -3 scripts/run_e4.py --run-l2  # Also execute L2 native iEDA roundtrip if safety gates pass
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"D:\YT\SRTP-EDA\EDA-PD-01")
OUT_DIR = ROOT / "data" / "roundtrip"
REP_PATH = ROOT / "reports" / "def_roundtrip_report.md"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-l2", action="store_true")
    ap.add_argument("--preflight-only", action="store_true", help="Read-only remote path & runtime check (0 local or server writes)")
    args = ap.parse_args()

    remote_script = (ROOT / "scripts" / "e4_roundtrip_remote.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    if args.preflight_only:
        remote_cmd = "python3 - --preflight-only"
    elif args.run_l2:
        remote_cmd = "python3 - --run-l2"
    else:
        remote_cmd = "python3 -"
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=25", "office", remote_cmd],
        input=remote_script,
        text=True,
        capture_output=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        print("REMOTE ERROR:", proc.stderr, file=sys.stderr)
        sys.exit(proc.returncode)

    data = json.loads(proc.stdout)
    if args.preflight_only:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        if not data.get("all_preflight_checks_passed"):
            sys.exit(1)
        return
    gates = data["preflight_gates"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    REP_PATH.parent.mkdir(parents=True, exist_ok=True)

    print(f"Server disk avail: {gates['disk_avail_str']} | ~/pd01: {gates['pd01_du']} | active iEDA procs: {gates['active_ieda_proc_count']}")
    print(f"L2 safety gates allowed: {gates['l2_allowed']} | reasons: {gates['blocked_reasons']}")
    print("-" * 100)

    l1_pass = 0
    l2_pass = 0
    l3_pass = 0
    md = [
        "# EDA-PD-01 DEF 回读一致性验证报告（E4）",
        "",
        f"> 检查时间：{data['cases'][0]['collected_at']} ｜ 服务器磁盘可用：`{gates['disk_avail_str']}` ｜ `~/pd01`：`{gates['pd01_du']}` ｜ 本账号活跃 iEDA 进程数：`{gates['active_ieda_proc_count']}`",
        "",
        "## 一、三层校验总览",
        "",
        "| 案例 | 样本 DEF（阶段） | L1 解析自洽 | L2 原生 iEDA 回读 | L3 已有服务器回读证据 | 组件数 / 线网数 / DBU |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
    ]

    for c in data["cases"]:
        cid = c["case_id"]
        (OUT_DIR / f"{cid}.roundtrip.json").write_text(json.dumps(c, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        l1 = c["l1_parse_consistency"]
        l2 = c["l2_native_roundtrip"]
        l3 = c["l3_existing_readback"]
        if l1["status"] == "PASS":
            l1_pass += 1
        if l2["status"] == "PASS":
            l2_pass += 1
        if l3["status"] == "PASS":
            l3_pass += 1

        def_name = Path(l1["def_a_path"]).name if l1.get("def_a_path") else "—（服务器无保留 DEF）"
        s = l1.get("summary") or {}
        comp_str = f"{s.get('components','-')} / {s.get('nets','-')} / {s.get('units_dbu_per_micron','-')}" if s else "—"
        md.append(f"| **{cid}** | `{def_name}` | `{l1['status']}` | `{l2['status']}` | `{l3['status']}` | {comp_str} |")
        print(f"{cid:18s} | L1={l1['status']:13s} | L2={l2['status']:22s} | L3={l3['status']:8s} | {comp_str}")

    md += [
        "",
        "## 二、L1 与 L3 核验明细（零写入实测）",
        "",
    ]
    for c in data["cases"]:
        cid = c["case_id"]
        l1 = c["l1_parse_consistency"]
        l3 = c["l3_existing_readback"]
        md.append(f"### {cid}")
        if l1["status"] == "PASS":
            md.append(f"- **L1（`read_def` 双次独立解析 + section 计数校验）**：`PASS`，`def_a` = `{l1['def_a_path']}`（`{l1['def_a_bytes']}` B，SHA-256 `{l1['def_a_sha256'][:16]}...`），两次解析规范化哈希完全一致（`{l1['parse_run1_sha256'][:16]}...`）。")
        else:
            md.append(f"- **L1**：`{l1['status']}`（{l1.get('reason','')}）")
        md.append(f"- **L3（已有回读回执）**：`{l3['status']}`，`readback_equal={l3.get('readback_equal')}`，证据：`{l3.get('evidence_path')}`（SHA-256 `{(l3.get('evidence_sha256') or '')[:16]}...`）——{l3.get('scope','')}")
        md.append("")

    md += [
        "## 三、L2（沙箱原生 `def_init -> def_save`）当前门禁与一键补跑命令",
        "",
        f"- **门禁状态**：`l2_allowed={gates['l2_allowed']}`；当前拦截原因：`{gates['blocked_reasons']}`。",
        "- **规程说明**：硬约束要求服务器可用磁盘 ≥ 20 GB 且 `lxq_intern` 下无其他在途 iEDA 进程方可启动原生沙箱。待管理员清理磁盘且共用作业结束后，运行以下单条命令即可自动执行 L2、校验差异并清理临时 `B.def`：",
        "",
        "```powershell",
        "cd D:\\YT\\SRTP-EDA\\EDA-PD-01",
        "py -3 .\\scripts\\run_e4.py --run-l2",
        "```",
    ]
    REP_PATH.write_text("\n".join(md) + "\n", encoding="utf-8")
    print("-" * 100)
    print(f"E4 SUMMARY: L1_PASS={l1_pass}/3 retained DEFs | L2_PASS={l2_pass}/3 ({'BLOCKED_SAFE' if not gates['l2_allowed'] else 'RAN'}) | L3_PASS={l3_pass}/4")
    print(f"Report saved: {REP_PATH}")


if __name__ == "__main__":
    main()
