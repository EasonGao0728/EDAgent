"""Incremental long-term Reflexion knowledge store layered over read-only PD-03 baseline KB."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PD03_ROOT = ROOT.parent / "EDA-PD-03"
if str(PD03_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PD03_ROOT / "src"))

from pd03_retriever import PD03Retriever, load_lexicon  # noqa: E402
from promotion_gate import HostPromotionGate, canonical_entry_fingerprint  # noqa: E402


class LongTermReflexionStore:
    """Manages immutable PD-03 baseline + gated overlay KB + audit log + live PD-03 retriever."""

    def __init__(
        self,
        overlay_path: Path,
        audit_log_path: Path,
        *,
        baseline_kb_path: Path | None = None,
        holdout_case_ids: set[str] | None = None,
        verify_local_evidence_files: bool = True,
    ) -> None:
        self.baseline_kb_path = baseline_kb_path or (PD03_ROOT / "data/knowledge_base_v1.json")
        self.overlay_path = Path(overlay_path)
        self.audit_log_path = Path(audit_log_path)
        self.gate = HostPromotionGate(
            holdout_case_ids=holdout_case_ids,
            verify_local_evidence_files=verify_local_evidence_files,
        )

    def load_baseline_entries(self) -> list[dict[str, Any]]:
        raw = json.loads(self.baseline_kb_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else raw.get("entries", raw.get("items", []))

    def load_overlay_entries(self) -> list[dict[str, Any]]:
        if not self.overlay_path.is_file():
            return []
        raw = json.loads(self.overlay_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else raw.get("entries", [])

    def all_entries(self) -> list[dict[str, Any]]:
        return self.load_baseline_entries() + self.load_overlay_entries()

    def _existing_fingerprints(self) -> set[str]:
        return {canonical_entry_fingerprint(e) for e in self.all_entries()}

    def _append_audit(self, decision: dict[str, Any]) -> None:
        self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(decision, ensure_ascii=False) + "\n")

    def attempt_promotion(
        self,
        candidate_entry: dict[str, Any],
        *,
        short_term_reflection: dict[str, Any] | None = None,
        rework_record: dict[str, Any] | None = None,
        independent_spec: dict[str, Any] | None = None,
        independent_layout: dict[str, Any] | None = None,
        host_verified_metrics: dict[str, Any] | None = None,
        source_case_id: str | None = None,
    ) -> dict[str, Any]:
        """Attempt admission through the 8-gate host check; writes overlay ONLY on ADMITTED."""
        decision = self.gate.evaluate(
            candidate_entry,
            short_term_reflection=short_term_reflection,
            rework_record=rework_record,
            independent_spec=independent_spec,
            independent_layout=independent_layout,
            host_verified_metrics=host_verified_metrics,
            existing_fingerprints=self._existing_fingerprints(),
            source_case_id=source_case_id,
        )
        self._append_audit(decision)
        if decision["outcome"] == "ADMITTED":
            overlay = self.load_overlay_entries()
            overlay.append(candidate_entry)
            self.overlay_path.parent.mkdir(parents=True, exist_ok=True)
            self.overlay_path.write_text(
                json.dumps(
                    {
                        "schema_version": "pd06-long-term-overlay-v1",
                        "baseline_kb": str(self.baseline_kb_path),
                        "entry_count": len(overlay),
                        "entries": overlay,
                    },
                    ensure_ascii=False,
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
        return decision

    def build_retriever(self) -> PD03Retriever:
        """Instantiate live PD-03 retriever over baseline (48) + admitted overlay entries."""
        lexicon = load_lexicon(PD03_ROOT / "data/bilingual_aliases.json")
        return PD03Retriever(self.all_entries(), lexicon=lexicon)
