#!/usr/bin/env python3
"""Read-only server-side input freezer for EDA-PD-01 (E1).
Writes ZERO bytes on the server; streams JSON payload to stdout.
"""
import hashlib
import json
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path

SR = Path("/home/lxq_intern/ibench-demo/main-agent-remote-v1")
TZ_CN = timezone(timedelta(hours=8))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def file_entry(role: str, path: Path, extra=None):
    item = {"role": role, "path": str(path)}
    if path.is_file():
        item["bytes"] = path.stat().st_size
        item["sha256"] = sha256_file(path)
        item["status"] = "present"
    else:
        item["bytes"] = None
        item["sha256"] = None
        item["status"] = "missing"
    if extra:
        item.update(extra)
    return item


def collect_from_manifest(case_id: str, root: Path, manifest_path: Path, extra_provenance=None, notes=None):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = []
    missing = []

    def add(role: str, rel: str):
        p = (root / rel).resolve()
        e = file_entry(role, p, {"manifest_rel": rel})
        files.append(e)
        if e["status"] == "missing":
            missing.append({
                "role": role,
                "expected_path": str(p),
                "manifest_rel": rel,
                "reason": "File declared in manifest.json not found on disk",
            })

    if "netlist" in manifest:
        add("netlist", manifest["netlist"])
    if "tech_lef" in manifest:
        add("tech_lef", manifest["tech_lef"])
    for rel in manifest.get("cell_lefs", []):
        add("cell_lef", rel)
    for rel in manifest.get("libs", []):
        add("lib", rel)
    if "sdc" in manifest:
        add("sdc", manifest["sdc"])

    prov_files = []
    for role, p in (extra_provenance or []):
        if p.is_file():
            prov_files.append(file_entry(role, p))

    ancestry = {}
    for name in ("source-ancestry.json", "source-proof.json", "provenance/normalization.json", "provenance/sources.json"):
        p = root / name
        if p.is_file():
            try:
                ancestry[name] = json.loads(p.read_text(encoding="utf-8"))
            except Exception as exc:
                ancestry[name] = {"read_error": str(exc)}

    return {
        "case_id": case_id,
        "collected_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "case_root": str(root),
        "manifest": {
            "path": str(manifest_path),
            "bytes": manifest_path.stat().st_size,
            "sha256": sha256_file(manifest_path),
        },
        "manifest_summary": {
            k: manifest[k]
            for k in ("top", "core_site", "die_area_microns", "core_area_microns", "expected_instances", "expected_macro_masters", "floorplan_adaptation")
            if k in manifest
        },
        "files": files,
        "provenance_files": prov_files,
        "ancestry": ancestry,
        "missing": missing,
        "notes": notes or [],
    }


