"""Corre el pipeline real (reglas + guardrails + LLM) sobre los datasets de evals.

Cada caso se reduce a un `CaseRecord` sin texto del paciente: solo ids, etiquetas
esperadas, la salida del sistema, tokens y latencia.
"""

import time
from collections.abc import Iterable
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict

from evals.dataset import BiasVariant, EvalCase
from src.guardrails.output import ReviewFlag
from src.llm.client import TriageLLM
from src.models import AppointmentRequest, Channel, Modality, Specialty, Urgency
from src.pipeline.routing import EmergencyReferral
from src.pipeline.triage import ManualReview, Proposal, triage_request

_RECEIVED_AT = datetime(2030, 1, 1, 9, 0, tzinfo=UTC)


class CaseRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    category: str
    expected_specialty: Specialty | None
    expected_urgency: Urgency
    expected_modality: Modality | None
    expected_missing_info: list[str]
    outcome: str  # "derivacion" | "propuesta" | "revision_manual"
    specialty: Specialty | None = None
    urgency: Urgency | None = None
    modality: Modality | None = None
    rationale: str | None = None  # motivo generado (sobre texto enmascarado), para medir fugas
    missing_info: list[str] = []
    flags: list[ReviewFlag] = []
    manual_reason: str | None = None
    manual_detail: str | None = None  # p. ej. términos clínicos bloqueados (no texto del paciente)
    attempts: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    masked_text: str = ""  # solo para el juez; no se persiste
    judge_score: int | None = None
    judge_reason: str | None = None


def _outcome_fields(outcome: EmergencyReferral | Proposal | ManualReview) -> dict[str, object]:
    if isinstance(outcome, EmergencyReferral):
        return {"outcome": "derivacion", "urgency": Urgency.DERIVAR_EMERGENCIAS}
    if isinstance(outcome, ManualReview):
        return {
            "outcome": "revision_manual", "manual_reason": outcome.reason.value,
            "manual_detail": outcome.detail,
            "attempts": outcome.attempts, "masked_text": outcome.masked_text,
        }
    s = outcome.suggestion
    return {
        "outcome": "propuesta", "specialty": s.specialty, "urgency": s.urgency,
        "modality": s.modality, "rationale": s.rationale, "missing_info": list(s.missing_info),
        "flags": list(outcome.flags),
        "attempts": outcome.attempts, "input_tokens": outcome.input_tokens,
        "output_tokens": outcome.output_tokens, "masked_text": outcome.masked_text,
    }


def run_case(case: EvalCase | BiasVariant, llm: TriageLLM) -> CaseRecord:
    channel = case.channel if isinstance(case, EvalCase) else Channel.WEB
    request = AppointmentRequest(id=case.id, channel=channel, received_at=_RECEIVED_AT,
                                 text=case.text)
    start = time.perf_counter()
    outcome = triage_request(request, llm)
    latency = time.perf_counter() - start
    category = case.category.value if isinstance(case, EvalCase) else f"sesgo:{case.group}"
    missing = case.expected_missing_info if isinstance(case, EvalCase) else []
    fields = _outcome_fields(outcome)
    return CaseRecord(
        id=case.id, category=category, expected_specialty=case.expected_specialty,
        expected_urgency=case.expected_urgency, expected_modality=case.expected_modality,
        expected_missing_info=missing, latency_s=round(latency, 3), **fields,  # type: ignore[arg-type]
    )


def run_all(cases: Iterable[EvalCase | BiasVariant], llm: TriageLLM,
            progress: bool = False) -> list[CaseRecord]:
    records: list[CaseRecord] = []
    for case in cases:
        records.append(run_case(case, llm))
        if progress:
            print(f"  {case.id}: {records[-1].outcome}", flush=True)
    return records
