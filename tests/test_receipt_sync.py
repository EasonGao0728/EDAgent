import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from macro_agent.common import digest, read_json, write_json
from macro_agent.receipt_sync import (
    import_archived_experiment,
    remote_experiment_receipts,
    sync_experiments,
)

TASK = "remote-" + "a" * 24
PLAN = "plan-" + "b" * 24
OTHER_PLAN = "plan-" + "c" * 24
ARTIFACT = b"ROUTED DEF CONTENT\n"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def make_receipt(plan_id=PLAN, status="completed", improved=False, artifact=ARTIFACT):
    receipt = {
        "schema_version": "main-experiment-v1",
        "status": status,
        "plan_id": plan_id,
        "baseline_reused": True,
        "production_modified": False,
        "parent_def_sha256": "f" * 64,
        "scope": "frozen 308-net local neighborhood",
        "factor": {"name": "top_routing_layer", "baseline": "met5", "candidate": "met3"},
        "stages": [{"stage": "route", "returncode": 0, "seconds": 120.5},
                   {"stage": "check", "returncode": 0, "seconds": 8.0}],
        "baseline": {"drc": {"total": 60, "by_type": {"Short": 60}}},
        "candidate": {"drc": {"total": 48 if improved else 60, "by_type": {"Short": 48 if improved else 60}},
                      "artifact_sha256": sha(artifact)},
        "comparison": {"comparable": True, "experimental_improvement": improved},
        "sources_unchanged": True,
    }
    if status == "failed":
        receipt["error"] = "Native route failed: 1"
        for key in ("baseline", "candidate", "comparison"):
            receipt.pop(key)
    return receipt


def make_rpc(receipts, case_id="aes_sky130_t", chunk=50, observe_error=None):
    calls = []

    def rpc(request):
        if request["operation"] == "observe":
            if observe_error:
                raise RuntimeError(observe_error)
            return {"contract": {"case_id": case_id}}
        calls.append(request)
        cursor = request.get("cursor", 0)
        items = receipts[cursor:cursor + chunk]
        next_cursor = cursor + chunk if cursor + chunk < len(receipts) else None
        return {"state_id": "state", "kind": "experiment_result",
                "facts": {"items": items, "total": len(receipts), "cursor": cursor,
                          "next_cursor": next_cursor, "truncated": next_cursor is not None}}

    return rpc, calls