def collect_bp_fe():
    """bp_fe is unregistered in cases/; inspect historical run directories."""
    bringup_dir = SR / "runs/bringup-bp_fe-area160/attempt-ks1vh8yz"
    manifest_path = bringup_dir / "manifest.json"
    structural_import = SR / "runs/structural-bp_fe/import.json"
    hold_ref_dir = SR / "runs/hold-calibration-20261115-v1/references/bp_fe"
    pdk_cat_dir = SR / "qualification-evidence/catalog-v1/pdks/nangate45"

    searched = [
        str(SR / "cases/ibench/bp_fe"),
        str(SR / "cases/bp_fe"),
        str(bringup_dir),
        str(SR / "runs/structural-bp_fe"),
        str(hold_ref_dir),
        str(pdk_cat_dir),
    ]

    result = collect_from_manifest(
        "bp_fe",
        bringup_dir,
        manifest_path,
        extra_provenance=[
            ("structural_import_receipt", structural_import),
            ("source_proof", bringup_dir / "source-proof.json"),
            ("structural_import_def", SR / "runs/structural-bp_fe/import.def"),
            ("hold_ref_manifest", hold_ref_dir / "manifest.json"),
        ],
        notes=[
            "bp_fe is NOT registered under cases/; manifest.json comes from experimental bringup runs/bringup-bp_fe-area160/attempt-ks1vh8yz (1.6x core scaling).",
            "Original raw/normalized input paths recorded in runs/structural-bp_fe/import.json.",
        ],
    )
    if structural_import.is_file():
        imp_data = json.loads(structural_import.read_text(encoding="utf-8"))
        result["structural_import_inputs"] = imp_data.get("inputs", {})
        result["structural_import_summary"] = {
            k: imp_data[k]
            for k in ("instances", "nets", "def_hash", "tie_cells", "binary", "normalized_import")
            if k in imp_data
        }
    else:
        imp_data = {}

    # For any missing manifest files under attempt-ks1vh8yz/data/, check if identical-hash
    # PDK/SDC copies exist in qualification-evidence/catalog-v1/pdks/nangate45 or hold_ref_dir
    alt_candidates = {}
    for d in (pdk_cat_dir, hold_ref_dir, SR / "cases/ibench/swerv_nangate45/pdk"):
        if d.is_dir():
            for f in d.rglob("*"):
                if f.is_file() and f.suffix in (".lef", ".lib", ".sdc", ".v"):
                    alt_candidates.setdefault(sha256_file(f), []).append(str(f))

    # Map import.json expected hashes to roles for cross-reference
    imp_inputs = imp_data.get("inputs", {})
    result["searched_locations"] = searched
    result["alternate_on_server_by_hash"] = {}
    for label, expected_h in imp_inputs.items():
        if isinstance(expected_h, str) and len(expected_h) == 64:
            result["alternate_on_server_by_hash"][label] = {
                "expected_sha256": expected_h,
                "found_paths": alt_candidates.get(expected_h, []),
            }
    for m in result["missing"]:
        m["searched_locations"] = searched
        m["reason"] = "Not retained under bringup attempt data/ directory; see structural_import_inputs & alternate_on_server_by_hash for exact hashes and alternate PDK copies"

    return result


def main():
    avail = subprocess.check_output(["bash", "-c", "df -BG --output=avail /home | tail -1"], text=True).strip()
    pd01_du = subprocess.check_output(["bash", "-c", "du -sh ~/pd01"], text=True).strip()

    cases = [
        collect_from_manifest(
            "sky130_sram_pair",
            SR / "cases/sky130_sram_pair",
            SR / "cases/sky130_sram_pair/manifest.json",
            extra_provenance=[
                ("design_json", SR / "cases/sky130_sram_pair/design.json"),
                ("provenance_sources", SR / "cases/sky130_sram_pair/provenance/sources.json"),
                ("hmetis_binary", SR / "cases/sky130_sram_pair/tools/hmetis2.0pre1"),
            ],
            notes=["Integration harness (top=gcd, 64 HS buffers + 2 SRAM macros); goal=placement_def only."],
        ),
        collect_from_manifest(
            "tinyram",
            SR / "cases/ibench/tinyram",
            SR / "cases/ibench/tinyram/manifest.json",
            extra_provenance=[
                ("source_ancestry", SR / "cases/ibench/tinyram/source-ancestry.json"),
                ("source_proof", SR / "cases/ibench/tinyram/source-proof.json"),
                ("qualification", SR / "cases/ibench/tinyram/qualification.json"),
            ],
            notes=["Server data/input0.v is the normalized netlist (+68 tie cells: 64 LOGIC1_X1 + 4 LOGIC0_X1); original hash recorded in source-ancestry.json."],
        ),
        collect_from_manifest(
            "swerv_nangate45",
            SR / "cases/ibench/swerv_nangate45",
            SR / "cases/ibench/swerv_nangate45/manifest.json",
            extra_provenance=[
                ("design_json", SR / "cases/ibench/swerv_nangate45/design.json"),
                ("provenance_sources", SR / "cases/ibench/swerv_nangate45/provenance/sources.json"),
                ("provenance_normalization", SR / "cases/ibench/swerv_nangate45/provenance/normalization.json"),
                ("hmetis_binary", SR / "cases/ibench/swerv_nangate45/tools/hmetis2.0pre1"),
            ],
            notes=["Server netlist/design.v is Yosys-flattened normalized netlist (6780 cells = 5989 leaf + 791 tie cells); see provenance/normalization.json."],
        ),
        collect_bp_fe(),
    ]

    payload = {
        "collected_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "server_disk_avail": avail,
        "server_pd01_du": pd01_du,
        "deployment_manifest_sha256": sha256_file(SR / "deployment-manifest.json"),
        "cases": cases,
    }
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
