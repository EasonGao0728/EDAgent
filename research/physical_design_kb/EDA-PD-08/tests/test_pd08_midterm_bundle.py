"""End-to-end verification tests for EDA-PD-08 Midterm Delivery Bundle."""
from __future__ import annotations

import json
import re
import sys
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from asset_packager import build_midterm_manifest  # noqa: E402
from kb_m4_expansion import validate_and_evaluate_m4_expansion  # noqa: E402
from showcase_renderer import render_showcase_html  # noqa: E402
from workbench_demo import run_all_demo_scenes  # noqa: E402


class TestPD08MidtermBundle(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.kb_bundle, cls.manifest = build_midterm_manifest()
        cls.transcript = run_all_demo_scenes()

    def test_upstream_119_files_integrity_zero_tampering(self) -> None:
        ua = self.manifest["upstream_integrity_audit"]
        self.assertTrue(ua["all_checksum_manifests_passed"], msg=f"Failed files: {ua['failed_files']}")
        self.assertEqual(ua["failed_files"], [])
        self.assertGreaterEqual(ua["total_verified_files"], 119)
        self.assertEqual(len(ua["modules"]), 7)
        self.assertTrue(all(m["verified_ok"] for m in ua["modules"]))

    def test_kb_asset_consolidation_zero_duplicates_and_zero_holdout_leak(self) -> None:
        ks = self.manifest["kb_asset_summary"]
        self.assertEqual(ks["verified_static_count"], 48)
        self.assertEqual(ks["verified_m4_expansion_count"], 36)
        self.assertGreaterEqual(ks["verified_reflexion_overlay_count"], 2)
        self.assertGreaterEqual(ks["total_verified_active_entries"], 86)
        self.assertEqual(
            ks["total_verified_active_entries"],
            ks["verified_static_count"] + ks["verified_m4_expansion_count"] + ks["verified_reflexion_overlay_count"],
        )
        self.assertEqual(ks["remaining_gap_to_m4_target"], max(0, 120 - ks["total_verified_active_entries"]))
        self.assertEqual(ks["duplicate_entry_ids"], 0)
        self.assertEqual(ks["holdout_leak_count"], 0)
        self.assertEqual(len(self.kb_bundle["entries"]), ks["total_verified_active_entries"])
        planned_add = sum(item["planned_entries"] for item in ks["expansion_roadmap"])
        self.assertGreaterEqual(planned_add, ks["remaining_gap_to_m4_target"])

    def test_m4_expansion_86_entries_zero_regression_and_full_new_recall(self) -> None:
        rep = validate_and_evaluate_m4_expansion()
        self.assertTrue(rep["all_gates_passed"])
        self.assertEqual(rep["validation_summary"]["holdout_leak_count"], 0)
        self.assertEqual(rep["validation_summary"]["local_evidence_files_sha256_verified"], 26)
        r76 = rep["pd03_76query_regression_on_86_entries"]
        self.assertEqual(r76["recall_at_3"], 1.0)
        self.assertEqual(r76["hit_at_1"], 1.0)
        self.assertEqual(r76["no_match_accuracy"], 1.0)
        self.assertEqual(r76["version_interception_rate"], 1.0)
        r36 = rep["m4_36query_targeted_eval_on_86_entries"]
        self.assertEqual(r36["recall_at_3"], 1.0)
        self.assertEqual(r36["hit_at_1"], 1.0)

    def test_four_scene_workbench_demo_all_live_pass(self) -> None:
        self.assertTrue(self.transcript["all_scenes_passed"])
        self.assertEqual(self.transcript["scene_count"], 4)
        by_id = {s["scene_id"]: s for s in self.transcript["scenes"]}

        # Scene-01: KB-LIT-002 Top-1 + incompatible_version + no_match
        s1 = by_id["Scene-01"]["live_receipt"]
        self.assertEqual(s1["in_scope_top1"]["entry_id"], "KB-LIT-002")
        self.assertEqual(s1["in_scope_top1"]["authority"], "reference_data_only")
        self.assertEqual(s1["version_mismatch"]["status"], "incompatible_version")
        self.assertEqual(s1["out_of_scope"]["status"], "no_match")

        # Scene-02: swerv failure postmortem + ABORT_SPEC_CONFLICT + 1.25x PASS + ES-01
        s2 = by_id["Scene-02"]["live_receipt"]
        self.assertIn("KB-FAIL-002", s2["retrieved_failure_ids"])
        self.assertEqual(s2["swerv_orig_modelspec"]["status"], "ABORT_SPEC_CONFLICT")
        self.assertTrue(s2["swerv_orig_modelspec"]["conflict_policy_enforced"])
        self.assertEqual(s2["swerv_expanded_1p25x_modelspec"]["status"], "PASS")
        self.assertEqual(s2["early_stop_decision"]["triggered_rule"], "ES-01")
        self.assertGreater(s2["early_stop_decision"]["saved_seconds"], 11000.0)

        # Scene-03: short-term isolation + adversarial & holdout blocks + cross-task Top-1
        s3 = by_id["Scene-03"]["live_receipt"]
        self.assertEqual(s3["short_term_cross_task_visible"], 0)
        self.assertEqual(s3["unverified_attack_decision"]["outcome"], "REJECTED")
        self.assertEqual(s3["holdout_leak_attack_decision"]["outcome"], "REJECTED")
        self.assertEqual(s3["holdout_leak_attack_decision"]["rejection_codes"], ["holdout_case_promotion_blocked"])
        self.assertEqual(s3["verified_promotion_decision"]["outcome"], "ADMITTED")
        self.assertEqual(s3["task_c_cross_task_retrieval_top1"]["entry_id"], "KB-RFL-002")

        # Scene-04: PD-07 freeze bundle verified + honest smoke flag
        s4 = by_id["Scene-04"]["live_receipt"]
        self.assertEqual(s4["frozen_artifacts_verified"], 9)
        self.assertFalse(s4["is_live_server_result"])

    def test_offline_html_showcase_is_self_contained_and_truthful(self) -> None:
        html_str = render_showcase_html(self.manifest, self.transcript)
        self.assertIn("<!DOCTYPE html>", html_str)
        # Zero external http/https stylesheet/script dependencies (offline safe)
        self.assertIsNone(re.search(r'(?:src|href)=["\']https?://', html_str, flags=re.IGNORECASE))
        freeze_short = self.manifest["key_verified_metrics"]["pd07_holdout_isolation"]["freeze_bundle_sha256"][:12]
        self.assertIn(freeze_short, html_str)
        ks = self.manifest["kb_asset_summary"]
        self.assertIn(f"{ks['total_verified_active_entries']} / {ks['m4_target_entries']}", html_str)
        self.assertIn("KB-LIT-002", html_str)
        self.assertIn("KB-RFL-002", html_str)

    def test_office_pptx_valid_and_patent_excluded_from_public_repo(self) -> None:
        # Public repository guard: pre-filing patent disclosure drafts must NOT be published
        self.assertFalse((ROOT / "docs/EDA-PD-08_专利交底书初稿_证据门控双层Reflexion版图规划系统.docx").exists())
        self.assertFalse((ROOT / "docs/EDA-PD-08_专利交底书初稿_证据门控双层Reflexion版图规划系统.md").exists())

        pptx_path = ROOT / "docs/EDA-PD-08_中期答辩演示文稿_物理设计与知识库.pptx"
        self.assertTrue(pptx_path.is_file())
        with zipfile.ZipFile(pptx_path) as zf:
            names = zf.namelist()
            slide_files = [n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml")]
            notes_files = [n for n in names if n.startswith("ppt/notesSlides/notesSlide") and n.endswith(".xml")]
            media_files = [n for n in names if n.startswith("ppt/media/") and n.endswith(".png")]
            self.assertEqual(len(slide_files), 12)
            self.assertEqual(len(notes_files), 12)
            self.assertGreaterEqual(len(media_files), 6)
            for nm in names:
                if nm.endswith((".xml", ".rels")):
                    ET.fromstring(zf.read(nm))

    def test_midterm_docs_complete(self) -> None:
        deck = (ROOT / "docs/EDA-PD-08_中期答辩PPT大纲与演示台词.md").read_text(encoding="utf-8")
        self.assertIn("P12", deck)
        self.assertIn("Q8", deck)

        report = (ROOT / "reports/EDA-PD-08_中期实验总报告_物理设计与知识库.md").read_text(encoding="utf-8")
        self.assertIn("95.61%", report)
        self.assertIn("11,401.61 s", report)
        self.assertIn("is_live_server_result = false", report)


if __name__ == "__main__":
    unittest.main()