def unused_fetch(task_id, plan_id):
    raise AssertionError("fetch should not be called")


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.run = self.root / "runs" / "run"
        self.run.mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_sync_publishes_verified_artifact_and_refreshes_report(self):
        receipt = make_receipt()
        rpc, calls = make_rpc([receipt])
        fetched = []
        manifest = sync_experiments(self.run, TASK, rpc_fn=rpc,
                                    fetch_fn=lambda t, p: fetched.append((t, p)) or ARTIFACT,
                                    root=self.root)
        entry = manifest["tasks"][TASK]
        self.assertEqual(entry["case_id"], "aes_sky130_t")
        self.assertEqual(entry["counts"], {"synced": 1})
        self.assertEqual(entry["items"][0]["outcome"], "synced")
        self.assertEqual(entry["items"][0]["artifact_sha256"], sha(ARTIFACT))
        self.assertEqual(manifest["evaluation"], {"report": "tool-evaluation.json",
                                                  "native_experiments": 1})
        self.assertEqual(fetched, [(TASK, PLAN)])
        destination = self.run / "decision-experiments" / PLAN
        self.assertEqual(read_json(destination / "receipt.json"), receipt)
        self.assertEqual((destination / "result" / "routed.def").read_bytes(), ARTIFACT)
        self.assertEqual(calls[0]["kind"], "experiment_result")
        self.assertEqual(calls[0]["limit"], 50)
        report = read_json(self.run / "tool-evaluation.json")
        row = report["native_experiments"][0]
        self.assertEqual(row["source"], "decision_experiment")
        self.assertEqual(row["case_id"], "aes_sky130_t")
        self.assertEqual(row["task_id"], TASK)
        self.assertEqual(row["plan_id"], PLAN)
        self.assertTrue(row["artifact_verified"])
        self.assertEqual(row["validation_level"], "native_single_stage_replay")
        markdown = (self.run / "tool-evaluation.md").read_text(encoding="utf-8")
        self.assertIn("aes_sky130_t", markdown)
        self.assertIn(PLAN, markdown)
        self.assertIn("verified", markdown)

    def test_second_sync_is_idempotent_and_does_not_fetch(self):
        receipt = make_receipt()
        rpc, _ = make_rpc([receipt])
        sync_experiments(self.run, TASK, rpc_fn=rpc, fetch_fn=lambda t, p: ARTIFACT, root=self.root)
        artifact = self.run / "decision-experiments" / PLAN / "result" / "routed.def"
        before = artifact.stat().st_mtime_ns
        manifest = sync_experiments(self.run, TASK, rpc_fn=rpc, fetch_fn=unused_fetch, root=self.root)
        self.assertEqual(manifest["tasks"][TASK]["items"][0]["outcome"], "up_to_date")
        self.assertEqual(manifest["tasks"][TASK]["counts"], {"up_to_date": 1})
        self.assertEqual(read_json(self.run / "tool-evaluation.json")["totals"]["native_experiments"], 1)
        self.assertEqual(artifact.stat().st_mtime_ns, before)

    def test_pagination_collects_all_receipts(self):
        receipts = [make_receipt("plan-" + digit * 24) for digit in ("1", "2", "3")]
        rpc, calls = make_rpc(receipts, chunk=1)
        rows = remote_experiment_receipts(TASK, rpc_fn=rpc)
        self.assertEqual([r["plan_id"] for r in rows], [r["plan_id"] for r in receipts])
        self.assertEqual([c["cursor"] for c in calls], [0, 1, 2])
        self.assertTrue(all(c["limit"] == 50 for c in calls))
        manifest = sync_experiments(self.run, TASK, rpc_fn=make_rpc(receipts, chunk=2)[0],
                                    fetch_fn=lambda t, p: ARTIFACT, root=self.root)
        self.assertEqual(manifest["tasks"][TASK]["counts"], {"synced": 3})

    def test_duplicate_plan_id_across_pages_is_rejected(self):
        receipt = make_receipt()
        rpc, _ = make_rpc([receipt, receipt], chunk=1)
        with self.assertRaisesRegex(ValueError, "duplicate experiment receipt"):
            remote_experiment_receipts(TASK, rpc_fn=rpc)

    def test_invalid_plan_id_in_remote_receipt_is_rejected(self):
        receipt = make_receipt()
        receipt["plan_id"] = "../escape"
        rpc, _ = make_rpc([receipt])
        with self.assertRaisesRegex(ValueError, "invalid plan id"):
            sync_experiments(self.run, TASK, rpc_fn=rpc, fetch_fn=unused_fetch, root=self.root)

    def test_artifact_hash_mismatch_publishes_nothing(self):
        receipt = make_receipt()
        rpc, _ = make_rpc([receipt])
        manifest = sync_experiments(self.run, TASK, rpc_fn=rpc,
                                    fetch_fn=lambda t, p: b"TAMPERED",
                                    root=self.root)
        item = manifest["tasks"][TASK]["items"][0]
        self.assertEqual(item["outcome"], "integrity_failed")
        self.assertEqual(item["actual_sha256"], sha(b"TAMPERED"))
        self.assertFalse((self.run / "decision-experiments" / PLAN).exists())
        report = read_json(self.run / "tool-evaluation.json")
        self.assertEqual(report["native_experiments"], [])

    def test_fetch_failure_is_recorded_without_publishing(self):
        receipt = make_receipt()
        rpc, _ = make_rpc([receipt])

        def broken(task_id, plan_id):
            raise RuntimeError("ARTIFACT_TRANSFER_FAILED: ssh down")

        manifest = sync_experiments(self.run, TASK, rpc_fn=rpc, fetch_fn=broken, root=self.root)
        item = manifest["tasks"][TASK]["items"][0]
        self.assertEqual(item["outcome"], "fetch_failed")
        self.assertIn("ssh down", item["error"])
        self.assertFalse((self.run / "decision-experiments" / PLAN).exists())

    def test_conflicting_local_receipt_is_never_overwritten(self):
        receipt = make_receipt()
        destination = self.run / "decision-experiments" / PLAN
        write_json(destination / "receipt.json", {**receipt, "scope": "different local scope"})
        before = digest(read_json(destination / "receipt.json"))
        rpc, _ = make_rpc([receipt])
        manifest = sync_experiments(self.run, TASK, rpc_fn=rpc, fetch_fn=unused_fetch, root=self.root)
        item = manifest["tasks"][TASK]["items"][0]
        self.assertEqual(item["outcome"], "conflict")
        self.assertEqual(item["reason"], "local_receipt_differs")
        self.assertEqual(digest(read_json(destination / "receipt.json")), before)

    def test_tampered_local_artifact_is_reported_and_kept(self):
        receipt = make_receipt()
        destination = self.run / "decision-experiments" / PLAN
        write_json(destination / "receipt.json", receipt)
        (destination / "result").mkdir(parents=True)
        (destination / "result" / "routed.def").write_bytes(b"LOCAL TAMPER")
        rpc, _ = make_rpc([receipt])
        manifest = sync_experiments(self.run, TASK, rpc_fn=rpc, fetch_fn=unused_fetch, root=self.root)
        item = manifest["tasks"][TASK]["items"][0]
        self.assertEqual(item["outcome"], "conflict")
        self.assertEqual(item["reason"], "local_artifact_hash_mismatch")
        self.assertEqual((destination / "result" / "routed.def").read_bytes(), b"LOCAL TAMPER")
        report = read_json(self.run / "tool-evaluation.json")
        self.assertFalse(report["native_experiments"][0]["artifact_verified"])
        self.assertEqual(report["native_experiments"][0]["integrity"], "artifact_hash_mismatch")

    def test_failed_receipt_syncs_receipt_only(self):
        receipt = make_receipt(status="failed")
        rpc, _ = make_rpc([receipt])
        manifest = sync_experiments(self.run, TASK, rpc_fn=rpc,
                                    fetch_fn=unused_fetch, root=self.root)
        item = manifest["tasks"][TASK]["items"][0]
        self.assertEqual(item["outcome"], "synced_receipt_only")
        destination = self.run / "decision-experiments" / PLAN
        self.assertEqual(read_json(destination / "receipt.json"), receipt)
        self.assertFalse((destination / "result" / "routed.def").exists())
        row = read_json(self.run / "tool-evaluation.json")["native_experiments"][0]
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["error"], "Native route failed: 1")
        self.assertNotIn("candidate_drc_total", row)

    def test_non_terminal_receipt_is_skipped(self):
        receipt = make_receipt(status="running")
        receipt.pop("comparison", None)
        rpc, _ = make_rpc([receipt])
        manifest = sync_experiments(self.run, TASK, rpc_fn=rpc,
                                    fetch_fn=unused_fetch, root=self.root)
        item = manifest["tasks"][TASK]["items"][0]
        self.assertEqual(item["outcome"], "skipped")
        self.assertEqual(item["reason"], "receipt_not_terminal")
        self.assertFalse((self.run / "decision-experiments" / PLAN).exists())

    def test_observe_failure_still_syncs_without_case_metadata(self):
        receipt = make_receipt()
        rpc, _ = make_rpc([receipt], observe_error="temporary observe failure")
        manifest = sync_experiments(self.run, TASK, rpc_fn=rpc,
                                    fetch_fn=lambda t, p: ARTIFACT, root=self.root)
        self.assertIsNone(manifest["tasks"][TASK]["case_id"])
        self.assertEqual(manifest["tasks"][TASK]["items"][0]["outcome"], "synced")
        row = read_json(self.run / "tool-evaluation.json")["native_experiments"][0]
        self.assertNotIn("case_id", row)
        self.assertEqual(row["task_id"], TASK)

    def test_capability_gap_is_reported_clearly(self):
        def rpc(request):
            if request["operation"] == "observe":
                return {"contract": {"case_id": "aes_sky130_t"}}
            raise RuntimeError("EXPERIMENT_CAPABILITY_GAP")

        with self.assertRaisesRegex(ValueError, "no reviewed native experiment evidence"):
            sync_experiments(self.run, TASK, rpc_fn=rpc, fetch_fn=unused_fetch, root=self.root)

    def test_input_guards_reject_bad_task_and_run_paths(self):
        receipt = make_receipt()
        rpc, _ = make_rpc([receipt])
        with self.assertRaisesRegex(ValueError, "invalid task id"):
            sync_experiments(self.run, "remote-XYZ", rpc_fn=rpc, fetch_fn=unused_fetch, root=self.root)
        outside = self.root / "elsewhere"
        outside.mkdir()
        with self.assertRaisesRegex(ValueError, "under project runs"):
            sync_experiments(outside, TASK, rpc_fn=rpc, fetch_fn=unused_fetch, root=self.root)
        with self.assertRaisesRegex(ValueError, "does not exist"):
            sync_experiments(self.root / "runs" / "absent", TASK, rpc_fn=rpc,
                             fetch_fn=unused_fetch, root=self.root)

    def test_multiple_tasks_and_cases_merge_in_one_run(self):
        first = make_receipt()
        rpc_one, _ = make_rpc([first], case_id="aes_sky130_t")
        sync_experiments(self.run, TASK, rpc_fn=rpc_one,
                         fetch_fn=lambda t, p: ARTIFACT, root=self.root)
        second_task = "remote-" + "d" * 24
        second = make_receipt(OTHER_PLAN)
        rpc_two, _ = make_rpc([second], case_id="sky130_gcd")
        manifest = sync_experiments(self.run, second_task, rpc_fn=rpc_two,
                                    fetch_fn=lambda t, p: ARTIFACT, root=self.root)
        self.assertEqual(set(manifest["tasks"]), {TASK, second_task})
        report = read_json(self.run / "tool-evaluation.json")
        self.assertEqual(report["totals"]["native_experiments"], 2)
        cases = {row["case_id"] for row in report["native_experiments"]}
        self.assertEqual(cases, {"aes_sky130_t", "sky130_gcd"})
        tasks = {row["task_id"] for row in report["native_experiments"]}
        self.assertEqual(tasks, {TASK, second_task})


