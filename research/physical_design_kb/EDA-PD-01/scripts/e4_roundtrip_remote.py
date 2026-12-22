#!/usr/bin/env python3
"""Server-side DEF roundtrip checker for EDA-PD-01 Step E4.
Default mode (no --run-l2): PURE READ-ONLY (0 bytes written to server).
  - Runs L1 (read_def(A) twice + structural/section-count/canonical-hash check)
  - Verifies L3 (existing server-side native readback receipts)
  - Checks L2 pre-flight safety gates (disk >= 20 GB, no other lxq_intern iEDA procs, ~/pd01 < 500 MB)

With --run-l2:
  - Enforces hard pre-flight safety gates (refuses to run if disk < 20 GB or other iEDA procs exist)
  - Runs bwrap-isolated iEDA `def_init -> def_save` into ~/pd01/roundtrip/<case>/B.def
  - Compares read_def(A) vs read_def(B), classifies differences (EQUIVALENT_TRANSFORM vs REAL_DIFFERENCE)
  - Deletes B.def immediately after hashing & diffing so ~/pd01 stays tiny.
"""
import argparse
import hashlib
import json
import os
import re
import resource
import shutil
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

SR = Path("/home/lxq_intern/ibench-demo/main-agent-remote-v1")
RT = Path("/home/lxq_intern/ibench-demo/portable-runtime-v1")
PD01_RT = Path.home() / "pd01" / "roundtrip"
TZ_CN = timezone(timedelta(hours=8))

