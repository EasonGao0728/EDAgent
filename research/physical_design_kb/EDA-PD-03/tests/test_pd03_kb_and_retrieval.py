"""Comprehensive unit tests for EDA-PD-03 Expert Knowledge Base v1 and Upgraded Retriever."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_PD03 = Path(__file__).resolve().parents[1]
ROOT_PD02 = ROOT_PD03.parent / "EDA-PD-02"

sys.path.insert(0, str(ROOT_PD03 / "src"))
sys.path.insert(0, str(ROOT_PD02 / "src"))

from eval_runner import evaluate_quarantine_gate, run_full_evaluation  # noqa: E402
from kb_validator import KBValidationError, audit_knowledge_base, validate_entry  # noqa: E402
from pd02_contracts import validate_knowledge_entry as pd02_validate  # noqa: E402
from pd03_retriever import (  # noqa: E402
    PD03Retriever,
    project_for_context_manager,
    retrieve_legacy_compatible,
)


class TestPD03KnowledgeBaseAndRetriever(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.kb_path = ROOT_PD03 / "data/knowledge_base_v1.json"
        cls.reg_path = ROOT_PD03 / "data/source_registry.json"
        cls.quarantine_path = ROOT_PD03 / "data/quarantine_unverified_samples.json"
        cls.bench_path = ROOT_PD03 / "eval/benchmark_v1.json"

        cls.entries = json.loads(cls.kb_path.read_text(encoding="utf-8"))
        cls.registry = json.loads(cls.reg_path.read_text(encoding="utf-8"))
        cls.quarantine = json.loads(cls.quarantine_path.read_text(encoding="utf-8"))
        cls.benchmark = json.loads(cls.bench_path.read_text(encoding="utf-8"))
        cls.retriever = PD03Retriever(cls.entries)

    def test_01_kb_audit_and_pd02_contract_parity(self) -> None:
        audit = audit_knowledge_base(self.kb_path, self.reg_path, check_local_files=True)
        self.assertTrue(audit["passed"], msg=f"KB audit failed: {audit}")
        self.assertGreaterEqual(audit["total_entries"], 40)
        self.assertEqual(audit["schema_valid_count"], audit["total_entries"])
        self.assertEqual(len(audit["coverage"]["source_types"]), 6)
        self.assertEqual(len(audit["coverage"]["stages"]), 9)
        self.assertTrue(audit["compaction_240_safe"])
        self.assertEqual(audit["traceability"]["traceability_rate"], 1.0)
        self.assertEqual(audit["traceability"]["failures"], [])

        # Cross-validate every single entry directly against EDA-PD-02 reference validator
        for entry in self.entries:
            pd02_validate(entry, require_active_admission=True)

    def test_02_quarantine_gate_blocks_100_percent(self) -> None:
        for item in self.quarantine:
            with self.assertRaises(KBValidationError):
                validate_entry(item["entry"], require_active_admission=True)

        qres = evaluate_quarantine_gate(self.entries, self.quarantine)
        self.assertTrue(qres["passed"], msg=f"Quarantine leak: {qres}")
        self.assertEqual(qres["quarantine_block_rate"], 1.0)
        self.assertEqual(qres["leaked_ids"], [])

    def test_03_seven_dimensional_metadata_filtering(self) -> None:
        # source_types + polarity + evaluation_level filters
        resp = self.retriever.retrieve({
            "schema_version": "pd02-retrieval-request-v1",
            "query": "bp_fe 宏占比 47.24% placer_run_mp 失败",
            "backend_version": "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
            "state_id": "test_meta_filter_01",
            "filters": {
                "pdk": "nangate45",
                "stage": "placement",
                "case_id": "bp_fe",
                "macro_count": 11,
                "source_types": ["failure_postmortem"],
                "polarity": "negative",
                "evaluation_level": "L1_real_macro_legal",
                "include_cross_case": True,
            },
            "top_k": 3,
            "min_score": 0.25,
        })
        self.assertEqual(resp["status"], "matched")
        self.assertEqual(resp["hits"][0]["entry_id"], "KB-FP-001")
        for h in resp["hits"]:
            self.assertEqual(h["source_type"], "failure_postmortem")
            self.assertEqual(h["polarity"], "negative")

        # macro_count out-of-range should block tinyram-only 2-macro entries when macro_count=11
        resp_scale = self.retriever.retrieve({
            "schema_version": "pd02-retrieval-request-v1",
            "query": "tinyram 1041 DRC 金属短路",
            "backend_version": "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
            "state_id": "test_meta_filter_02",
            "filters": {
                "pdk": "nangate45",
                "stage": "verification",
                "case_id": "tinyram",
                "macro_count": 11,
                "include_cross_case": False,
            },
            "top_k": 3,
            "min_score": 0.25,
        })
        self.assertEqual(resp_scale["status"], "no_match")
        self.assertEqual(resp_scale["hits"], [])

    def test_04_version_incompatibility_blocks_even_with_cross_case_true(self) -> None:
        resp = self.retriever.retrieve({
            "schema_version": "pd02-retrieval-request-v1",
            "query": "OpenROAD Hier-RTLMP 与 iEDA iPL 跨工具交接 capability_gap",
            "backend_version": "openroad-unqualified-v2-beta",
            "state_id": "test_version_block_01",
            "filters": {"pdk": "nangate45", "stage": "placement", "macro_count": 10, "include_cross_case": True},
            "top_k": 3,
            "min_score": 0.25,
        })
        self.assertEqual(resp["status"], "incompatible_version")
        self.assertEqual(resp["hits"], [])
        self.assertTrue(
            any(ex["entry_id"] == "KB-DOC-006" and ex["reason"] == "document_backend_incompatible" for ex in resp["excluded"])
        )

    def test_05_out_of_scope_no_match_even_without_filters(self) -> None:
        oos_queries = [
            "3D 混合键合 TSV 硅通孔散热与热应力签核规范",
            "Cadence Innovus place_opt_design 商业脚本调参与 Quantus QRC 寄生提取",
            "模拟运算放大器共质心差分对电容阵列匹配与对称版图绘法",
            "TSMC 3nm FinFET GAA EUV 光刻 OPC 光学邻近修正",
        ]
        for idx, q in enumerate(oos_queries, 1):
            resp = self.retriever.retrieve({
                "schema_version": "pd02-retrieval-request-v1",
                "query": q,
                "backend_version": "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
                "state_id": f"test_oos_nofilter_{idx:02d}",
                "filters": {},
                "top_k": 3,
                "min_score": 0.25,
            })
            self.assertEqual(resp["status"], "no_match", msg=f"Spurious hit for '{q}': {resp['hits']}")
            self.assertEqual(resp["hits"], [])

    def test_06_invalid_query_fails_closed(self) -> None:
        for bad_req in [
            {"schema_version": "pd02-retrieval-request-v1", "query": "   ", "backend_version": "v1", "state_id": "abcdef12"},
            {"schema_version": "pd02-retrieval-request-v1", "query": "tinyram", "backend_version": "", "state_id": "abcdef12"},
            {"schema_version": "pd02-retrieval-request-v1", "query": "tinyram", "backend_version": "v1", "state_id": "123"},
        ]:
            resp = self.retriever.retrieve(bad_req)
            self.assertEqual(resp["status"], "invalid_query")
            self.assertEqual(resp["hits"], [])

    def test_07_context_manager_compaction_and_legacy_bridge(self) -> None:
        state = {
            "state_id": "3bef2b4c287e5596b148e4b2",
            "contract": {
                "case_id": "tinyram",
                "pdk": "nangate45",
                "backend_version": "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
                "goal": "full_backend",
            },
        }
        with tempfile.TemporaryDirectory() as td:
            resp = retrieve_legacy_compatible(
                self.retriever,
                td,
                state,
                "tinyram 1041 DRC 金属短路 基线",
                "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
                stage="verification",
                macro_count=2,
            )
            self.assertEqual(resp["status"], "matched")
            self.assertEqual(resp["hits"][0]["entry_id"], "KB-DRC-001")
            self.assertTrue(Path(resp["evidence_ref"]).is_file())

            # Context-manager projection contract (dsh/context-manager.mjs lines 84-88)
            proj = project_for_context_manager(resp)
            self.assertEqual(set(proj.keys()), {"query", "status", "evidence_ref", "hits"})
            for h in proj["hits"]:
                self.assertEqual(set(h.keys()), {"chunk_id", "source_ref", "section_or_page", "excerpt"})
                self.assertLessEqual(len(h["excerpt"]), 240)

            # Legacy version mismatch check (macro_agent/knowledge.py line 9)
            bad = retrieve_legacy_compatible(self.retriever, td, state, "tinyram DRC", "wrong-backend-v0")
            self.assertEqual(bad["status"], "incompatible_version")
            self.assertEqual(bad["hits"], [])

    def test_08_determinism_repeatability(self) -> None:
        req = self.benchmark["queries"][0]["request"]
        r1 = self.retriever.retrieve(req)
        r2 = self.retriever.retrieve(req)
        self.assertEqual(r1, r2)
        self.assertEqual(r1["evidence_ref"], r2["evidence_ref"])

    def test_09_full_76_query_benchmark_passes_all_acceptance_gates(self) -> None:
        res = run_full_evaluation(save_path=None)
        self.assertTrue(res["all_gates_passed"], msg=f"Gates failed: {res['acceptance_gates']}")
        m = res["pd03_upgraded"]["metrics"]
        self.assertGreaterEqual(m["total_queries"], 60)
        self.assertGreaterEqual(m["recall_at_3"], 0.85)
        self.assertGreaterEqual(m["no_match_accuracy"], 0.95)
        self.assertEqual(m["version_interception_rate"], 1.0)
        self.assertEqual(m["source_traceability_rate"], 1.0)
        # Verify 100% of active KB entries are covered by gold labels in benchmark_v1.json
        all_ids = {e["entry_id"] for e in self.entries}
        covered_ids = {eid for q in self.benchmark["queries"] for eid in q["gold_entry_ids"]}
        self.assertEqual(all_ids, covered_ids)


if __name__ == "__main__":
    unittest.main()
