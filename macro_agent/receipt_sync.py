"""Sync hash-verified native experiment receipts into a local evaluation run.

Read-only towards the server: lists existing receipts through the reviewed
decision_inspect RPC, copies candidate DEF artifacts over SSH/SCP, re-hashes
them locally and publishes only verified evidence. Never launches native work,
never overwrites differing local evidence.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import tempfile
import time
from pathlib import Path

from .common import digest, read_json, write_json

ROOT = Path(__file__).resolve().parents[1]
TASK_ID = re.compile(r"remote-[a-f0-9]{24}")
PLAN_ID = re.compile(r"plan-[a-f0-9]{24}")
SHA256 = re.compile(r"[a-f0-9]{64}")
CASE_ID = re.compile(r"[a-z0-9_]{2,60}")
EXPERIMENT_ID = re.compile(r"[a-z0-9][a-z0-9-]{1,79}")
PAGE_LIMIT = 50
MAX_RECEIPTS = 200
MAX_ARTIFACT_BYTES = 512 * 1024 * 1024


def _sha256(path):
    value = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            value.update(chunk)
    return value.hexdigest()


def _run_folder(run, root):
    runs = (Path(root) / "runs").resolve()
    run = Path(run).resolve()
    if not run.is_dir():
        raise ValueError("run directory does not exist: " + str(run))
    if run == runs or not run.is_relative_to(runs):
        raise ValueError("run must be under project runs directory")
    return run


def _atomic_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".sync.tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def _default_rpc(request):
    from . import remote_client
    return remote_client.rpc(request)


def _fetch_artifact(task_id, plan_id):
    from . import remote_client
    config = remote_client.config()
    remote = (config["server_root"] + "/runs/" + task_id + "/decision-experiments/"
              + plan_id + "/result/routed.def")
    with tempfile.TemporaryDirectory(prefix="edagent-receipt-") as temp:
        local = Path(temp) / "routed.def"
        command = ["scp", "-C", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=12",
                   config["ssh_host"] + ":" + remote, str(local)]
        proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                              timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode or not local.is_file():
            raise RuntimeError("ARTIFACT_TRANSFER_FAILED: " + proc.stderr[-400:])
        if local.stat().st_size > MAX_ARTIFACT_BYTES:
            raise ValueError("artifact exceeds size limit")
        return local.read_bytes()


def remote_experiment_receipts(task_id, rpc_fn=None):
    if not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id):
        raise ValueError("invalid task id")
    call = rpc_fn or _default_rpc
    receipts, seen, cursor, pages = [], set(), 0, 0
    while True:
        try:
            reply = call({"operation": "decision_inspect", "task_id": task_id,
                          "kind": "experiment_result", "cursor": cursor, "limit": PAGE_LIMIT})
        except RuntimeError as exc:
            if "EXPERIMENT_CAPABILITY_GAP" in str(exc):
                raise ValueError("task has no reviewed native experiment evidence "
                                 "(EXPERIMENT_CAPABILITY_GAP)") from exc
            raise
        facts = reply.get("facts") if isinstance(reply, dict) else None
        if not isinstance(facts, dict) or not isinstance(facts.get("items"), list):
            raise ValueError("unexpected experiment_result reply")
        for row in facts["items"]:
            if not isinstance(row, dict):
                raise ValueError("invalid experiment receipt row")
            plan_id = row.get("plan_id")
            if not isinstance(plan_id, str) or not PLAN_ID.fullmatch(plan_id):
                raise ValueError("invalid plan id in remote receipt")
            if plan_id in seen:
                raise ValueError("duplicate experiment receipt " + plan_id)
            seen.add(plan_id)
            receipts.append(row)
            if len(receipts) > MAX_RECEIPTS:
                raise ValueError("too many experiment receipts")
        next_cursor = facts.get("next_cursor")
        if next_cursor is None:
            break
        if not isinstance(next_cursor, int) or next_cursor <= cursor:
            raise ValueError("invalid pagination cursor")
        cursor = next_cursor
        pages += 1
        if pages > MAX_RECEIPTS:
            raise ValueError("too many experiment receipt pages")
    return receipts


def _task_case_id(task_id, rpc_fn):
    try:
        state = rpc_fn({"operation": "observe", "task_id": task_id})
    except Exception:
        return None
    if not isinstance(state, dict):
        return None
    contract = state.get("contract")
    case_id = contract.get("case_id") if isinstance(contract, dict) else None
    return case_id if isinstance(case_id, str) and CASE_ID.fullmatch(case_id) else None


def sync_experiments(run, task_id, *, rpc_fn=None, fetch_fn=None, root=ROOT):
    """Copy reviewed native experiment receipts into a local run directory.

    The candidate artifact is published first and the receipt last; an
    integrity failure or any conflict leaves existing local evidence untouched.
    """
    if not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id):
        raise ValueError("invalid task id")
    run = _run_folder(run, root)
    call = rpc_fn or _default_rpc
    fetch = fetch_fn or _fetch_artifact
    receipts = remote_experiment_receipts(task_id, rpc_fn=call)
    case_id = _task_case_id(task_id, call)
    items = []
    for receipt in receipts:
        plan_id = receipt["plan_id"]
        status = receipt.get("status")
        dest = run / "decision-experiments" / plan_id
        dest_receipt = dest / "receipt.json"
        dest_artifact = dest / "result" / "routed.def"
        item = {"plan_id": plan_id, "status": status}
        if status not in ("completed", "failed"):
            item.update(outcome="skipped", reason="receipt_not_terminal")
            items.append(item)
            continue
        expected = None
        if status == "completed":
            candidate = receipt.get("candidate")
            expected = candidate.get("artifact_sha256") if isinstance(candidate, dict) else None
            if not isinstance(expected, str) or not SHA256.fullmatch(expected):
                item.update(outcome="skipped", reason="missing_candidate_artifact_hash")
                items.append(item)
                continue
            item["artifact_sha256"] = expected
        if dest_receipt.is_file():
            try:
                local = read_json(dest_receipt)
            except Exception:
                item.update(outcome="conflict", reason="local_receipt_unreadable")
                items.append(item)
                continue
            if digest(local) != digest(receipt):
                item.update(outcome="conflict", reason="local_receipt_differs")
                items.append(item)
                continue
            if status == "completed":
                if not dest_artifact.is_file():
                    item.update(outcome="conflict", reason="local_artifact_missing")
                    items.append(item)
                    continue
                actual = _sha256(dest_artifact)
                if actual != expected:
                    item.update(outcome="conflict", reason="local_artifact_hash_mismatch",
                                actual_sha256=actual)
                    items.append(item)
                    continue
            item["outcome"] = "up_to_date"
            items.append(item)
            continue
        if dest_artifact.exists():
            item.update(outcome="conflict", reason="local_artifact_without_receipt")
            items.append(item)
            continue
        if status == "failed":
            dest.mkdir(parents=True, exist_ok=True)
            write_json(dest_receipt, receipt)
            item["outcome"] = "synced_receipt_only"
            items.append(item)
            continue
        try:
            data = fetch(task_id, plan_id)
        except Exception as exc:
            item.update(outcome="fetch_failed", error=str(exc)[:400])
            items.append(item)
            continue
        if not isinstance(data, (bytes, bytearray)):
            item.update(outcome="fetch_failed", error="fetch returned non-bytes")
            items.append(item)
            continue
        if len(data) > MAX_ARTIFACT_BYTES:
            item.update(outcome="fetch_failed", error="artifact exceeds size limit")
            items.append(item)
            continue
        data = bytes(data)
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected:
            item.update(outcome="integrity_failed", actual_sha256=actual)
            items.append(item)
            continue
        _atomic_bytes(dest_artifact, data)
        write_json(dest_receipt, receipt)
        item["outcome"] = "synced"
        items.append(item)
    manifest_path = run / "receipt-sync.json"
    manifest = {"schema_version": "receipt-sync-v1", "tasks": {}}
    if manifest_path.is_file():
        try:
            stored = read_json(manifest_path)
            if isinstance(stored, dict) and isinstance(stored.get("tasks"), dict):
                manifest = stored
        except Exception:
            pass
    counts = {}
    for item in items:
        counts[item["outcome"]] = counts.get(item["outcome"], 0) + 1
    manifest.update(updated_at=time.time())
    manifest["tasks"][task_id] = {"case_id": case_id, "synced_at": time.time(),
                                  "counts": counts, "items": items}
    write_json(manifest_path, manifest)
    from .tool_evaluation import evaluate_run
    report = evaluate_run(run)
    return {**manifest, "evaluation": {"report": "tool-evaluation.json",
                                       "native_experiments": report["totals"]["native_experiments"]}}


def _validate_archived_receipt(raw):
    if not isinstance(raw, dict):
        raise ValueError("archived receipt must be a JSON object")
    if raw.get("status") != "completed":
        raise ValueError("archived receipt is not completed")
    if raw.get("production_modified") is not False:
        raise ValueError("archived receipt must prove production_modified false")
    if raw.get("source_and_checker_unchanged") is not True:
        raise ValueError("archived receipt must prove source/checker unchanged")
    for side in ("baseline", "candidate"):
        part = raw.get(side)
        if not isinstance(part, dict):
            raise ValueError("archived receipt missing " + side)
        drc = part.get("drc")
        if not isinstance(drc, dict) or not isinstance(drc.get("total"), int):
            raise ValueError("archived receipt missing " + side + " DRC total")
        artifact = part.get("artifact_sha256")
        if not isinstance(artifact, str) or not SHA256.fullmatch(artifact):
            raise ValueError("archived receipt missing " + side + " artifact hash")
    if not isinstance(raw.get("comparison"), dict):
        raise ValueError("archived receipt missing comparison")
    if not isinstance(raw.get("changed_factor") or raw.get("factor"), dict):
        raise ValueError("archived receipt missing factor")
    if not isinstance(raw.get("stages"), list):
        raise ValueError("archived receipt missing stages")


def import_archived_experiment(run, case_id, experiment_id, receipt_path, candidate_def,
                               *, scope, root=ROOT):
    """Register an archived reviewed native experiment without running iEDA.

    The original receipt bytes are preserved next to a normalized wrapper and
    the candidate DEF is accepted only when its SHA256 matches the receipt.
    """
    run = _run_folder(run, root)
    if not isinstance(case_id, str) or not CASE_ID.fullmatch(case_id):
        raise ValueError("invalid case id")
    if not isinstance(experiment_id, str) or not EXPERIMENT_ID.fullmatch(experiment_id):
        raise ValueError("invalid experiment id")
    if not isinstance(scope, str) or not 10 <= len(scope) <= 400:
        raise ValueError("scope must be 10..400 characters")
    raw_bytes = Path(receipt_path).read_bytes()
    try:
        raw = read_json(receipt_path)
    except Exception as exc:
        raise ValueError("archived receipt is not valid JSON") from exc
    _validate_archived_receipt(raw)
    artifact_bytes = Path(candidate_def).read_bytes()
    if len(artifact_bytes) > MAX_ARTIFACT_BYTES:
        raise ValueError("candidate artifact exceeds size limit")
    actual = hashlib.sha256(artifact_bytes).hexdigest()
    expected = raw["candidate"]["artifact_sha256"]
    if actual != expected:
        raise ValueError("candidate artifact hash mismatch")
    normalized = {
        "schema_version": "native-experiment-v1",
        "experiment_id": experiment_id,
        "case_id": case_id,
        "status": "completed",
        "scope": scope,
        "factor": raw.get("changed_factor") or raw.get("factor"),
        "baseline_reused": raw.get("baseline_reused"),
        "production_modified": False,
        "sources_unchanged": True,
        "stages": [{"stage": s.get("stage"), "returncode": s.get("returncode"),
                    "seconds": s.get("seconds")} for s in raw["stages"]],
        "baseline": {"drc": raw["baseline"]["drc"],
                     "artifact_sha256": raw["baseline"]["artifact_sha256"],
                     "seconds": raw["baseline"].get("seconds")},
        "candidate": {"drc": raw["candidate"]["drc"],
                      "artifact_sha256": raw["candidate"]["artifact_sha256"],
                      "seconds": raw["candidate"].get("seconds")},
        "comparison": raw["comparison"],
        "provenance": {"source_receipt": "source-receipt.json",
                       "source_receipt_sha256": hashlib.sha256(raw_bytes).hexdigest(),
                       "input_sha256": raw.get("input_sha256"),
                       "checker_environment_sha256": raw.get("checker_environment_sha256")},
    }
    dest = run / "native-experiments" / case_id / experiment_id
    dest_receipt = dest / "receipt.json"
    dest_artifact = dest / "result" / "routed.def"
    if dest.exists():
        if not dest_receipt.is_file():
            raise ValueError("ARCHIVED_EXPERIMENT_CONFLICT: destination exists without receipt")
        try:
            existing = read_json(dest_receipt)
        except Exception as exc:
            raise ValueError("ARCHIVED_EXPERIMENT_CONFLICT: local receipt unreadable") from exc
        if digest(existing) != digest(normalized):
            raise ValueError("ARCHIVED_EXPERIMENT_CONFLICT: existing local evidence differs")
        if not dest_artifact.is_file() or _sha256(dest_artifact) != actual:
            raise ValueError("LOCAL_ARTIFACT_MISMATCH: existing local artifact differs")
        from .tool_evaluation import evaluate_run
        report = evaluate_run(run)
        return {"outcome": "up_to_date", "case_id": case_id, "experiment_id": experiment_id,
                "receipt": existing,
                "evaluation": {"native_experiments": report["totals"]["native_experiments"]}}
    dest.mkdir(parents=True, exist_ok=True)
    _atomic_bytes(dest_artifact, artifact_bytes)
    _atomic_bytes(dest / "source-receipt.json", raw_bytes)
    write_json(dest_receipt, normalized)
    from .tool_evaluation import evaluate_run
    report = evaluate_run(run)
    return {"outcome": "imported", "case_id": case_id, "experiment_id": experiment_id,
            "receipt": normalized,
            "evaluation": {"native_experiments": report["totals"]["native_experiments"]}}