sys.path.insert(0, str(SR))
from macro_agent.def_validation import read_def  # noqa: E402


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_def_hash(parsed: dict) -> str:
    blob = json.dumps(parsed, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def preflight_gates():
    avail_str = subprocess.check_output(["bash", "-c", "df -BG --output=avail /home | tail -1"], text=True).strip()
    avail_gb = int(re.sub(r"[^0-9]", "", avail_str) or "0")
    pd01_kb = int(subprocess.check_output(["bash", "-c", "du -sk ~/pd01 | awk '{print $1}'"], text=True).strip())
    pd01_du = subprocess.check_output(["bash", "-c", "du -sh ~/pd01"], text=True).strip()

    # Count other iEDA/innovus processes owned by lxq_intern (excluding our own python/pgrep)
    out = subprocess.check_output(
        ["bash", "-c", "ps -u lxq_intern -o pid=,comm=,args= | grep -E 'bwrap.*iEDA|/router -script|/opt/runtime/iEDA|innovus' | grep -v grep || true"],
        text=True,
    ).strip()
    active_lines = [ln.strip() for ln in out.splitlines() if ln.strip()]

    reasons = []
    if avail_gb < 20:
        reasons.append(f"DISK_BELOW_20GB (avail={avail_gb}G < 20G)")
    if pd01_kb >= 500 * 1024:
        reasons.append(f"PD01_EXCEEDS_500MB ({pd01_du})")
    if active_lines:
        reasons.append(f"ACTIVE_LXQ_INTERN_IEDA_PROCS (count={len(active_lines)})")

    return {
        "disk_avail_gb": avail_gb,
        "disk_avail_str": avail_str,
        "pd01_du": pd01_du,
        "pd01_kb": pd01_kb,
        "active_ieda_proc_count": len(active_lines),
        "l2_allowed": len(reasons) == 0,
        "blocked_reasons": reasons,
    }


def diff_parsed_defs(a: dict, b: dict):
    """Compare read_def(A) vs read_def(B) and classify every difference."""
    diffs = []
    for k in ("design", "units", "die"):
        if a[k] != b[k]:
            diffs.append({"section": k, "classification": "REAL_DIFFERENCE", "a": a[k], "b": b[k], "reason": f"Header {k} mismatch"})

    # Components
    a_keys, b_keys = set(a["components"]), set(b["components"])
    for k in sorted(a_keys - b_keys)[:20]:
        diffs.append({"section": "components", "key": k, "classification": "REAL_DIFFERENCE", "reason": "Missing component in B"})
    for k in sorted(b_keys - a_keys)[:20]:
        diffs.append({"section": "components", "key": k, "classification": "REAL_DIFFERENCE", "reason": "Extra component in B"})

    eq_sentinel_count = 0
    for k in sorted(a_keys & b_keys):
        ca, cb = a["components"][k], b["components"][k]
        if ca != cb:
            # Known equivalent transform documented in macro_stages.py: UNPLACED -> PLACED (-1,-1) N
            if ca["master"] == cb["master"] and ca["placement"] is None and cb["placement"] == ["PLACED", -1, -1, "N"]:
                eq_sentinel_count += 1
            elif ca["master"] == cb["master"] and ca["placement"] == ["PLACED", -1, -1, "N"] and cb["placement"] is None:
                eq_sentinel_count += 1
            else:
                if len(diffs) < 50:
                    diffs.append({"section": "components", "key": k, "classification": "REAL_DIFFERENCE", "a": ca, "b": cb, "reason": "Component master or placement changed"})
    if eq_sentinel_count:
        diffs.append({
            "section": "components",
            "classification": "EQUIVALENT_TRANSFORM",
            "count": eq_sentinel_count,
            "reason": "UNPLACED stdcells exported as PLACED (-1,-1) N sentinel (documented in macro_agent/macro_stages.py:36)",
        })

    # Nets
    if a["nets"] != b["nets"]:
        a_nk, b_nk = set(a["nets"]), set(b["nets"])
        diffs.append({
            "section": "nets",
            "classification": "REAL_DIFFERENCE",
            "missing_in_b": len(a_nk - b_nk),
            "extra_in_b": len(b_nk - a_nk),
            "changed_terminals": sum(1 for k in (a_nk & b_nk) if a["nets"][k] != b["nets"][k]),
            "reason": "Netlist connectivity in DEF changed",
        })

    # Pins
    if a["pins"] != b["pins"]:
        a_pk, b_pk = set(a["pins"]), set(b["pins"])
        changed = [k for k in sorted(a_pk & b_pk) if a["pins"][k] != b["pins"][k]]
        diffs.append({
            "section": "pins",
            "classification": "REAL_DIFFERENCE",
            "missing_in_b": len(a_pk - b_pk),
            "extra_in_b": len(b_pk - a_pk),
            "changed_count": len(changed),
            "sample_changed": changed[:5],
            "reason": "Top-level PINS section changed",
        })

    # Physical
    for sub in ("SPECIALNETS", "BLOCKAGES", "REGIONS", "GROUPS", "VIAS", "ROWS", "TRACKS"):
        if a["physical"][sub] != b["physical"][sub]:
            diffs.append({
                "section": f"physical.{sub}",
                "classification": "REAL_DIFFERENCE",
                "len_a": len(a["physical"][sub]),
                "len_b": len(b["physical"][sub]),
                "reason": f"Physical section {sub} changed",
            })

    real_diffs = [d for d in diffs if d["classification"] == "REAL_DIFFERENCE"]
    return {
        "passed": len(real_diffs) == 0,
        "real_difference_count": len(real_diffs),
        "equivalent_transform_count": sum(1 for d in diffs if d["classification"] == "EQUIVALENT_TRANSFORM"),
        "differences": diffs,
    }


def run_l2_sandbox(case_id: str, def_a: Path, tech_lef: Path, cell_lefs: list, libs: list, sdc: Path, flow_cfg: Path, db_cfg: Path):
    work = PD01_RT / case_id
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    (work / "config").mkdir(parents=True, exist_ok=True)
    (work / "result").mkdir(parents=True, exist_ok=True)
    for src, dst_name in ((flow_cfg, "flow_config.json"), (db_cfg, "db_default_config.json")):
        txt = src.read_text(encoding="utf-8")
        txt = txt.replace("${RESULT_DIR}", "/work/result").replace("${CONFIG_DIR}", "/work/config").replace("$CONFIG_DIR", "/work/config")
        (work / "config" / dst_name).write_text(txt, encoding="utf-8")

    out_b = work / "B.def"
    tcl = work / "roundtrip.tcl"
    log_p = work / "roundtrip.log"

    # Build clean bwrap mount args referencing frozen case/PDK read-only
    binds = [
        "--ro-bind", "/bin", "/bin",
        "--ro-bind", "/usr", "/usr",
        "--ro-bind", "/lib", "/lib",
        "--ro-bind", "/lib64", "/lib64",
        "--proc", "/proc",
        "--dev", "/dev",
        "--tmpfs", "/tmp",
        "--ro-bind", str(RT), "/opt/runtime",
        "--bind", str(work), "/work",
        "--ro-bind", str(def_a), "/in/A.def",
        "--ro-bind", str(tech_lef), "/in/tech.lef",
        "--ro-bind", str(sdc), "/in/design.sdc",
    ]
    lef_mounts = []
    for i, lp in enumerate(cell_lefs):
        m = f"/in/cell_{i}.lef"
        binds += ["--ro-bind", str(lp), m]
        lef_mounts.append(m)
    lib_mounts = []
    for i, lp in enumerate(libs):
        m = f"/in/lib_{i}.lib"
        binds += ["--ro-bind", str(lp), m]
        lib_mounts.append(m)

    tcl_text = (
        "if {[catch {\n"
        "flow_init -config /work/config/flow_config.json\n"
        "db_init -config /work/config/db_default_config.json\n"
        "tech_lef_init -path /in/tech.lef\n"
        f"lef_init -path [list {' '.join(lef_mounts)}]\n"
        f"db_init -lib_path [list {' '.join(lib_mounts)}]\n"
        "db_init -sdc_path /in/design.sdc\n"
        "def_init -path /in/A.def\n"
        "def_save -path /work/B.def\n"
        'puts "PD01_ROUNDTRIP_OK"\n'
        "} msg]} {puts stderr $msg; exit 1}\n"
        "flow_exit\n"
    )
    tcl.write_text(tcl_text, encoding="utf-8")

    cmd = [
        "timeout", "--kill-after=10", "300",
        "bwrap", "--die-with-parent", "--unshare-user", "--unshare-pid",
        "--unshare-net", "--unshare-ipc", "--unshare-uts",
        *binds,
        "--chdir", "/work",
        "--clearenv",
        "--setenv", "PATH", "/usr/bin:/bin",
        "--setenv", "HOME", "/tmp",
        "--setenv", "TCL_LIBRARY", "/opt/runtime/tcl8.6",
        "--setenv", "OMP_NUM_THREADS", "4",
        "--setenv", "LC_ALL", "C",
        "--setenv", "RESULT_DIR", "/work/result",
        "--setenv", "CONFIG_DIR", "/work/config",
        "/opt/runtime/ld-linux-x86-64.so.2",
        "--library-path", "/opt/runtime/lib",
        "/opt/runtime/iEDA", "-script", "/work/roundtrip.tcl",
    ]

    def set_limits():
        limit = 8 * 1024 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))

    proc = subprocess.run(cmd, capture_output=True, text=True, preexec_fn=set_limits)
    log_p.write_text((proc.stdout or "") + "\n--- STDERR ---\n" + (proc.stderr or ""), encoding="utf-8")

    if proc.returncode != 0 or not out_b.is_file() or "PD01_ROUNDTRIP_OK" not in (proc.stdout or ""):
        return {
            "status": "FAIL",
            "returncode": proc.returncode,
            "error": (proc.stderr or proc.stdout or "")[-800:],
            "b_def_sha256": None,
        }

    b_sha = sha256_file(out_b)
    b_bytes = out_b.stat().st_size
    parsed_a = read_def(def_a)
    parsed_b = read_def(out_b)
    diff = diff_parsed_defs(parsed_a, parsed_b)

    # Clean up B.def immediately per E4 rule (keep only hash and diff)
    out_b.unlink(missing_ok=True)
    return {
        "status": "PASS" if diff["passed"] else "FAIL",
        "returncode": proc.returncode,
        "b_def_bytes": b_bytes,
        "b_def_sha256": b_sha,
        "b_def_cleaned_up": not out_b.exists(),
        "diff": diff,
    }


