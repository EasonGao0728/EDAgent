#!/usr/bin/env python3
"""Pull detached trial receipts from ~/pd01/ablation/det_holdout_v1/ on office & refresh PD-07 reports."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import deterministic_holdout_ablation as dha  # noqa: E402


def sync_from_office(ssh_host: str = "office") -> dict:
    probe = r'''
import json, pathlib, subprocess
root = pathlib.Path.home() / "pd01/ablation/det_holdout_v1"
status_p = root / "detached_status.json"
status = json.loads(status_p.read_text(encoding="utf-8")) if status_p.is_file() else {"state": "NO_STATUS"}
du = subprocess.run("du -sm ~/pd01 | awk '{print $1}'", shell=True, capture_output=True, text=True).stdout.strip()
avail = subprocess.run("df -BG --output=avail /home | tail -1", shell=True, capture_output=True, text=True).stdout.strip()
receipts = {}
for p in sorted(root.glob("DET-*/trial_receipt.json")):
    try:
        r = json.loads(p.read_text(encoding="utf-8"))
        # Skip old loader/DIEAREA failures from early smoke test
        if r.get("status") == "FAIL_FLOORPLAN" and (r.get("elapsed_wall_seconds") or 0) < 0.5:
            continue
        receipts[p.parent.name] = r
    except Exception:
        pass
print(json.dumps({"status": status, "pd01_mb": du, "home_avail": avail, "receipts": receipts}, ensure_ascii=False))
'''
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", ssh_host, "tr -d '\\r' | python3 -"],
        input=probe,
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"SSH sync failed ({proc.returncode}): {(proc.stderr or proc.stdout)[-400:]}")
    data = json.loads(proc.stdout)

    trials_dir = ROOT / "runs/deterministic_holdout_v1/trials"
    trials_dir.mkdir(parents=True, exist_ok=True)
    plan_by_id = {it["trial_id"]: it for it in dha.build_trial_plan()}

    for tid, rec in data["receipts"].items():
        if tid not in plan_by_id:
            continue
        item = plan_by_id[tid]
        merged = {
            "trial_id": tid,
            "case_id": item["case_id"],
            "holdout_tier": item["holdout_tier"],
            "rtl_family": item["rtl_family"],
            "policy_id": item["policy_id"],
            "label_zh": item["label_zh"],
            "source_ref": item["source_ref"],
            "params": item["params"],
            "drc_violations": None,
            "wns_ns": None,
            "tns_ns": None,
            **{k: v for k, v in rec.items() if k not in {"case_id", "params"}},
        }
        (trials_dir / f"{tid}.json").write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    valid = []
    for it in dha.build_trial_plan():
        p = trials_dir / f"{it['trial_id']}.json"
        if p.is_file():
            d = json.loads(p.read_text(encoding="utf-8-sig"))
            if d.get("status") not in {"BLOCKED_BY_SAFETY_GATE", "SSH_EXEC_ERROR"}:
                valid.append(d)

    snap = dha.summarize_results(valid, planned_count=20)
    dha.DEFAULT_JSON_OUT.write_text(json.dumps(snap, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    dha.DEFAULT_MD_OUT.write_text(dha.render_markdown_report(snap), encoding="utf-8")
    return {
        "remote_state": data["status"].get("state"),
        "remote_current": data["status"].get("current"),
        "remote_updated_at": data["status"].get("updated_at"),
        "remote_note": data["status"].get("note", ""),
        "home_avail": data["home_avail"],
        "pd01_mb": data["pd01_mb"],
        "completed_trials": snap["completed_trials"],
        "planned_trials": snap["planned_trials"],
        "es03b_ood_evaluation": snap["es03b_ood_evaluation"],
    }


if __name__ == "__main__":
    print(json.dumps(sync_from_office(), ensure_ascii=False, indent=2))
