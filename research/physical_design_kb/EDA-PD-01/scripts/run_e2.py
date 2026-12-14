#!/usr/bin/env python3
"""Local runner for EDA-PD-01 Step E2.
Runs pd01_profile.py TWICE over SSH (zero server writes), verifies identical deterministic
SHA-256 (excluding collected_at), writes data/profile/<case_id>.profile.json and
reports/physical_profile_summary.csv.
"""
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"D:\YT\SRTP-EDA\EDA-PD-01")
PROF_DIR = ROOT / "data" / "profile"
CSV_PATH = ROOT / "reports" / "physical_profile_summary.csv"


def run_once(script_text: str) -> dict:
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=25", "office", "python3 -"],
        input=script_text,
        text=True,
        capture_output=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        print("REMOTE ERROR:", proc.stderr, file=sys.stderr)
        sys.exit(proc.returncode)
    return json.loads(proc.stdout)


def canonical_hash(profile: dict) -> str:
    clone = dict(profile)
    clone.pop("collected_at", None)
    blob = json.dumps(clone, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def main():
    script_text = (ROOT / "scripts" / "pd01_profile.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    print("Running pd01_profile.py (Run 1/2)...")
    r1 = run_once(script_text)
    print("Running pd01_profile.py (Run 2/2)...")
    r2 = run_once(script_text)

    PROF_DIR.mkdir(parents=True, exist_ok=True)
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)

    map1 = {p["case_id"]: p for p in r1["profiles"]}
    map2 = {p["case_id"]: p for p in r2["profiles"]}

    rows = []
    all_repro = True
    all_null_have_reason = True

    print(f"Server disk avail: {r2['server_disk_avail']} | ~/pd01: {r2['server_pd01_du']}")
    print("-" * 100)
    for cid in ("sky130_sram_pair", "tinyram", "swerv_nangate45", "bp_fe"):
        p1, p2 = map1[cid], map2[cid]
        h1, h2 = canonical_hash(p1), canonical_hash(p2)
        repro = (h1 == h2)
        if not repro:
            all_repro = False

        for k, v in p1["metrics"].items():
            if v["value"] is None and not v.get("reason"):
                all_null_have_reason = False

        p1["repeatability"] = {"run1_sha256": h1, "run2_sha256": h2, "identical": repro}
        out_path = PROF_DIR / f"{cid}.profile.json"
        out_path.write_text(json.dumps(p1, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        m = p1["metrics"]
        print(
            f"{cid:18s} | mode={p1['source_mode'][:16]:16s} | inst={m['instances']['value']:6d} | "
            f"macros={m['hard_macros']['value']:2d} | core={m['core_area']['value']:10.1f} um2 | "
            f"macro_ratio={m['macro_area_ratio']['value']:.4f} | nom_util={m['nominal_utilization']['value']:.4f} | "
            f"nets={m['nets']['value']:5d} (p95={m['net_degree_p95']['value']}, max={m['net_degree_max']['value']}) | "
            f"mm_nets={m['macro_macro_shared_nets']['value']:4d} | repro={repro} ({h1[:12]})"
        )
        if "adapted_1p6x_nominal_utilization" in m:
            print(
                f"   -> 1.6x adapted core={m['adapted_1p6x_core_area']['value']:.1f} um2 | "
                f"macro_ratio={m['adapted_1p6x_macro_area_ratio']['value']:.4f} | "
                f"nom_util={m['adapted_1p6x_nominal_utilization']['value']:.4f} | "
                f"std_util_excl={m['adapted_1p6x_stdcell_util_excl_macro']['value']:.4f}"
            )

        rows.append({
            "case_id": cid,
            "source_mode": p1["source_mode"],
            "top": p1["top"],
            "instances": m["instances"]["value"],
            "stdcells": m["stdcells"]["value"],
            "hard_macros": m["hard_macros"]["value"],
            "stdcell_area_um2": m["stdcell_area"]["value"],
            "macro_area_um2": m["macro_area"]["value"],
            "core_area_um2": m["core_area"]["value"],
            "macro_area_ratio": m["macro_area_ratio"]["value"],
            "nominal_utilization": m["nominal_utilization"]["value"],
            "stdcell_util_excl_macro": m["stdcell_util_excl_macro"]["value"],
            "adapted_1p6x_core_area_um2": m.get("adapted_1p6x_core_area", {}).get("value", ""),
            "adapted_1p6x_nominal_utilization": m.get("adapted_1p6x_nominal_utilization", {}).get("value", ""),
            "nets": m["nets"]["value"],
            "net_degree_p50": m["net_degree_p50"]["value"],
            "net_degree_p95": m["net_degree_p95"]["value"],
            "net_degree_max": m["net_degree_max"]["value"],
            "macro_pin_nets_total": m["macro_pin_nets"]["value"]["total"],
            "macro_macro_shared_nets": m["macro_macro_shared_nets"]["value"],
            "clock_count": len(m["clock_statements"]["value"]),
            "timing": "null",
            "congestion": "null",
            "power": "null",
            "repeatability_sha256": h1,
            "repeatability_identical": repro,
        })

    with CSV_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    print("-" * 100)
    print(f"CSV saved: {CSV_PATH}")
    print("E2 GATE:", "PASS" if (all_repro and all_null_have_reason and len(rows) >= 3) else "FAIL")


if __name__ == "__main__":
    main()