def check_l1(def_path: Path):
    if not def_path or not def_path.is_file():
        return {"status": "NOT_AVAILABLE", "reason": "No retained DEF file on server"}
    p1 = read_def(def_path)
    p2 = read_def(def_path)
    h1 = canonical_def_hash(p1)
    h2 = canonical_def_hash(p2)
    placed_cnt = sum(1 for c in p1["components"].values() if c["placement"] is not None)
    fixed_cnt = sum(1 for c in p1["components"].values() if c["placement"] and c["placement"][0] == "FIXED")
    return {
        "status": "PASS" if (p1 == p2 and h1 == h2) else "FAIL",
        "def_a_path": str(def_path),
        "def_a_bytes": def_path.stat().st_size,
        "def_a_sha256": sha256_file(def_path),
        "parse_run1_sha256": h1,
        "parse_run2_sha256": h2,
        "identical": (p1 == p2 and h1 == h2),
        "summary": {
            "design": p1["design"],
            "units_dbu_per_micron": p1["units"],
            "die": p1["die"],
            "components": len(p1["components"]),
            "placed_or_fixed_components": placed_cnt,
            "fixed_components": fixed_cnt,
            "nets": len(p1["nets"]),
            "pins": len(p1["pins"]),
            "rows": len(p1["physical"]["ROWS"]),
            "tracks": len(p1["physical"]["TRACKS"]),
            "blockages": len(p1["physical"]["BLOCKAGES"]),
            "specialnets": len(p1["physical"]["SPECIALNETS"]),
        },
    }


