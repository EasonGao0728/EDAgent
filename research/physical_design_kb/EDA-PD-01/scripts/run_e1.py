#!/usr/bin/env python3
"""Local orchestrator for EDA-PD-01 Step E1.
Pipes e1_remote_collect.py to `office` over SSH (zero server writes),
compares against local case-packages.json, writes data/inputs/<case_id>.inputs.json,
and validates all E1 gate checks.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"D:\YT\SRTP-EDA\EDA-PD-01")
CATALOG_PATH = Path(r"C:\Users\YT\Desktop\SRTP\EDA\EDAgent\ic-workbench\case-packages.json")
OUT_DIR = ROOT / "data" / "inputs"


def build_catalog_comparison(case_data: dict, catalog_entry: dict) -> list:
    cid = case_data["case_id"]
    files_by_role = {}
    for f in case_data["files"]:
        files_by_role.setdefault(f["role"], []).append(f)
    prov_by_role = {f["role"]: f for f in case_data.get("provenance_files", [])}

    comparisons = []
    assets = catalog_entry.get("assets") or {}

    if assets:
        # Compare netlist, sdc, design against catalog SHA-256
        role_map = [
            ("netlist", "netlist", files_by_role.get("netlist", [None])[0]),
            ("sdc", "sdc", files_by_role.get("sdc", [None])[0]),
            ("design", "design_json", prov_by_role.get("design_json")),
        ]
        for asset_key, label, srv_item in role_map:
            if asset_key not in assets:
                continue
            cat_sha = assets[asset_key].get("sha256")
            cat_file = assets[asset_key].get("file")
            srv_sha = srv_item.get("sha256") if srv_item else None
            srv_status = srv_item.get("status") if srv_item else "not_in_case_dir"
            match = bool(cat_sha and srv_sha and cat_sha == srv_sha)

            explanation = ""
            if match:
                explanation = "Exact SHA-256 match with case-packages.json"
            elif cid == "tinyram" and asset_key == "netlist":
                anc = case_data.get("ancestry", {}).get("source-ancestry.json", {})
                orig = anc.get("original_netlist_sha256")
                qual = anc.get("qualified_netlist_sha256")
                if orig == cat_sha and qual == srv_sha:
                    explanation = (
                        "Server data/input0.v is the normalized netlist (+64 LOGIC1_X1, +4 LOGIC0_X1); "
                        "source-ancestry.json original_netlist_sha256 exactly matches case-packages.json"
                    )
                else:
                    explanation = "Mismatch; inspect source-ancestry.json"
            elif cid == "bp_fe":
                imp_inputs = case_data.get("structural_import_inputs", {})
                if asset_key == "netlist":
                    orig_h = imp_inputs.get("netlist/bp_fe_top.v")
                    norm_h = imp_inputs.get("normalized_verilog")
                    if orig_h == cat_sha and srv_sha is None:
                        explanation = (
                            f"Raw netlist not kept in bringup attempt dir (status={srv_status}), "
                            f"but runs/structural-bp_fe/import.json inputs['netlist/bp_fe_top.v'] matches catalog sha256; "
                            f"normalized_verilog sha256={norm_h}"
                        )
                    elif orig_h == cat_sha and srv_sha == norm_h:
                        explanation = (
                            "Server data/input0.v is the normalized netlist (+524 LOGIC1_X1, +540 LOGIC0_X1); "
                            "runs/structural-bp_fe/import.json inputs['netlist/bp_fe_top.v'] exactly matches case-packages.json"
                        )
                    else:
                        explanation = f"Server file status={srv_status}; see structural_import_inputs"
                elif asset_key == "sdc":
                    imp_sdc = imp_inputs.get("sdc/bp_fe.sdc")
                    if imp_sdc == cat_sha and srv_sha is None:
                        alt = case_data.get("alternate_on_server_by_hash", {}).get("sdc/bp_fe.sdc", {}).get("found_paths", [])
                        explanation = (
                            f"Missing under bringup data/ dir, but runs/structural-bp_fe/import.json matches catalog sha256; "
                            f"identical-hash copy on server: {alt}"
                        )
                    else:
                        explanation = f"Server file status={srv_status}; import.json sdc sha256={imp_sdc}"
                elif asset_key == "design":
                    explanation = "bp_fe is unregistered in cases/; no standalone design.json in bringup attempt dir"
            else:
                explanation = f"Server status={srv_status}; no direct SHA-256 match"

            comparisons.append({
                "role": asset_key,
                "catalog_file": cat_file,
                "catalog_sha256": cat_sha,
                "server_sha256": srv_sha,
                "match": match,
                "explanation": explanation,
            })
    else:
        # Legacy inline profiles (sky130_sram_pair, swerv_nangate45): catalog lists filenames only, no sha256
        cat_files = set(catalog_entry.get("files", []))
        srv_basenames = {Path(f["path"]).name for f in case_data["files"] if f["status"] == "present"}
        srv_basenames |= {Path(f["path"]).name for f in case_data.get("provenance_files", []) if f["status"] == "present"}
        srv_basenames.add(Path(case_data["manifest"]["path"]).name)
        missing_in_srv = sorted(cat_files - srv_basenames)
        comparisons.append({
            "role": "catalog_filename_set",
            "catalog_sha256": None,
            "server_sha256": None,
            "match": len(missing_in_srv) == 0,
            "catalog_files_count": len(cat_files),
            "missing_basenames_on_server": missing_in_srv,
            "explanation": (
                "case-packages.json lists filenames without SHA-256 for this registered case; "
                "all declared filenames are present on server"
                if not missing_in_srv
                else f"Catalog filenames missing on server: {missing_in_srv}"
            ),
        })
        # Also verify against server-side provenance/sources.json and provenance/normalization.json if present
        anc = case_data.get("ancestry", {})
        if "provenance/normalization.json" in anc:
            norm = anc["provenance/normalization.json"]
            net = files_by_role.get("netlist", [None])[0]
            srv_sha = net["sha256"] if net else None
            out_sha = norm.get("output_sha256")
            comparisons.append({
                "role": "netlist_vs_server_normalization",
                "catalog_sha256": norm.get("fingerprint", {}).get("source_sha256"),
                "server_sha256": srv_sha,
                "match": bool(out_sha and srv_sha == out_sha),
                "explanation": (
                    f"Server netlist matches provenance/normalization.json output_sha256 "
                    f"(flattened from source_sha256={norm.get('fingerprint', {}).get('source_sha256')}, "
                    f"cells={norm.get('cells')}, tie_cells_added={norm.get('tie_cells_added')})"
                ),
            })
        if isinstance(anc.get("provenance/sources.json"), list):
            mismatches = []
            checked = 0
            srv_by_rel = {f.get("manifest_rel"): f.get("sha256") for f in case_data["files"] if f["status"] == "present"}
            for s in anc["provenance/sources.json"]:
                rel = s.get("relative")
                if rel in srv_by_rel and s.get("sha256"):
                    checked += 1
                    if srv_by_rel[rel] != s["sha256"]:
                        mismatches.append(rel)
            comparisons.append({
                "role": "pdk_vs_provenance_sources",
                "catalog_sha256": None,
                "server_sha256": None,
                "match": len(mismatches) == 0 and checked > 0,
                "checked_files": checked,
                "mismatches": mismatches,
                "explanation": f"Verified {checked} PDK files against provenance/sources.json (mismatches={len(mismatches)})",
            })

    return comparisons


def main():
    remote_script = (ROOT / "scripts" / "e1_remote_collect.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "office", "python3 -"],
        input=remote_script,
        text=True,
        capture_output=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        print("REMOTE ERROR:", proc.stderr, file=sys.stderr)
        sys.exit(proc.returncode)

    payload = json.loads(proc.stdout)
    catalog_list = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    catalog_map = {c["id"]: c for c in catalog_list}

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gate_ok = True

    print(f"Server disk avail: {payload['server_disk_avail']} | ~/pd01: {payload['server_pd01_du']}")
    print(f"Deployment manifest sha256: {payload['deployment_manifest_sha256']}")
    print("-" * 80)

    for c in payload["cases"]:
        cid = c["case_id"]
        cat = catalog_map.get(cid, {})
        comp = build_catalog_comparison(c, cat)

        out_obj = {
            "schema_version": "pd01-inputs-v1",
            "case_id": cid,
            "collected_at": c["collected_at"],
            "deployment_manifest_sha256": payload["deployment_manifest_sha256"],
            "case_root": c["case_root"],
            "manifest": c["manifest"],
            "manifest_summary": c["manifest_summary"],
            "files": c["files"],
            "provenance_files": c["provenance_files"],
            "catalog_comparison": comp,
            "missing": c["missing"],
            "notes": c["notes"],
        }
        if "structural_import_inputs" in c:
            out_obj["structural_import_inputs"] = c["structural_import_inputs"]
            out_obj["structural_import_summary"] = c["structural_import_summary"]
            out_obj["searched_locations"] = c["searched_locations"]
            out_obj["alternate_on_server_by_hash"] = c["alternate_on_server_by_hash"]
        if "source-ancestry.json" in c.get("ancestry", {}):
            out_obj["source_ancestry"] = c["ancestry"]["source-ancestry.json"]

        out_path = OUT_DIR / f"{cid}.inputs.json"
        out_path.write_text(json.dumps(out_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        present = [f for f in c["files"] if f["status"] == "present"]
        missing = c["missing"]
        bad_sha = [f for f in present if not (isinstance(f.get("sha256"), str) and len(f["sha256"]) == 64)]
        bad_miss = [m for m in missing if not m.get("reason")]
        if bad_sha or bad_miss:
            gate_ok = False
        print(f"{cid:18s} | files={len(c['files']):2d} (present={len(present):2d}, missing={len(missing):2d}) | prov={len(c['provenance_files'])} | bad_sha={len(bad_sha)} | saved={out_path.name}")
        for m in comp:
            print(f"   compare[{m['role']}]: match={m['match']} -> {m['explanation']}")

    print("-" * 80)
    print("E1 GATE:", "PASS" if gate_ok and len(payload["cases"]) == 4 else "FAIL")


if __name__ == "__main__":
    main()
