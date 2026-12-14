#!/usr/bin/env python3
"""Read-only server evidence hash & date collector for E3/E3.5.
Writes ZERO bytes on the server; prints JSON metadata for every cited receipt file.
"""
import hashlib
import json
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path

SR = Path("/home/lxq_intern/ibench-demo/main-agent-remote-v1")
TZ = timezone(timedelta(hours=8))

REL_PATHS = [
    # sky130_sram_pair
    "cases/sky130_sram_pair/manifest.json",
    "qualification-evidence/tool-ieda_imp_sram_pair.json",
    "qualification-evidence/tool-ieda_ipl_sram_pair.json",
    "macro_agent/macro_stages.py",
    # tinyram
    "cases/ibench/tinyram/manifest.json",
    "cases/ibench/tinyram/qualification.json",
    "runs/bringup-tinyram/attempt-sn1ydmy_/progress.json",
    "runs/remote-dd07d4706ec85d914e6a4d10/task.json",
    "runs/remote-dd07d4706ec85d914e6a4d10/acceptance.json",
    # swerv_nangate45
    "cases/ibench/swerv_nangate45/manifest.json",
    "runs/remote-ba81f7bdbfebcf944da30462/task.json",
    "runs/remote-ba81f7bdbfebcf944da30462/acceptance.json",
    "macro_agent/case_readiness.py",
    "macro_agent/swerv_backend.py",
    "macro_agent/aes_transforms.py",
    # bp_fe
    "runs/structural-bp_fe/import.json",
    "runs/bringup-bp_fe/attempt-n62jgv8t/manifest.json",
    "runs/bringup-bp_fe/attempt-n62jgv8t/floorplan-evidence.json",
    "runs/bringup-bp_fe/attempt-n62jgv8t/macro_placement-evidence.json",
    "runs/bringup-bp_fe/attempt-n62jgv8t/logs/macro_placement.log",
    "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/manifest.json",
    "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/floorplan-evidence.json",
    "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/macro_placement-evidence.json",
    "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/placement-evidence.json",
    "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/validation.json",
    "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/cts-evidence.json",
    "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/routing-evidence.json",
    "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/logs/routing.log",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    avail = subprocess.check_output(["bash", "-c", "df -BG --output=avail /home | tail -1"], text=True).strip()
    pd01_du = subprocess.check_output(["bash", "-c", "du -sh ~/pd01"], text=True).strip()

    files = {}
    for rel in REL_PATHS:
        p = SR / rel
        if p.is_file():
            st = p.stat()
            files[rel] = {
                "path": str(p),
                "exists": True,
                "bytes": st.st_size,
                "date": datetime.fromtimestamp(st.st_mtime, TZ).strftime("%Y-%m-%d"),
                "sha256": sha256_file(p),
            }
        else:
            files[rel] = {"path": str(p), "exists": False, "bytes": None, "date": None, "sha256": None}

    print(json.dumps({
        "collected_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "server_disk_avail": avail,
        "server_pd01_du": pd01_du,
        "files": files,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
