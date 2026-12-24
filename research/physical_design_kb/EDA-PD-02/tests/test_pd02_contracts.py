"""Unit tests for EDA-PD-02 Interface Contract v1."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pd02_contracts import (  # noqa: E402
    ContractError,
    LEGACY_CONSTRAINTS,
    project_for_context_manager,
    retrieve_knowledge,
    to_legacy_algorithm_agent_spec,
    validate_knowledge_entry,
    validate_model_spec,
)


class TestPD02SchemasAndExamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.valid_entries = json.loads((ROOT / "examples/knowledge_entries_valid.json").read_text(encoding="utf-8"))
        cls.invalid_entries = json.loads((ROOT / "examples/knowledge_entries_invalid.json").read_text(encoding="utf-8"))
        cls.retrieval_cases = json.loads((ROOT / "examples/retrieval_examples.json").read_text(encoding="utf-8"))
        cls.modelspec_cases = json.loads((ROOT / "examples/model_spec_examples.json").read_text(encoding="utf-8"))

    def test_schema_files_valid_json(self):
        for name in ("knowledge_entry.schema.json", "retrieval_api.schema.json", "model_spec_template.schema.json"):
            obj = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertEqual(obj["$schema"], "https://json-schema.org/draft/2020-12/schema")
            self.assertIn("title", obj)

    def test_valid_knowledge_entries_pass_admission(self):
        self.assertGreaterEqual(len(self.valid_entries), 4)
        for entry in self.valid_entries:
            out = validate_knowledge_entry(entry, require_active_admission=True)
            self.assertEqual(out["authority"], "reference_data_only")

    def test_invalid_knowledge_entries_rejected(self):
        for case in self.invalid_entries:
            with self.subTest(case=case["test_case_name"]):
                with self.assertRaises(ContractError) as ctx:
                    validate_knowledge_entry(case["entry"], require_active_admission=True)
                self.assertIn(case["expected_error_keyword"], str(ctx.exception))

    def test_unverified_entries_never_returned_by_retriever(self):
        mixed = self.valid_entries + [c["entry"] for c in self.invalid_entries]
        req = {
            "schema_version": "pd02-retrieval-request-v1",
            "query": "把全部宏推向右上角 DRC 违规",
            "backend_version": "catalog-nangate-full-v1-ssh-bwrap-quality-v2",
            "state_id": "state_abc12345",
            "filters": {"pdk": "nangate45", "stage": "placement"},
        }
        resp = retrieve_knowledge(mixed, req)
        hit_ids = {h["entry_id"] for h in resp["hits"]}
        self.assertFalse(any(eid.startswith("KB-BAD-") for eid in hit_ids))
        blocked = [e for e in resp["excluded"] if e["reason"] == "unverified_entry_blocked"]
        self.assertEqual(len(blocked), len(self.invalid_entries))

    def test_retrieval_in_scope_match_and_context_manager_compat(self):
        case = self.retrieval_cases["in_scope_matched"]
        resp = retrieve_knowledge(self.valid_entries, case["request"])
        self.assertEqual(resp["status"], case["expected_status"])
        self.assertEqual(resp["authority"], "reference_data_only")
        self.assertGreaterEqual(len(resp["hits"]), 1)
        self.assertEqual(resp["hits"][0]["entry_id"], case["expected_top_entry_id"])

        # Verify exact projection expected by dsh/context-manager.mjs
        compact = project_for_context_manager(resp)
        self.assertEqual(compact["status"], "matched")
        self.assertTrue(compact["evidence_ref"].startswith("retrieval/"))
        for h in compact["hits"]:
            self.assertTrue(h["chunk_id"])
            self.assertTrue(h["source_ref"])
            self.assertTrue(h["section_or_page"])
            self.assertLessEqual(len(h["excerpt"]), 240)

    def test_retrieval_out_of_scope_returns_no_match(self):
        case = self.retrieval_cases["out_of_scope_no_match"]
        resp = retrieve_knowledge(self.valid_entries, case["request"])
        self.assertEqual(resp["status"], "no_match")
        self.assertEqual(len(resp["hits"]), 0)
        self.assertTrue(resp["no_match_reason"])

    def test_retrieval_version_mismatch_returns_incompatible_version(self):
        case = self.retrieval_cases["version_mismatch_blocked"]
        resp = retrieve_knowledge(self.valid_entries, case["request"])
        self.assertEqual(resp["status"], "incompatible_version")
        self.assertEqual(len(resp["hits"]), 0)
        self.assertTrue(any(e["reason"] == "document_backend_incompatible" for e in resp["excluded"]))

    def test_modelspec_valid_l0_and_legacy_algorithm_agent_bridge(self):
        spec = self.modelspec_cases["valid_l0_toy_compatible"]
        validate_model_spec(spec)
        legacy = to_legacy_algorithm_agent_spec(spec, method="bounded pairwise swap")
        self.assertEqual(legacy["metric"], "weighted_macro_center_hpwl")
        self.assertEqual(sorted(legacy["hard_constraints"]), sorted(LEGACY_CONSTRAINTS))
        self.assertEqual(
            set(legacy.keys()),
            {"metric", "units", "variables", "hard_constraints", "method", "assumptions", "limitations"},
        )

    def test_modelspec_valid_l1_nangate45(self):
        spec = self.modelspec_cases["valid_l1_nangate45_macro_floorplan"]
        out = validate_model_spec(spec)
        self.assertEqual(out["units"]["dbu_per_micron"], 2000)
        self.assertEqual(out["conflict_policy"], "report_and_abort_never_relax_hard_constraints")

    def test_modelspec_rejects_unsupported_metric_and_conflicts(self):
        for key in (
            "invalid_unsupported_metric_l0",
            "invalid_mixed_unit_unnormalized_weighted",
            "invalid_movable_fixed_overlap",
        ):
            case = self.modelspec_cases[key]
            with self.subTest(case=case["test_case_name"]):
                with self.assertRaises(ContractError) as ctx:
                    validate_model_spec(case["spec"])
                self.assertIn(case["expected_error"], str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
