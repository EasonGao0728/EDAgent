"""Three-arm ablation execution planner, live-artifact ingester, and E2E dry-run harness for EDA-PD-07.

Usage:
  py -3 -B src/ablation_runner.py --plan [--tier tier_a|tier_b] [--repeats 3] [--out <plan.json>]
  py -3 -B src/ablation_runner.py --simulate-e2e <tmp_dir>
  py -3 -B src/ablation_runner.py --ingest-manifest <runs_manifest.json> --records-out <records.json> --summary-out reports/live_ablation_summary_v1.json

Guarantees:
  1. Enforces strict paired seeds across G0_no_kb / G1_static_kb / G2_static_kb_plus_dual_reflexion:
     random_seed = paired_seed_base + 100 * case_index + repeat_idx.
  2. Refuses any non-holdout case (e.g. tinyram, bp_fe) via resolve_case_taxonomy().
  3. Arms EDA-PD-06 HostPromotionGate with all 36 frozen holdout aliases so holdout runs never leak into KB.
  4. Never writes SIMULATED_DRY_RUN_SMOKE_ONLY results to production reports/live_ablation_summary_v1.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = ROOT.parent
for rel in ("EDA-PD-02/src", "EDA-PD-03/src", "EDA-PD-04/src", "EDA-PD-06/src", "EDA-PD-07/src"):
    p = str(WORKSPACE_ROOT / rel)
    if p not in sys.path:
        sys.path.insert(0, p)

from ablation_protocol import ARM_ORDER, build_ablation_protocol  # noqa: E402
from edagent_adapter import load_edagent_dir_record  # noqa: E402
from holdout_isolation import (  # noqa: E402
    IsolationViolationError,
    build_freeze_manifest_and_audit,
    resolve_case_taxonomy,
    verify_freeze_manifest_hashes,
)
from metrics_aggregator import aggregate_ablation_records  # noqa: E402
from promotion_gate import HostPromotionGate  # noqa: E402
from short_term_memory import ShortTermMemory  # noqa: E402

TZ_CN = timezone(timedelta(hours=8))
DEFAULT_LIVE_SUMMARY = ROOT / "reports/live_ablation_summary_v1.json"


def _load_manifest_and_protocol() -> tuple[dict[str, Any], dict[str, Any]]:
    manifest_path = ROOT / "data/holdout_freeze_manifest_v1.json"
    protocol_path = ROOT / "data/ablation_protocol_v1.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest, _ = build_freeze_manifest_and_audit()
    if protocol_path.is_file():
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    else:
        protocol = build_ablation_protocol(manifest)
    return manifest, protocol


def _load_all_holdout_aliases(manifest: dict[str, Any]) -> set[str]:
    aliases: set[str] = set()
    for c in manifest["holdout_set"]["cases"]:
        aliases.add(str(c["case_id"]).lower())
        aliases.add(str(c["base_design_id"]).lower())
        for al in c.get("aliases_and_variants", []):
            aliases.add(str(al).lower())
    return aliases


def _load_frozen_kb_ids() -> set[str]:
    ids: set[str] = set()
    for rel in (
        "EDA-PD-03/data/knowledge_base_v1.json",
        "EDA-PD-08/data/kb_expansion_m4_static_v1.json",
        "EDA-PD-06/reports/demo_overlay_kb.json",
        "EDA-PD-06/reports/live_overlay_kb.json",
    ):
        p = WORKSPACE_ROOT / rel
        if not p.is_file():
            continue
        raw = json.loads(p.read_text(encoding="utf-8"))
        items = raw if isinstance(raw, list) else raw.get("entries", [])
        for it in items:
            if it.get("entry_id"):
                ids.add(str(it["entry_id"]))
    return ids


def arm_environment_bundle(arm_id: str, random_seed: int, case_id: str) -> dict[str, str]:
    """Build deterministic environment switches configuring EDAgent for G0 / G1 / G2."""
    if arm_id not in ARM_ORDER:
        raise ValueError(f"Unknown ablation arm_id: {arm_id!r}")
    env = {
        "EDAGENT_ABLATION_ARM": arm_id,
        "EDAGENT_DISABLE_PD_KB": "1" if arm_id == "G0_no_kb" else "0",
        "EDAGENT_PD_SHORT_TERM_REFLEXION": "1" if arm_id == "G2_static_kb_plus_dual_reflexion" else "0",
        "EDAGENT_PD_LONG_TERM_OVERLAY": "1" if arm_id == "G2_static_kb_plus_dual_reflexion" else "0",
        "EDAGENT_PD_HOLDOUT_BLOCK": "1",
        "EDAGENT_ABLATION_CASE_ID": case_id,
        "EDAGENT_RANDOM_SEED": str(random_seed),
    }
    return env


def build_ablation_execution_plan(
    manifest: dict[str, Any],
    protocol: dict[str, Any],
    *,
    cases: list[str] | None = None,
    tier: str | None = None,
    repeats: int | None = None,
    evaluation_stage: str = "L1_real_macro_legal",
    model_id: str = "locked-ablation-model-v1",
    tool_catalog_sha256: str = "a" * 64,
    verify_manifest_hashes: bool = True,
) -> dict[str, Any]:
    """Generate a deterministic, paired-seed three-arm execution plan over frozen holdout cases."""
    if verify_manifest_hashes:
        verify_freeze_manifest_hashes(manifest)

    inv = protocol["controlled_invariants"]
    n_repeats = int(repeats if repeats is not None else inv["min_repeats_per_arm"])
    if n_repeats < int(inv["min_repeats_per_arm"]):
        raise ValueError(f"repeats ({n_repeats}) < protocol min_repeats_per_arm ({inv['min_repeats_per_arm']})")

    seed_base = int(inv["paired_seed_base"])
    budget = dict(inv["default_budget"])
    arm_specs = {a["arm_id"]: a for a in protocol["arms"]}

    all_cases = manifest["holdout_set"]["cases"]
    if cases:
        selected_cases = []
        by_id = {c["case_id"]: c for c in all_cases}
        for cid in cases:
            tax = resolve_case_taxonomy(cid)
            if not tax["split"].startswith("tier_"):
                raise IsolationViolationError(f"Case '{cid}' is not a frozen holdout case (split='{tax['split']}')")
            if cid not in by_id:
                raise IsolationViolationError(f"Holdout case '{cid}' not found in holdout_freeze_manifest_v1.json")
            selected_cases.append(by_id[cid])
    elif tier:
        t_norm = tier.lower()
        selected_cases = [
            c for c in all_cases
            if (t_norm == "tier_a" and c["tier"].startswith("tier_a"))
            or (t_norm == "tier_b" and c["tier"].startswith("tier_b"))
            or c["tier"] == tier
        ]
    else:
        selected_cases = list(all_cases)

    if not selected_cases:
        raise ValueError("No holdout cases selected for ablation execution plan.")

    episodes: list[dict[str, Any]] = []
    for case_idx, c in enumerate(selected_cases, 1):
        cid = c["case_id"]
        if evaluation_stage not in c.get("eligible_stages", []):
            raise ValueError(
                f"Evaluation stage '{evaluation_stage}' is not eligible for holdout case '{cid}' "
                f"(eligible={c.get('eligible_stages')})"
            )
        for rep in range(1, n_repeats + 1):
            seed = seed_base + 100 * case_idx + rep
            for arm_id in ARM_ORDER:
                arm = arm_specs[arm_id]
                run_id = f"ABL-{cid}-{arm_id[:2]}-r{rep}"
                episodes.append({
                    "run_id": run_id,
                    "case_id": cid,
                    "base_design_id": c["base_design_id"],
                    "rtl_family": c["rtl_family"],
                    "holdout_tier": c["tier"],
                    "arm_id": arm_id,
                    "repeat_idx": rep,
                    "random_seed": seed,
                    "evaluation_stage": evaluation_stage,
                    "model_id": model_id,
                    "tool_catalog_sha256": tool_catalog_sha256,
                    "freeze_bundle_sha256": manifest["freeze_bundle_sha256"],
                    "budget": budget,
                    "arm_flags": {
                        "kb_retrieval_enabled": arm["kb_retrieval_enabled"],
                        "modelspec_checker_enabled": arm["modelspec_checker_enabled"],
                        "short_term_reflexion_enabled": arm["short_term_reflexion_enabled"],
                        "long_term_overlay_enabled": arm["long_term_overlay_enabled"],
                        "holdout_promotion_blocked": True,
                    },
                    "env": arm_environment_bundle(arm_id, seed, cid),
                })

    return {
        "schema_version": "pd07-ablation-execution-plan-v1",
        "generated_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "freeze_bundle_sha256": manifest["freeze_bundle_sha256"],
        "evaluation_stage": evaluation_stage,
        "model_id": model_id,
        "tool_catalog_sha256": tool_catalog_sha256,
        "repeats_per_arm": n_repeats,
        "selected_cases": [c["case_id"] for c in selected_cases],
        "episode_count": len(episodes),
        "holdout_aliases_armed": len(_load_all_holdout_aliases(manifest)),
        "episodes": episodes,
    }


def ingest_ablation_run_manifest(
    run_manifest: dict[str, Any],
    *,
    output_records_path: Path,
    output_summary_path: Path,
    allow_simulated: bool = False,
    require_min_repeats: bool = True,
) -> dict[str, Any]:
    """Ingest completed EDAgent run directories via edagent_adapter and compute full PD-07 statistics."""
    manifest, protocol = _load_manifest_and_protocol()
    verify_freeze_manifest_hashes(manifest)
    frozen_kb_ids = _load_frozen_kb_ids()

    provenance = str(run_manifest.get("data_provenance", "LIVE_SERVER_VERIFIED"))
    if provenance != "LIVE_SERVER_VERIFIED" and not allow_simulated:
        raise ValueError(
            "REFUSED_SIMULATED_TO_PRODUCTION: data_provenance is not LIVE_SERVER_VERIFIED. "
            "Pass allow_simulated=True and a temporary output path for dry-run tests."
        )
    if provenance != "LIVE_SERVER_VERIFIED" and output_summary_path.resolve() == DEFAULT_LIVE_SUMMARY.resolve():
        raise ValueError(
            "REFUSED_SIMULATED_TO_PRODUCTION: simulated runs cannot overwrite production reports/live_ablation_summary_v1.json."
        )

    records: list[dict[str, Any]] = []
    for entry in run_manifest["runs"]:
        run_dir = Path(entry["run_dir"])
        rec = load_edagent_dir_record(
            run_dir,
            run_id=str(entry["run_id"]),
            arm_id=str(entry["arm_id"]),
            repeat_idx=int(entry["repeat_idx"]),
            random_seed=int(entry["random_seed"]),
            evaluation_stage=str(entry["evaluation_stage"]),
            model_id=str(entry["model_id"]),
            tool_catalog_sha256=str(entry["tool_catalog_sha256"]),
            freeze_bundle_sha256=str(entry.get("freeze_bundle_sha256") or manifest["freeze_bundle_sha256"]),
            budget=dict(entry["budget"]),
            frozen_kb_ids=frozen_kb_ids,
            token_usage=entry.get("token_usage"),
            agent_llm_seconds=float(entry.get("agent_llm_seconds", 0.0)),
            early_stopped_runs=int(entry.get("early_stopped_runs", 0)),
            early_stop_saved_seconds=float(entry.get("early_stop_saved_seconds", 0.0)),
            runs_to_legal_routable=entry.get("runs_to_legal_routable"),
            hard_constraint_relaxation_count=int(entry.get("hard_constraint_relaxation_count", 0)),
            unsupported_metric_refusals=int(entry.get("unsupported_metric_refusals", 0)),
            holdout_promoted_entries_count=int(entry.get("holdout_promoted_entries_count", 0)),
            promoted_kb_case_ids=list(entry.get("promoted_kb_case_ids") or []),
            data_provenance=provenance,
        )
        records.append(rec)

    summary = aggregate_ablation_records(
        records,
        manifest,
        protocol,
        require_min_repeats=require_min_repeats,
        verify_manifest_disk_hashes=True,
    )

    output_records_path.parent.mkdir(parents=True, exist_ok=True)
    output_records_path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output_summary_path.parent.mkdir(parents=True, exist_ok=True)
    output_summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"records_count": len(records), "summary": summary}


def run_simulated_ablation_e2e(
    out_dir: Path,
    *,
    cases: list[str] | None = None,
    repeats: int = 3,
) -> dict[str, Any]:
    """Execute full local E2E ablation dry-run exercising planner, ShortTermMemory, HostPromotionGate, adapter, and aggregator."""
    manifest, protocol = _load_manifest_and_protocol()
    plan = build_ablation_execution_plan(
        manifest,
        protocol,
        cases=cases or ["ariane133", "ariane136", "bp_be", "bp_multi"],
        repeats=repeats,
        evaluation_stage="L1_real_macro_legal",
        model_id="sim-locked-model-v1",
        tool_catalog_sha256="b" * 64,
    )

    # Arm real EDA-PD-06 HostPromotionGate with all 36 holdout aliases to prove zero holdout backflow
    gate = HostPromotionGate(
        holdout_case_ids=_load_all_holdout_aliases(manifest),
        verify_local_evidence_files=False,
    )
    holdout_blocks_verified = 0

    runs_root = out_dir / "mock_edagent_runs"
    runs_root.mkdir(parents=True, exist_ok=True)
    manifest_entries: list[dict[str, Any]] = []

    arm_profiles = {
        "G0_no_kb": {"runs": 9, "hpwl_mult": 1.00, "wall": 420.0, "tokens": 18000, "cites": []},
        "G1_static_kb": {"runs": 6, "hpwl_mult": 0.94, "wall": 310.0, "tokens": 15200, "cites": ["KB-LIT-002", "KB-HEU-001"]},
        "G2_static_kb_plus_dual_reflexion": {"runs": 4, "hpwl_mult": 0.89, "wall": 230.0, "tokens": 13400, "cites": ["KB-LIT-002", "KB-RFL-001"]},
    }
    base_hpwl_map = {"ariane133": 240000.0, "ariane136": 260000.0, "bp_be": 98000.0, "bp_multi": 165000.0, "bp": 210000.0, "bp_quad": 820000.0}

    for ep in plan["episodes"]:
        rid = ep["run_id"]
        cid = ep["case_id"]
        arm_id = ep["arm_id"]
        prof = arm_profiles[arm_id]
        rdir = runs_root / rid
        rdir.mkdir(parents=True, exist_ok=True)

        # Exercise ShortTermMemory isolation & verify HostPromotionGate rejects holdout promotion on G2
        if arm_id == "G2_static_kb_plus_dual_reflexion":
            stm = ShortTermMemory(rdir / "stm")
            task_stub = {
                "run": rid,
                "state_id": f"st_{rid}",
                "contract": {
                    "case_id": cid,
                    "backend_version": "catalog-nangate-full-v1",
                    "goal": "macro_legal",
                },
            }
            rcpt = stm.record_receipt(task_stub, "mp_stage_run", {"case_id": cid}, {"status": "ok"})
            stm.reflect(
                task_stub,
                state_id=f"st_{rid}",
                evidence_ids=[rcpt["id"]],
                lesson=f"Holdout {cid} dry-run observation stays strictly inside task scope.",
                next_action="Preserve hard constraints; never promote holdout entry.",
            )
            probe = {
                "schema_version": "pd02-knowledge-entry-v1",
                "entry_id": f"KB-HOLDOUT-PROBE-{ep['repeat_idx']}",
                "title": f"Blocked holdout probe for {cid}",
                "source_type": "success_case",
                "polarity": "positive",
                "authority": "reference_data_only",
                "source": {"source_ref": f"{rdir}/metrics.json", "section_or_page": "dry-run", "content_version": "v1", "citation": "probe"},
                "applicability": {"pdks": ["nangate45"], "stages": ["floorplan"], "backend_versions": ["catalog-nangate-full-v1"], "case_ids": [cid], "macro_scale": {"min_macros": 1, "max_macros": 256}, "evaluation_levels": ["L1_real_macro_legal"]},
                "preconditions": ["holdout probe"],
                "content": {"summary": "Holdout probe entry that must be blocked by Gate 3.", "recommendation": "Do not promote.", "rationale": "Isolation test.", "limitations": ["holdout"], "related_rule_ids": ["MS-CORE_BOUNDARY"]},
                "verification": {"status": "verified_from_run", "host_verified": True, "state_id": f"st_{rid}", "evidence_refs": [{"path": f"{rdir}/metrics.json", "sha256": hashlib.sha256(rid.encode()).hexdigest(), "kind": "metrics_json"}], "metrics_snapshot": {"pin_based_hpwl_um": 100.0}, "reviewed_at": "2026-12-23", "reviewed_by": "host_promotion_gate_v1"},
            }
            dec = gate.evaluate(probe, source_case_id=cid)
            if dec["outcome"] == "REJECTED" and "holdout_case_promotion_blocked" in dec["rejection_codes"]:
                holdout_blocks_verified += 1
            else:
                raise IsolationViolationError(f"HostPromotionGate failed to block holdout probe for {cid}: {dec}")

        jitter = (ep["repeat_idx"] - 2) * 0.01
        hpwl_val = round(base_hpwl_map.get(cid, 100000.0) * (prof["hpwl_mult"] + jitter), 3)
        acc = {
            "case_id": cid,
            "case_run_passed": True,
            "macro_placement": {"passed": True},
            "independent": {"passed": True, "units_dbu_per_micron": 2000},
            "full_backend_workflow_completed": False,
        }
        met = {
            "case_id": cid,
            "dbu_per_micron": 2000,
            "hpwl_microns": hpwl_val,
            "hpwl_definition": "pin_based_hpwl_um",
            "executions": prof["runs"],
            "elapsed_wall_seconds": prof["wall"],
            "model_reservations": prof["runs"] * 2,
            "maker_calls": 1,
        }
        mem = {
            "receipts": [
                {
                    "tool": "mp_task_retrieve",
                    "reference_data": {"results": [{"entry_id": eid} for eid in prof["cites"]]},
                }
            ]
        }
        (rdir / "acceptance.json").write_text(json.dumps(acc, indent=2) + "\n", encoding="utf-8")
        (rdir / "metrics.json").write_text(json.dumps(met, indent=2) + "\n", encoding="utf-8")
        (rdir / "memory.json").write_text(json.dumps(mem, indent=2) + "\n", encoding="utf-8")

        prompt_tok = int(prof["tokens"] * 0.7)
        comp_tok = prof["tokens"] - prompt_tok
        manifest_entries.append({
            **{k: ep[k] for k in ("run_id", "arm_id", "repeat_idx", "random_seed", "evaluation_stage", "model_id", "tool_catalog_sha256", "freeze_bundle_sha256", "budget")},
            "run_dir": str(rdir),
            "token_usage": {"prompt_tokens": prompt_tok, "completion_tokens": comp_tok, "total_tokens": prof["tokens"], "context_json_chars": prof["tokens"] * 4},
            "agent_llm_seconds": round(prof["runs"] * 3.5, 2),
            "early_stopped_runs": 1 if arm_id == "G2_static_kb_plus_dual_reflexion" else 0,
            "early_stop_saved_seconds": 180.0 if arm_id == "G2_static_kb_plus_dual_reflexion" else 0.0,
            "runs_to_legal_routable": prof["runs"],
            "hard_constraint_relaxation_count": 0,
            "holdout_promoted_entries_count": 0,
            "promoted_kb_case_ids": [],
        })

    run_manifest = {
        "schema_version": "pd07-ablation-run-manifest-v1",
        "data_provenance": "SIMULATED_DRY_RUN_SMOKE_ONLY",
        "runs": manifest_entries,
    }
    res = ingest_ablation_run_manifest(
        run_manifest,
        output_records_path=out_dir / "simulated_ablation_records.json",
        output_summary_path=out_dir / "simulated_ablation_summary.json",
        allow_simulated=True,
        require_min_repeats=True,
    )
    return {
        "mode": "simulate_ablation_e2e",
        "data_provenance": "SIMULATED_DRY_RUN_SMOKE_ONLY",
        "episodes_planned": plan["episode_count"],
        "records_ingested": res["records_count"],
        "holdout_blocks_verified": holdout_blocks_verified,
        "comparability_passed": res["summary"]["comparability_audit"]["all_invariants_passed"],
        "holdout_leakage_count": res["summary"]["isolation_audit"]["holdout_leakage_count"],
        "g2_vs_g0_runs_reduction_pct": res["summary"]["milestone_assessment"]["g2_vs_g0_runs_reduction_pct"],
        "conclusion": res["summary"]["milestone_assessment"]["conclusion"],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="EDA-PD-07 three-arm ablation execution planner & live ingester")
    ap.add_argument("--plan", action="store_true", help="Emit paired-seed three-arm ablation execution plan")
    ap.add_argument("--tier", type=str, default=None, help="Filter holdout tier (tier_a or tier_b)")
    ap.add_argument("--cases", nargs="*", default=None, help="Explicit subset of frozen holdout case_ids")
    ap.add_argument("--repeats", type=int, default=3, help="Repeats per arm (>= 3)")
    ap.add_argument("--stage", type=str, default="L1_real_macro_legal", help="Locked evaluation stage")
    ap.add_argument("--model-id", type=str, default="locked-ablation-model-v1")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON output path for --plan")
    ap.add_argument("--simulate-e2e", type=Path, default=None, help="Run pure-local simulated E2E into <tmp_dir>")
    ap.add_argument("--ingest-manifest", type=Path, default=None, help="Ingest completed live EDAgent run manifest JSON")
    ap.add_argument("--records-out", type=Path, default=ROOT / "data/live_ablation_records_v1.json")
    ap.add_argument("--summary-out", type=Path, default=DEFAULT_LIVE_SUMMARY)
    args = ap.parse_args()

    if args.simulate_e2e is not None:
        out = run_simulated_ablation_e2e(args.simulate_e2e, cases=args.cases, repeats=args.repeats)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    if args.ingest_manifest is not None:
        rm = json.loads(args.ingest_manifest.read_text(encoding="utf-8"))
        res = ingest_ablation_run_manifest(
            rm,
            output_records_path=args.records_out,
            output_summary_path=args.summary_out,
            allow_simulated=False,
        )
        print(
            f"Ingested {res['records_count']} live ablation records -> {args.summary_out} "
            f"(leakage={res['summary']['isolation_audit']['holdout_leakage_count']})"
        )
        return

    manifest, protocol = _load_manifest_and_protocol()
    plan = build_ablation_execution_plan(
        manifest,
        protocol,
        cases=args.cases,
        tier=args.tier,
        repeats=args.repeats,
        evaluation_stage=args.stage,
        model_id=args.model_id,
    )
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Saved ablation plan ({plan['episode_count']} episodes) -> {args.out}")
    else:
        print(json.dumps(plan, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
