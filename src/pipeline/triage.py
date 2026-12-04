"""Pipeline de triage.

1. Reglas de emergencia sobre el texto crudo (sin LLM).
2. Guardrails de entrada: longitud, inyección (neutraliza etiquetas) y PII.
3. LLM con salida estructurada.
4. Guardrails de salida: esquema cerrado y sin lenguaje clínico. Si falla, un
   reintento correctivo; si vuelve a fallar, revisión manual sin sugerencia.
5. Propuesta pendiente (cola de aprobación o de revisión manual según flags).

Nada se agenda acá. Solo se guarda texto enmascarado.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from src.guardrails.injection import check_injection
from src.guardrails.output import ReviewFlag, check_output, review_flags
from src.guardrails.pii import mask_pii
from src.llm.client import LLMError, LLMResult, TriageLLM
from src.llm.schemas import TriageSuggestion
from src.models import AppointmentRequest
from src.pipeline.routing import EmergencyReferral, route

MAX_TEXT_CHARS = 1500


class ProposalStatus(StrEnum):
    PENDIENTE = "pendiente"
    APROBADA = "aprobada"
    EDITADA = "editada"
    RECHAZADA = "rechazada"


class ReviewQueue(StrEnum):
    APROBACION = "aprobacion"
    REVISION_MANUAL = "revision_manual"


class ManualReason(StrEnum):
    TEXTO_DEMASIADO_LARGO = "texto_demasiado_largo"
    ERROR_LLM = "error_llm"
    CONTENIDO_CLINICO = "contenido_clinico_bloqueado"


class Proposal(BaseModel):
    model_config = ConfigDict(frozen=True)

    request_id: str
    suggestion: TriageSuggestion
    queue: ReviewQueue
    flags: tuple[ReviewFlag, ...]
    masked_text: str
    pii_labels: tuple[str, ...]
    status: ProposalStatus = ProposalStatus.PENDIENTE
    provider: str
    model: str
    prompt_version: str
    attempts: int
    input_tokens: int
    output_tokens: int
    created_at: datetime


class ManualReview(BaseModel):
    """Sin sugerencia del modelo: una persona clasifica desde cero."""

    model_config = ConfigDict(frozen=True)

    request_id: str
    reason: ManualReason
    detail: str
    masked_text: str
    attempts: int
    created_at: datetime


TriageOutcome = EmergencyReferral | Proposal | ManualReview


@dataclass(frozen=True)
class _Prepared:
    request_id: str
    text: str
    pii_labels: tuple[str, ...]
    injection_suspected: bool


def _prepare(request: AppointmentRequest) -> _Prepared:
    injection = check_injection(request.text)
    masked = mask_pii(injection.sanitized_text)
    return _Prepared(request.id, masked.text, masked.labels, injection.suspected)


def _manual(prep: _Prepared, reason: ManualReason, detail: str, attempts: int) -> ManualReview:
    return ManualReview(
        request_id=prep.request_id, reason=reason, detail=detail,
        masked_text=prep.text, attempts=attempts, created_at=datetime.now(UTC),
    )


def _proposal(prep: _Prepared, result: LLMResult, suggestion: TriageSuggestion,
              attempts: int, tokens: tuple[int, int]) -> Proposal:
    flags = review_flags(suggestion, prep.injection_suspected)
    return Proposal(
        request_id=prep.request_id, suggestion=suggestion,
        queue=ReviewQueue.REVISION_MANUAL if flags else ReviewQueue.APROBACION,
        flags=flags, masked_text=prep.text, pii_labels=prep.pii_labels,
        provider=result.provider, model=result.model, prompt_version=result.prompt_version,
        attempts=attempts, input_tokens=tokens[0], output_tokens=tokens[1],
        created_at=datetime.now(UTC),
    )


def _llm_flow(llm: TriageLLM, request: AppointmentRequest) -> Proposal | ManualReview:
    prep = _prepare(request)
    if len(prep.text) > MAX_TEXT_CHARS:
        return _manual(prep, ManualReason.TEXTO_DEMASIADO_LARGO, f"{len(prep.text)} caracteres", 0)
    retry_terms: tuple[str, ...] = ()
    tokens_in = tokens_out = 0
    for attempt in (1, 2):
        try:
            result = llm.suggest(prep.text, retry_terms)
        except LLMError as exc:
            if attempt == 2:
                return _manual(prep, ManualReason.ERROR_LLM, str(exc), attempt)
            continue
        tokens_in, tokens_out = tokens_in + result.input_tokens, tokens_out + result.output_tokens
        check = check_output(result.suggestion)
        if check.passed and check.suggestion is not None:
            return _proposal(prep, result, check.suggestion, attempt, (tokens_in, tokens_out))
        retry_terms = tuple(dict.fromkeys(f.term for f in check.clinical)) or ("esquema",)
    detail = f"términos bloqueados: {', '.join(retry_terms)}"
    return _manual(prep, ManualReason.CONTENIDO_CLINICO, detail, 2)


def triage_request(request: AppointmentRequest, llm: TriageLLM) -> TriageOutcome:
    return route(request, lambda r: _llm_flow(llm, r))