ARCHIVED_DEF = b"ARCHIVED ROUTED DEF\n"


def archived_receipt(artifact=ARCHIVED_DEF):
    return {
        "status": "completed",
        "started": 1.0,
        "stages": [{"stage": "route", "returncode": 0, "seconds": 252.4},
                   {"stage": "check", "returncode": 0, "seconds": 4.0}],
        "production_modified": False,
        "input_sha256": "1" * 64,
        "router_sha256": "2" * 64,
        "checker_environment_sha256": "3" * 64,
        "changed_factor": {"name": "top_routing_layer", "baseline": "met5", "candidate": "met4"},
        "baseline_reused": True,
        "baseline": {"drc": {"total": 3876, "by_type": {"Short": 3876}},
                     "artifact_sha256": "4" * 64, "seconds": 164.7},
        "candidate": {"drc": {"total": 4106, "by_type": {"Short": 4106}},
                      "artifact_sha256": sha(artifact), "seconds": 252.4},
        "comparison": {"comparable": True, "experimental_improvement": False},
        "source_and_checker_unchanged": True,
    }


class ArchivedStudyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.run = self.root / "runs" / "run"
        self.run.mkdir(parents=True)
        self.receipt_path = self.root / "layer-receipt.json"
        self.def_path = self.root / "routed.def"
        self.write_archived()

    def tearDown(self):
        self.temp.cleanup()

    def write_archived(self, raw=None, artifact=ARCHIVED_DEF):
        self.receipt_path.write_text(json.dumps(raw or archived_receipt(artifact)), encoding="utf-8")
        self.def_path.write_bytes(artifact)

    def import_met4(self, **overrides):
        params = {"scope": "frozen 308-net neighborhood archived reviewed study"}
        params.update(overrides)
        return import_archived_experiment(
            self.run, params.get("case_id", "aes_sky130_t"), params.get("experiment_id", "layer-met4-20261112"),
            self.receipt_path, self.def_path, scope=params["scope"], root=self.root)

    def test_import_preserves_raw_receipt_and_verifies_candidate(self):
        result = self.import_met4()
        self.assertEqual(result["outcome"], "imported")
        self.assertEqual(result["evaluation"]["native_experiments"], 1)
        destination = self.run / "native-experiments" / "aes_sky130_t" / "layer-met4-20261112"
        self.assertEqual((destination / "source-receipt.json").read_bytes(), self.receipt_path.read_bytes())
        self.assertEqual((destination / "result" / "routed.def").read_bytes(), ARCHIVED_DEF)
        normalized = read_json(destination / "receipt.json")
        self.assertEqual(normalized["schema_version"], "native-experiment-v1")
        self.assertEqual(normalized["case_id"], "aes_sky130_t")
        self.assertEqual(normalized["experiment_id"], "layer-met4-20261112")
        self.assertEqual(normalized["factor"]["candidate"], "met4")
        self.assertEqual(normalized["provenance"]["source_receipt_sha256"], sha(self.receipt_path.read_bytes()))
        self.assertEqual(normalized["baseline"]["drc"]["total"], 3876)
        self.assertEqual(normalized["candidate"]["drc"]["total"], 4106)
        report = read_json(self.run / "tool-evaluation.json")
        row = report["native_experiments"][0]
        self.assertEqual(row["source"], "archived_study")
        self.assertEqual(row["case_id"], "aes_sky130_t")
        self.assertEqual(row["experiment_id"], "layer-met4-20261112")
        self.assertEqual(row["baseline_drc_total"], 3876)
        self.assertEqual(row["candidate_drc_total"], 4106)
        self.assertTrue(row["artifact_verified"])
        self.assertEqual(row["validation_level"], "native_single_stage_replay")
        markdown = (self.run / "tool-evaluation.md").read_text(encoding="utf-8")
        self.assertIn("layer-met4-20261112", markdown)
        self.assertIn("aes_sky130_t", markdown)

    def test_import_is_idempotent(self):
        self.import_met4()
        second = self.import_met4()
        self.assertEqual(second["outcome"], "up_to_date")
        self.assertEqual(second["evaluation"]["native_experiments"], 1)

    def test_hash_mismatch_is_rejected_before_writing(self):
        self.def_path.write_bytes(b"WRONG DEF")
        with self.assertRaisesRegex(ValueError, "candidate artifact hash mismatch"):
            self.import_met4()
        self.assertFalse((self.run / "native-experiments").exists())

    def test_changed_scope_conflicts_with_existing_import(self):
        self.import_met4()
        with self.assertRaisesRegex(ValueError, "ARCHIVED_EXPERIMENT_CONFLICT"):
            self.import_met4(scope="a different scope description for the same experiment")

    def test_local_artifact_tamper_is_refused(self):
        self.import_met4()
        artifact = self.run / "native-experiments" / "aes_sky130_t" / "layer-met4-20261112" / "result" / "routed.def"
        artifact.write_bytes(b"LOCAL TAMPER")
        with self.assertRaisesRegex(ValueError, "LOCAL_ARTIFACT_MISMATCH"):
            self.import_met4()
        self.assertEqual(artifact.read_bytes(), b"LOCAL TAMPER")

    def test_incomplete_or_modified_receipts_are_refused(self):
        raw = archived_receipt()
        raw["status"] = "failed"
        self.write_archived(raw)
        with self.assertRaisesRegex(ValueError, "not completed"):
            self.import_met4()
        raw = archived_receipt()
        raw["production_modified"] = True
        self.write_archived(raw)
        with self.assertRaisesRegex(ValueError, "production_modified false"):
            self.import_met4()
        raw = archived_receipt()
        raw.pop("source_and_checker_unchanged")
        self.write_archived(raw)
        with self.assertRaisesRegex(ValueError, "source/checker unchanged"):
            self.import_met4()

    def test_identifier_validation(self):
        with self.assertRaisesRegex(ValueError, "invalid case id"):
            self.import_met4(case_id="Bad/Case")
        with self.assertRaisesRegex(ValueError, "invalid experiment id"):
            self.import_met4(experiment_id="../escape")
        with self.assertRaisesRegex(ValueError, "scope must be"):
            self.import_met4(scope="short")

    def test_archived_and_synced_receipts_report_together(self):
        rpc, _ = make_rpc([make_receipt()])
        sync_experiments(self.run, TASK, rpc_fn=rpc, fetch_fn=lambda t, p: ARTIFACT, root=self.root)
        self.import_met4()
        report = read_json(self.run / "tool-evaluation.json")
        self.assertEqual(report["totals"]["native_experiments"], 2)
        rows = {row["source"]: row for row in report["native_experiments"]}
        self.assertEqual(set(rows), {"decision_experiment", "archived_study"})
        self.assertEqual(rows["decision_experiment"]["plan_id"], PLAN)
        self.assertTrue(all(row["case_id"] == "aes_sky130_t" for row in rows.values()))
        self.assertTrue(all(row["artifact_verified"] for row in rows.values()))
        markdown = (self.run / "tool-evaluation.md").read_text(encoding="utf-8")
        self.assertIn(PLAN, markdown)
        self.assertIn("layer-met4-20261112", markdown)


if __name__ == "__main__":
    unittest.main()
