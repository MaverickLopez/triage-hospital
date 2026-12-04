"""Almacenamiento local de propuestas, derivaciones, revisiones y feedback (JSON)."""

import json
from dataclasses import asdict
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from src.integrations.base import IntegrationError
from src.pipeline.routing import EmergencyReferral
from src.pipeline.triage import ManualReview, Proposal, TriageOutcome

_PROPOSALS = TypeAdapter(list[Proposal])
_MANUAL = TypeAdapter(list[ManualReview])


class ResultStore:
    def __init__(self, runtime_dir: Path) -> None:
        self._proposals_path = runtime_dir / "proposals.json"
        self._referrals_path = runtime_dir / "referrals.json"
        self._manual_path = runtime_dir / "manual_reviews.json"
        self._feedback_path = runtime_dir / "feedback.jsonl"

    def save(self, outcome: TriageOutcome) -> None:
        if isinstance(outcome, EmergencyReferral):
            self.save_referral(outcome)
        elif isinstance(outcome, Proposal):
            self.save_proposal(outcome)
        else:
            self.save_manual(outcome)

    def manual_reviews(self) -> list[ManualReview]:
        if not self._manual_path.exists():
            return []
        try:
            return _MANUAL.validate_json(self._manual_path.read_bytes())
        except (OSError, ValidationError) as exc:
            raise IntegrationError(f"{self._manual_path}: {exc}") from exc

    def save_manual(self, review: ManualReview) -> None:
        kept = [m for m in self.manual_reviews() if m.request_id != review.request_id]
        self._write(self._manual_path, _MANUAL.dump_python([*kept, review], mode="json"))

    def proposals(self) -> list[Proposal]:
        if not self._proposals_path.exists():
            return []
        try:
            return _PROPOSALS.validate_json(self._proposals_path.read_bytes())
        except (OSError, ValidationError) as exc:
            raise IntegrationError(f"{self._proposals_path}: {exc}") from exc

    def save_proposal(self, proposal: Proposal) -> None:
        kept = [p for p in self.proposals() if p.request_id != proposal.request_id]
        self._write(self._proposals_path, _PROPOSALS.dump_python([*kept, proposal], mode="json"))

    def referrals(self) -> list[dict[str, object]]:
        if not self._referrals_path.exists():
            return []
        try:
            data = json.loads(self._referrals_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise IntegrationError(f"{self._referrals_path}: {exc}") from exc
        return list(data)

    def save_referral(self, referral: EmergencyReferral) -> None:
        self._write(self._referrals_path, [*self.referrals(), asdict(referral)])

    def feedback(self) -> list[dict[str, object]]:
        if not self._feedback_path.exists():
            return []
        try:
            lines = self._feedback_path.read_text(encoding="utf-8").splitlines()
            return [json.loads(line) for line in lines if line.strip()]
        except (OSError, json.JSONDecodeError) as exc:
            raise IntegrationError(f"{self._feedback_path}: {exc}") from exc

    def save_feedback(self, record: dict[str, object]) -> None:
        """Append-only: cada decisión humana es una línea."""
        try:
            self._feedback_path.parent.mkdir(parents=True, exist_ok=True)
            with self._feedback_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as exc:
            raise IntegrationError(f"No se pudo escribir {self._feedback_path}: {exc}") from exc

    @staticmethod
    def _write(path: Path, data: object) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            raise IntegrationError(f"No se pudo escribir {path}: {exc}") from exc