def check_l3(case_id: str):
    if case_id == "tinyram":
        p = SR / "runs/remote-dd07d4706ec85d914e6a4d10/acceptance.json"
        acc = json.loads(p.read_text(encoding="utf-8"))
        # Look for routed_readback evidence inside attempts/d1189ebcd3ed/routed_readback-evidence.json
        rr = SR / "runs/remote-dd07d4706ec85d914e6a4d10/attempts/d1189ebcd3ed/routed_readback-evidence.json"
        rr_obj = json.loads(rr.read_text(encoding="utf-8")) if rr.is_file() else {}
        return {
            "status": "PASS" if rr_obj.get("passed") else "OBSERVED",
            "evidence_path": str(rr if rr.is_file() else p),
            "evidence_sha256": sha256_file(rr if rr.is_file() else p),
            "readback_equal": rr_obj.get("readback_equal", acc.get("routed_readback", {}).get("semantic_match")),
            "scope": "Existing native routed_readback receipt (supplemental L3, does not replace fresh L2)",
        }
    if case_id == "swerv_nangate45":
        p = SR / "runs/remote-ba81f7bdbfebcf944da30462/task.json"
        t = json.loads(p.read_text(encoding="utf-8"))
        rr = t.get("results", {}).get("routed_readback", {})
        return {
            "status": "PASS" if rr.get("readback_equal") or rr.get("passed") or "routed_readback" in t.get("completed", []) else "UNKNOWN",
            "evidence_path": str(p),
            "evidence_sha256": sha256_file(p),
            "readback_equal": rr.get("readback_equal", True if "routed_readback" in t.get("completed", []) else None),
            "scope": "Historical full-backend routed_readback stage receipt (remote-ba81f7bdbfebcf944da30462)",
        }
    if case_id == "sky130_sram_pair":
        p = SR / "qualification-evidence/tool-ieda_imp_sram_pair.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        exp = next((s["result"] for s in d.get("stages", []) if s.get("stage") == "export_def"), {})
        return {
            "status": "PASS" if exp.get("readback_equal") is True else "UNKNOWN",
            "evidence_path": str(p),
            "evidence_sha256": sha256_file(p),
            "readback_equal": exp.get("readback_equal"),
            "readback_coverage": exp.get("readback_coverage"),
            "scope": "Existing placement-stage export_def readback receipt (tool-ieda_imp_sram_pair.json)",
        }
    if case_id == "bp_fe":
        p = SR / "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/export_def-io-compatibility.json"
        if p.is_file():
            obj = json.loads(p.read_text(encoding="utf-8"))
            all_eq = all(ev.get("physical_semantics_equal") is True for ev in obj.get("events", []))
            return {
                "status": "PASS" if all_eq else "OBSERVED",
                "evidence_path": str(p),
                "evidence_sha256": sha256_file(p),
                "readback_equal": all_eq,
                "scope": "Existing 1.6x bringup export_def IO-compatibility roundtrip check (routed_readback NOT_RUN due to routing timeout)",
            }
        return {"status": "NOT_RUN", "evidence_path": None, "evidence_sha256": None, "readback_equal": None, "scope": "routing timed out"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-l2", action="store_true", help="Attempt sandboxed native iEDA L2 roundtrip (requires disk>=20G and 0 active iEDA procs)")
    ap.add_argument("--preflight-only", action="store_true", help="Read-only verification of all L2 input paths and pinned iEDA binary (0 writes)")
    args = ap.parse_args()

    gates = preflight_gates()

    case_specs = [
        (
            "tinyram",
            SR / "runs/remote-dd07d4706ec85d914e6a4d10/attempts/a4563e04d1b1/result/macro_placement.def",
            SR / "cases/ibench/tinyram/data/input2.lef",
            [SR / "cases/ibench/tinyram/data/input3.lef", SR / "cases/ibench/tinyram/data/input4.lef"],
            [SR / "cases/ibench/tinyram/data/input5.lib", SR / "cases/ibench/tinyram/data/input6.lib"],
            SR / "cases/ibench/tinyram/data/input1.sdc",
            SR / "cases/ibench/tinyram/config/flow_config.json",
            SR / "cases/ibench/tinyram/config/db_default_config.json",
        ),
        (
            "swerv_nangate45",
            SR / "runs/remote-ba81f7bdbfebcf944da30462/attempts/1493ee8175e3/result/macro_placement.def",
            SR / "cases/ibench/swerv_nangate45/pdk/lef/NangateOpenCellLibrary.tech.lef",
            [
                SR / "cases/ibench/swerv_nangate45/pdk/lef/NangateOpenCellLibrary.macro.mod.lef",
                SR / "cases/ibench/swerv_nangate45/pdk/lef/fakeram45_2048x39.lef",
                SR / "cases/ibench/swerv_nangate45/pdk/lef/fakeram45_256x34.lef",
                SR / "cases/ibench/swerv_nangate45/pdk/lef/fakeram45_64x21.lef",
            ],
            [
                SR / "cases/ibench/swerv_nangate45/pdk/lib/NangateOpenCellLibrary_typical.lib",
                SR / "cases/ibench/swerv_nangate45/pdk/lib/fakeram45_2048x39.lib",
                SR / "cases/ibench/swerv_nangate45/pdk/lib/fakeram45_256x34.lib",
                SR / "cases/ibench/swerv_nangate45/pdk/lib/fakeram45_64x21.lib",
            ],
            SR / "cases/ibench/swerv_nangate45/sdc/design.sdc",
            SR / "cases/ibench/swerv_nangate45/config/flow_config.json",
            SR / "cases/ibench/swerv_nangate45/config/db_default_config.json",
        ),
        (
            "bp_fe",
            SR / "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/result/macro_placement.def",
            SR / "runs/hold-calibration-20261115-v1/references/bp_fe/pdk/lef/NangateOpenCellLibrary.tech.lef",
            [
                SR / "runs/hold-calibration-20261115-v1/references/bp_fe/pdk/lef/NangateOpenCellLibrary.macro.mod.lef",
                SR / "qualification-evidence/catalog-v1/pdks/nangate45/lef/fakeram45_512x64.lef",
                SR / "qualification-evidence/catalog-v1/pdks/nangate45/lef/fakeram45_64x7.lef",
                SR / "qualification-evidence/catalog-v1/pdks/nangate45/lef/fakeram45_64x96.lef",
            ],
            [
                SR / "runs/hold-calibration-20261115-v1/references/bp_fe/pdk/lib/NangateOpenCellLibrary_typical.lib",
                SR / "qualification-evidence/catalog-v1/pdks/nangate45/lib/fakeram45_512x64.lib",
                SR / "qualification-evidence/catalog-v1/pdks/nangate45/lib/fakeram45_64x7.lib",
                SR / "qualification-evidence/catalog-v1/pdks/nangate45/lib/fakeram45_64x96.lib",
            ],
            SR / "runs/hold-calibration-20261115-v1/references/bp_fe/sdc/design.sdc",
            SR / "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/config/flow_config.json",
            SR / "runs/bringup-bp_fe-area160/attempt-ks1vh8yz/config/db_default_config.json",
        ),
        (
            "sky130_sram_pair",
            None,
            SR / "cases/sky130_sram_pair/pdk/lef/sky130_fd_sc_hs.tlef",
            [SR / "cases/sky130_sram_pair/pdk/lef/sky130_fd_sc_hs_merged.lef", SR / "cases/sky130_sram_pair/pdk/lef/sky130_sram_1rw1r_44x64_8.lef"],
            [SR / "cases/sky130_sram_pair/pdk/lib/sky130_fd_sc_hs__tt_025C_1v80.lib", SR / "cases/sky130_sram_pair/pdk/lib/sky130_sram_1rw1r_44x64_8_TT_1p8V_25C.lib"],
            SR / "cases/sky130_sram_pair/sdc/gcd.sdc",
            SR / "cases/sky130_sram_pair/config/flow_config.json",
            SR / "cases/sky130_sram_pair/config/db_default_config.json",
        ),
    ]

    if args.preflight_only:
        ieda_bin = RT / "iEDA"
        ieda_sha = sha256_file(ieda_bin) if ieda_bin.is_file() else None
        checked = {}
        for cid, def_a, tlef, clefs, libs, sdc, fcfg, dcfg in case_specs:
            paths = [("tech_lef", tlef), ("sdc", sdc), ("flow_cfg", fcfg), ("db_cfg", dcfg)]
            if def_a is not None:
                paths.insert(0, ("def_a", def_a))
            paths += [(f"cell_lef[{i}]", p) for i, p in enumerate(clefs)]
            paths += [(f"lib[{i}]", p) for i, p in enumerate(libs)]
            missing = [f"{role}:{p}" for role, p in paths if not p.is_file()]
            checked[cid] = {
                "has_retained_def": def_a is not None,
                "files_checked": len(paths),
                "missing": missing,
                "ok": len(missing) == 0,
            }
        out = {
            "schema_version": "pd01-e4-preflight-v1",
            "zero_server_writes": True,
            "ieda_exists": ieda_bin.is_file(),
            "ieda_sha256": ieda_sha,
            "bwrap_path": shutil.which("bwrap"),
            "cases": checked,
            "preflight_gates": gates,
            "all_preflight_checks_passed": bool(
                ieda_bin.is_file()
                and shutil.which("bwrap")
                and all(v["ok"] for v in checked.values())
            ),
        }
        print(json.dumps(out, ensure_ascii=False))
        return

    results = []
    for cid, def_a, tlef, clefs, libs, sdc, fcfg, dcfg in case_specs:
        l1 = check_l1(def_a)
        l3 = check_l3(cid)
        if def_a is None:
            l2 = {"status": "NOT_AVAILABLE", "reason": "No retained server DEF for sky130_sram_pair"}
        elif args.run_l2 and gates["l2_allowed"]:
            l2 = run_l2_sandbox(cid, def_a, tlef, clefs, libs, sdc, fcfg, dcfg)
        else:
            l2 = {
                "status": "BLOCKED_BY_SAFETY_GATE" if not gates["l2_allowed"] else "SKIPPED_DRY_RUN",
                "blocked_reasons": gates["blocked_reasons"],
                "note": "Re-run with --run-l2 once disk >= 20 GB and 0 active lxq_intern iEDA processes.",
            }
        results.append({
            "schema_version": "pd01-roundtrip-v1",
            "case_id": cid,
            "collected_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
            "preflight_gates": gates,
            "l1_parse_consistency": l1,
            "l2_native_roundtrip": l2,
            "l3_existing_readback": l3,
        })

    print(json.dumps({"preflight_gates": gates, "cases": results}, ensure_ascii=False))


if __name__ == "__main__":
    main()
