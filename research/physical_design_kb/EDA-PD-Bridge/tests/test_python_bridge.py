"""Cross-module Python integration tests connecting EDA-PD-02/03/04/06/07/08 to live read-only EDAgent."""
from __future__ import annotations

import json
import shutil
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

BRIDGE_ROOT = Path(__file__).resolve().parents[1]
if str(BRIDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(BRIDGE_ROOT))

from python.kb_bridge import (  # noqa: E402
    build_retriever,
    knowledge_for_dsh_host,
    retrieve,
    verify_kb_stage_parity,
)
from python.modelspec_bridge import (  # noqa: E402
    downgrade_to_algorithm_agent_spec,
    validate_and_check_modelspec,
    verify_toy_case_parity_with_edagent,
)
from python.paths import (  # noqa: E402
    PD04_ROOT,
    default_bridge_cache_root,
    resolve_edagent_root,
)
from python.reflexion_bridge import (  # noqa: E402
    FeedbackContractError,
    create_short_term_memory,
    load_holdout_case_aliases,
    promote_to_long_term_store,
    validate_feedback_payload,
)

from pd02_contracts import ContractError  # noqa: E402
from short_term_memory import ShortTermMemoryError  # noqa: E402


class TestPythonEdagentBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.edagent_root = resolve_edagent_root()
        cls.test_tmp = default_bridge_cache_root() / "pytest_python_bridge"
        if cls.test_tmp.exists():
            shutil.rmtree(cls.test_tmp)
        cls.test_tmp.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.test_tmp.exists():
            shutil.rmtree(cls.test_tmp, ignore_errors=True)

    def test_01_kb_bridge_consolidated_86_retrieve_and_receipt(self) -> None:
        retriever, meta = build_retriever(kb_mode="consolidated")
        self.assertGreaterEqual(meta["admitted_count"], 86)
        self.assertEqual(meta["blocked_count"], 0)

        state = {
            "state_id": "st_tinyram_bridge_001",
            "contract": {
                "case_id": "tinyram",
                "pdk": "nangate45",
                "goal": "full_backend",
                "backend_version": "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
            },
        }
        run_dir = self.test_tmp / "run_tinyram"
        resp = retrieve(
            run_dir,
            state,
            "bp_fe 宏面积占比 47.24% 导致 placer_run_mp 失败 扩核 1.6x",
            version="catalog-nangate-full-v1-ssh-bwrap-quality-v2",
            stage="floorplan",
            pdk="nangate45",
            persist_receipt=True,
        )
        self.assertEqual(resp["status"], "matched")
        self.assertGreaterEqual(len(resp["hits"]), 1)
        self.assertEqual(resp["authority"], "reference_data_only")
        self.assertTrue(Path(resp["evidence_ref"]).is_file())
        top = resp["hits"][0]
        for field in ("chunk_id", "source_ref", "section_or_page", "text", "reviewed_at", "backend_version"):
            self.assertIn(field, top)
        proj_top = resp["kb_bridge_meta"]["context_manager_projection"]["hits"][0]
        self.assertLessEqual(len(proj_top["excerpt"]), 240)

    def test_02_kb_bridge_version_interception_and_no_match(self) -> None:
        state = {
            "state_id": "st_version_guard",
            "contract": {
                "case_id": "tinyram",
                "pdk": "nangate45",
                "goal": "full_backend",
                "backend_version": "catalog-nangate-full-v1",
            },
        }
        # Explicit version mismatch matching macro_agent/knowledge.py lines 9-10
        resp_mismatch = retrieve(
            self.test_tmp / "run_ver_mismatch",
            state,
            "macro halo channel width",
            version="legacy-incompatible-v0",
            persist_receipt=False,
        )
        self.assertEqual(resp_mismatch["status"], "incompatible_version")
        self.assertEqual(resp_mismatch["hits"], [])

        # Out-of-scope query must fail closed with no_match
        resp_oos = retrieve(
            self.test_tmp / "run_oos",
            state,
            "quantum superconducting Josephson junction cryostat bias calibration",
            version="catalog-nangate-full-v1",
            persist_receipt=False,
        )
        self.assertEqual(resp_oos["status"], "no_match")
        self.assertEqual(resp_oos["hits"], [])

    def test_03_dsh_host_knowledge_dropin_contract(self) -> None:
        resp = knowledge_for_dsh_host(
            "weighted macro center HPWL fixed grid algorithm agent ModelSpec",
            backend_version="toy-geometry-v1",
        )
        self.assertEqual(resp["status"], "matched")
        self.assertEqual(resp["authority"], "reference_data_only")
        self.assertGreaterEqual(len(resp["hits"]), 1)
        self.assertGreaterEqual(resp["admitted_entries"], 86)
        for key in ("chunk_id", "source_ref", "lines", "content_version", "text", "score"):
            self.assertIn(key, resp["hits"][0])

    def test_04_algorithm_agent_real_toy_cases_full_parity(self) -> None:
        for fname in ("connected_groups.json", "blocked_channel.json"):
            case_path = self.edagent_root / "cases/toy" / fname
            self.assertTrue(case_path.is_file(), f"Missing EDAgent toy fixture: {case_path}")
            toy_case = json.loads(case_path.read_text(encoding="utf-8"))
            parity = verify_toy_case_parity_with_edagent(toy_case, edagent_root=self.edagent_root)
            self.assertTrue(parity["all_parity_checks_passed"], f"Parity failed on {fname}: {parity}")
            self.assertTrue(parity["legality_parity"])
            self.assertTrue(parity["hpwl_parity"])
            self.assertTrue(parity["unit_bridge_applied"])  # abstract_units <-> grid_unit
            self.assertEqual(parity["edagent_check_spec_status"], "accepted_template")
            self.assertTrue(parity["edagent_constraints_exact_match"])

    def test_05_modelspec_fail_closed_l1_refusal_and_conflict(self) -> None:
        tiny_spec = json.loads((PD04_ROOT / "examples/tinyram_modelspec_valid.json").read_text(encoding="utf-8"))
        tiny_layout = json.loads((PD04_ROOT / "examples/tinyram_layout_state.json").read_text(encoding="utf-8"))

        # L1 physical ModelSpec MUST NOT downgrade into L0 toy algorithm_agent
        with self.assertRaises(ContractError):
            downgrade_to_algorithm_agent_spec(tiny_spec, method="illegal L1->L0 downgrade", verify_with_edagent=False)

        # Unsupported metric at L1 MUST fail closed
        bad_metric_spec = json.loads(json.dumps(tiny_spec))
        bad_metric_spec["objective"]["primary_metric"] = "routed_tns_ps"
        with self.assertRaises(ContractError):
            validate_and_check_modelspec(bad_metric_spec, tiny_layout)

        # Conflicting hard constraints MUST return ABORT_SPEC_CONFLICT with relaxed=False
        conflict_spec = json.loads(json.dumps(tiny_spec))
        for hc in conflict_spec["hard_constraints"]:
            if hc["rule_id"] == "MS-MACRO_AREA_RATIO_CAP":
                hc["params"]["max_ratio"] = 0.05  # tinyram actual ratio is ~0.1775 -> impossible
        res = validate_and_check_modelspec(conflict_spec, tiny_layout)
        self.assertEqual(res["status"], "ABORT_SPEC_CONFLICT")
        self.assertTrue(res["conflict_detected"])
        self.assertTrue(res["conflict_policy_enforced"])
        self.assertFalse(res["passed_hard_constraints"])
        self.assertIn("MS-MACRO_AREA_RATIO_CAP", res["violated_rule_ids"])

    def test_06_feedback_validation_short_term_isolation_and_holdout_gate(self) -> None:
        valid_sha = "a" * 64
        # Reject fabricated L3 metric at L1
        with self.assertRaises(FeedbackContractError):
            validate_feedback_payload(
                {
                    "case_id": "tinyram",
                    "state_id": "st_001",
                    "evaluation_stage": "L1_real_macro_legal",
                    "metrics_snapshot": {"pin_based_hpwl_um": 277.69, "drc_violations": 0},
                    "evidence_refs": [{"path": "runs/tinyram/receipt.json", "sha256": valid_sha}],
                }
            )

        # Accept valid null-safe L1 feedback
        ok_res = validate_feedback_payload(
            {
                "case_id": "tinyram",
                "state_id": "st_001",
                "evaluation_stage": "L1_real_macro_legal",
                "metrics_snapshot": {"pin_based_hpwl_um": 277.69, "drc_violations": None, "wns_ns": None},
                "evidence_refs": [{"path": "runs/tinyram/receipt.json", "sha256": valid_sha}],
            }
        )
        self.assertTrue(ok_res["valid"])
        self.assertTrue(ok_res["long_term_promotion_allowed"])

        # Holdout feedback flagged as non-promotable
        ho_res = validate_feedback_payload(
            {
                "case_id": "ariane133_sky130",
                "state_id": "st_ho_001",
                "evaluation_stage": "L1_real_macro_legal",
                "metrics_snapshot": {"pin_based_hpwl_um": 120000.0, "drc_violations": None},
                "evidence_refs": [{"path": "runs/ariane133/receipt.json", "sha256": valid_sha}],
            }
        )
        self.assertTrue(ho_res["is_holdout_case"])
        self.assertFalse(ho_res["long_term_promotion_allowed"])
        self.assertEqual(len(load_holdout_case_aliases()), 36)

        # Short-term cross-task isolation
        stm = create_short_term_memory("bridge_run_iso", storage_dir=self.test_tmp / "stm")
        task_a = {
            "run": "run_a",
            "state_id": "st_a",
            "contract": {"case_id": "tinyram", "backend_version": "catalog-nangate-full-v1", "goal": "full_backend"},
        }
        task_b = {
            "run": "run_b",
            "state_id": "st_b",
            "contract": {"case_id": "swerv_nangate45", "backend_version": "swerv-nangate-native-v1", "goal": "full_backend"},
        }
        rec_a = stm.record_receipt(task_a, "mp_task_observe", {"stage": "macro_placement"}, {"status": "ok"})
        with self.assertRaises(ShortTermMemoryError):
            stm.reflect(task_b, state_id="st_b", evidence_ids=[rec_a["id"]], lesson="Cross-task hijack", next_action="none")

        # 8-gate HostPromotionGate MUST block holdout case promotion at Gate 3
        holdout_candidate = {
            "schema_version": "pd02-knowledge-entry-v1",
            "entry_id": "KB-RFL-999",
            "title": "Holdout leakage probe for ariane133",
            "source_type": "success_case",
            "summary": "Probe candidate attempting to promote a frozen Tier-A holdout case into long-term KB.",
            "body": "Attempted holdout backflow test.",
            "applicability": {
                "pdk": ["nangate45"],
                "stages": ["placement"],
                "case_ids": ["ariane133"],
                "backend_versions": ["catalog-nangate-full-v1"],
            },
            "evidence_refs": [{"kind": "server_receipt", "path": "runs/ariane133/r.json", "sha256": valid_sha}],
            "verification": {
                "status": "verified",
                "host_verified": True,
                "verified_by": "test",
                "verified_at": "2026-12-15T00:00:00+08:00",
                "state_id": "st_ho_999",
            },
            "lifecycle": {"status": "active", "version": 1},
            "authority": "reference_data_only",
        }
        promo = promote_to_long_term_store(
            holdout_candidate,
            overlay_path=self.test_tmp / "overlay.json",
            audit_log_path=self.test_tmp / "audit.jsonl",
            source_case_id="ariane133",
            verify_local_evidence_files=False,
        )
        self.assertEqual(promo["decision"]["outcome"], "REJECTED")
        self.assertIn("holdout_case_promotion_blocked", promo["decision"]["rejection_codes"])
        self.assertFalse(promo["decision"]["holdout_check_passed"])
        self.assertEqual(promo["overlay_entry_count"], 0)

    def test_07_zero_invasive_write_guard_and_stage_parity(self) -> None:
        # When running standalone (EDAgent outside BRIDGE_ROOT), refuse writing directly into EDAgent root
        if not str(BRIDGE_ROOT).startswith(str(self.edagent_root)):
            state = {
                "state_id": "st_guard",
                "contract": {"case_id": "tinyram", "backend_version": "catalog-nangate-full-v1", "goal": "full_backend"},
            }
            with self.assertRaises(PermissionError):
                retrieve(self.edagent_root / "runs_should_not_write", state, "tinyram", persist_receipt=True)

        expected_stages = [
            "clock",
            "diagnosis",
            "evolution",
            "floorplan",
            "input",
            "optimization",
            "placement",
            "routing",
            "verification",
        ]
        parity = verify_kb_stage_parity(expected_stages, kb_mode="consolidated")
        self.assertTrue(parity["exact_match"])
        self.assertGreaterEqual(parity["total_entries"], 86)


if __name__ == "__main__":
    unittest.main(verbosity=2)
