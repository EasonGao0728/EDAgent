"""Task-scoped short-term Reflexion memory (1:1 aligned with EDAgent/dsh/decision-context.mjs)."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PD04_SRC = ROOT.parent / "EDA-PD-04/src"
if str(PD04_SRC) not in sys.path:
    sys.path.insert(0, str(PD04_SRC))

from schema_validator import assert_valid_schema, load_schema  # noqa: E402

SHORT_TERM_AUTHORITY = "model_hypothesis_not_instruction"
SHORT_TERM_VALIDATION = "unverified"
SHORT_TERM_PROMOTION = "none; no cross-task generalization or tool generation"


class ShortTermMemoryError(ValueError):
    """Fail-closed error matching decision-context.mjs error codes."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _stable_hash(obj: Any) -> str:
    payload = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def compute_task_scope(task: dict[str, Any] | None) -> str:
    """Compute task scope hash identically in semantics to dsh/decision-context.mjs scope(t)."""
    if not isinstance(task, dict):
        return "unbound"
    contract = task.get("contract") or {}
    return _stable_hash({
        "run": task.get("run"),
        "case": contract.get("case_id"),
        "backend": contract.get("backend_version"),
        "goal": contract.get("goal"),
    })


class ShortTermMemory:
    """Task-scoped short-term receipts and unverified reflections with atomic persistence."""

    def __init__(self, memory_dir: Path) -> None:
        self.memory_dir = Path(memory_dir)
        self.memory_file = self.memory_dir / "memory.json"
        self.evidence_dir = self.memory_dir / "evidence"
        self._schema = load_schema(ROOT / "schemas/short_term_reflection.schema.json")

    def read(self) -> dict[str, Any]:
        if not self.memory_file.is_file():
            return {"version": 1, "revision": 0, "goals": [], "reflections": [], "receipts": [], "snapshot": None}
        return json.loads(self.memory_file.read_text(encoding="utf-8"))

    def _save(self, mem: dict[str, Any]) -> None:
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        mem["revision"] = int(mem.get("revision", 0)) + 1
        tmp = self.memory_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(mem, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.memory_file)

    def record_receipt(
        self,
        task: dict[str, Any],
        tool_name: str,
        args: dict[str, Any],
        value: dict[str, Any] | None,
        error: str | None = None,
    ) -> dict[str, Any]:
        mem = self.read()
        mem["snapshot"] = task
        task_scope = compute_task_scope(task)
        at = _utc_now()
        record = {
            "tool": tool_name,
            "args": args,
            "value": value,
            "error": error,
            "state_id": task.get("state_id"),
            "scope": task_scope,
            "at": at,
        }
        rec_id = _stable_hash(record)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        archive_path = self.evidence_dir / f"{rec_id}.json"
        archive_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        v = (value or {}).get("task") if isinstance(value, dict) and isinstance(value.get("task"), dict) else (value or {})
        val_err = value.get("error") if isinstance(value, dict) else None
        receipt = {
            "id": rec_id,
            "tool": tool_name,
            "state_id": record["state_id"],
            "scope": task_scope,
            "at": at,
            "ok": (error is None) and (not val_err),
            "status": (v.get("status") if isinstance(v, dict) else None) or (value.get("status") if isinstance(value, dict) else None),
            "error": error or val_err,
            "archive": str(archive_path),
            "archive_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
        }
        mem["receipts"].append(receipt)
        self._save(mem)
        return receipt

    def reflect(
        self,
        task: dict[str, Any],
        *,
        state_id: str,
        evidence_ids: list[str],
        lesson: str,
        next_action: str,
        rework_record_id: str | None = None,
    ) -> dict[str, Any]:
        """Record an unverified, task-scoped short-term reflection matching decision-context.mjs."""
        if not isinstance(task, dict) or task.get("state_id") != state_id:
            raise ShortTermMemoryError("STALE_REFLECTION_STATE", "reflection state_id does not match current task state_id")
        if (
            not isinstance(evidence_ids, list)
            or not (1 <= len(evidence_ids) <= 5)
            or not isinstance(lesson, str)
            or not lesson.strip()
            or len(lesson) > 2000
            or not isinstance(next_action, str)
            or not next_action.strip()
            or len(next_action) > 1200
        ):
            raise ShortTermMemoryError("REFLECTION_EVIDENCE_AND_TEXT_REQUIRED", "1..5 evidence_ids, lesson, and next_action required")

        mem = self.read()
        task_scope = compute_task_scope(task)
        facts = []
        for eid in evidence_ids:
            found = next((r for r in mem["receipts"] if r["id"] == eid and r["scope"] == task_scope), None)
            if found is None:
                raise ShortTermMemoryError("UNKNOWN_OR_CROSS_TASK_EVIDENCE", f"receipt '{eid}' missing or belongs to another task scope")
            facts.append({
                "id": found["id"],
                "tool": found["tool"],
                "state_id": found["state_id"],
                "status": found["status"],
                "error": found["error"],
                "ok": found["ok"],
                "archive": found["archive"],
            })

        contract = task.get("contract") or {}
        refl: dict[str, Any] = {
            "id": _stable_hash({"evidence_ids": evidence_ids, "lesson": lesson, "next_action": next_action, "scope": task_scope}),
            "scope": task_scope,
            "at": _utc_now(),
            "state_id": state_id,
            "evidence": facts,
            "interpretation": lesson.strip(),
            "next_action": next_action.strip(),
            "authority": SHORT_TERM_AUTHORITY,
            "validation": SHORT_TERM_VALIDATION,
            "applicability": {
                "case_id": str(contract.get("case_id", "")),
                "backend_version": str(contract.get("backend_version", "")),
                "task_run": str(task.get("run", "")),
            },
            "promotion": SHORT_TERM_PROMOTION,
            "rework_record_id": rework_record_id,
        }
        assert_valid_schema(refl, self._schema, label="short_term_reflection")
        if not any(existing["id"] == refl["id"] for existing in mem["reflections"]):
            mem["reflections"].append(refl)
            self._save(mem)
        return refl

    def get_task_reflections(self, task: dict[str, Any]) -> list[dict[str, Any]]:
        """Return ONLY reflections bound to this exact task scope (zero cross-task leakage)."""
        task_scope = compute_task_scope(task)
        return [r for r in self.read()["reflections"] if r["scope"] == task_scope]

    def to_decision_context_attempts_feedback(self, task: dict[str, Any]) -> dict[str, Any]:
        """Project task-scoped memory into dsh/decision-context.mjs attempts_feedback section."""
        mem = self.read()
        task_scope = compute_task_scope(task)
        receipts = [r for r in mem["receipts"] if r["scope"] == task_scope]
        reflections = [r for r in mem["reflections"] if r["scope"] == task_scope]
        return {
            "recent": receipts[-6:],
            "reflections": reflections[-3:],
            "archive": str(self.memory_dir),
            "scope": "same task and backend only; older states are historical",
        }
