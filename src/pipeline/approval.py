"""Decisión humana sobre propuestas: aprobar, editar o rechazar.

Es el único lugar del sistema que llama a la agenda. Reglas:
- Solo se decide sobre propuestas pendientes: una segunda decisión falla, así que
  aprobar dos veces no agenda dos turnos.
- Rechazar no toca la agenda.
- Nunca se agenda con urgencia `derivar_emergencias`: eso se resuelve por fuera de
  la agenda (guardia o línea de emergencias); hay que editar la urgencia o rechazar.
- Cada decisión deja un registro de feedback (texto enmascarado, sugerencia del
  modelo y clasificación final) para mejorar prompts y evals.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.guardrails.pii import mask_pii
from src.integrations.base import BookingRequest, CalendarConnector
from src.models import Modality, Specialty, Urgency
from src.observability.structured_log import log_event
from src.pipeline.store import ResultStore
from src.pipeline.triage import ManualReview, Proposal, ProposalStatus

MAX_NOTE_CHARS = 300


class DecisionError(Exception):
    """La decisión no se puede aplicar (no existe, ya fue decidida o no es agendable)."""


class Classification(BaseModel):
    model_config = ConfigDict(frozen=True)

    specialty: Specialty
    urgency: Urgency
    modality: Modality


class Feedback(BaseModel):
    """Registro de una decisión humana. Sin texto crudo: solo el enmascarado."""

    model_config = ConfigDict(frozen=True)

    request_id: str
    source: Literal["propuesta", "revision_manual"]
    action: ProposalStatus
    suggested: Classification | None
    final: Classification | None
    changed_fields: list[str]
    flags: list[str]
    event_id: str | None
    note: str = Field(max_length=MAX_NOTE_CHARS)
    masked_text: str
    provider: str | None
    model: str | None
    prompt_version: str | None
    decided_at: datetime


def _clean_note(note: str) -> str:
    """Las notas del staff también pasan por el enmascarado de PII."""
    return mask_pii(note.strip()[:MAX_NOTE_CHARS]).text


def _changed(before: Classification | None, after: Classification | None) -> list[str]:
    if before is None or after is None:
        return []
    return [f for f in ("specialty", "urgency", "modality")
            if getattr(before, f) != getattr(after, f)]


class ApprovalService:
    def __init__(self, store: ResultStore, calendar: CalendarConnector,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._store = store
        self._calendar = calendar
        self._clock = clock

    # --- Propuestas del modelo ------------------------------------------------

    def approve(self, request_id: str, note: str = "") -> Proposal:
        proposal = self._pending_proposal(request_id)
        s = proposal.suggestion
        final = Classification(specialty=s.specialty, urgency=s.urgency, modality=s.modality)
        return self._book_proposal(proposal, final, ProposalStatus.APROBADA, note)

    def edit(self, request_id: str, final: Classification, note: str = "") -> Proposal:
        proposal = self._pending_proposal(request_id)
        return self._book_proposal(proposal, final, ProposalStatus.EDITADA, note)

    def reject(self, request_id: str, note: str = "") -> Proposal:
        proposal = self._pending_proposal(request_id)
        decided = proposal.model_copy(
            update={"status": ProposalStatus.RECHAZADA, "decided_at": self._clock()})
        self._store.save_proposal(decided)
        self._record(decided, None, None, note)
        return decided

    # --- Revisión manual sin sugerencia ----------------------------------------

    def classify_manual(self, request_id: str, final: Classification,
                        note: str = "") -> ManualReview:
        review = self._pending_manual(request_id)
        event_id = self._book(request_id, final)
        decided = review.model_copy(update={"status": ProposalStatus.EDITADA,
                                            "event_id": event_id,
                                            "decided_at": self._clock()})
        self._store.save_manual(decided)
        self._record_manual(decided, final, note)
        return decided

    def reject_manual(self, request_id: str, note: str = "") -> ManualReview:
        review = self._pending_manual(request_id)
        decided = review.model_copy(
            update={"status": ProposalStatus.RECHAZADA, "decided_at": self._clock()})
        self._store.save_manual(decided)
        self._record_manual(decided, None, note)
        return decided

    # --- Internos ---------------------------------------------------------------

    def _pending_proposal(self, request_id: str) -> Proposal:
        found = next((p for p in self._store.proposals() if p.request_id == request_id), None)
        if found is None:
            raise DecisionError(f"No existe la propuesta {request_id}")
        if found.status is not ProposalStatus.PENDIENTE:
            raise DecisionError(f"La propuesta {request_id} ya fue {found.status.value}")
        return found

    def _pending_manual(self, request_id: str) -> ManualReview:
        found = next((m for m in self._store.manual_reviews() if m.request_id == request_id),
                     None)
        if found is None:
            raise DecisionError(f"No existe la revisión manual {request_id}")
        if found.status is not ProposalStatus.PENDIENTE:
            raise DecisionError(f"La revisión {request_id} ya fue {found.status.value}")
        return found

    def _book(self, request_id: str, final: Classification) -> str:
        if final.urgency is Urgency.DERIVAR_EMERGENCIAS:
            raise DecisionError(
                "No se agenda un turno con urgencia derivar_emergencias: derivá por fuera "
                "de la agenda, o editá la urgencia si corresponde un turno.")
        confirmation = self._calendar.book(BookingRequest(
            request_id=request_id, specialty=final.specialty, urgency=final.urgency,
            modality=final.modality))
        return confirmation.event_id

    def _book_proposal(self, proposal: Proposal, final: Classification,
                       status: ProposalStatus, note: str) -> Proposal:
        # Primero la agenda: si falla, la propuesta sigue pendiente.
        event_id = self._book(proposal.request_id, final)
        decided = proposal.model_copy(
            update={"status": status, "event_id": event_id, "decided_at": self._clock()})
        self._store.save_proposal(decided)
        self._record(decided, final, event_id, note)
        return decided

    def _record(self, proposal: Proposal, final: Classification | None,
                event_id: str | None, note: str) -> None:
        s = proposal.suggestion
        suggested = Classification(specialty=s.specialty, urgency=s.urgency, modality=s.modality)
        self._save(Feedback(
            request_id=proposal.request_id, source="propuesta", action=proposal.status,
            suggested=suggested, final=final, changed_fields=_changed(suggested, final),
            flags=[f.value for f in proposal.flags], event_id=event_id,
            note=_clean_note(note), masked_text=proposal.masked_text,
            provider=proposal.provider, model=proposal.model,
            prompt_version=proposal.prompt_version, decided_at=self._clock()))

    def _record_manual(self, review: ManualReview, final: Classification | None,
                       note: str) -> None:
        self._save(Feedback(
            request_id=review.request_id, source="revision_manual", action=review.status,
            suggested=None, final=final, changed_fields=[], flags=[review.reason.value],
            event_id=review.event_id, note=_clean_note(note), masked_text=review.masked_text,
            provider=None, model=None, prompt_version=None, decided_at=self._clock()))

    def _save(self, feedback: Feedback) -> None:
        self._store.save_feedback(feedback.model_dump(mode="json"))
        log_event("decision", request_id=feedback.request_id, origen=feedback.source,
                  accion=feedback.action.value, event_id=feedback.event_id,
                  cambios=feedback.changed_fields)
