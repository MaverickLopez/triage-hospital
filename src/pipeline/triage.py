"""Pipeline de triage.

1. Reglas de emergencia sobre el texto crudo (sin LLM).
2. Guardrails de entrada: longitud, inyección (neutraliza etiquetas) y PII.
3. LLM con salida estructurada.
4. Guardrails de salida: esquema cerrado y sin lenguaje clínico. Si falla, un
   reintento correctivo; si vuelve a fallar, revisión manual sin sugerencia.
5. Propuesta pendiente (cola de aprobación o de revisión manual según flags).

Cada paso es un span de MLflow (no-op si el tracing está apagado) y cada solicitud
deja una línea de log JSON sin texto del paciente.

Nada se agenda acá. Solo se guarda texto enmascarado.
"""

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from src.guardrails.injection import check_injection
from src.guardrails.output import OutputCheck, ReviewFlag, check_output, review_flags
from src.guardrails.pii import mask_pii
from src.llm.client import LLMError, LLMResult, TriageLLM
from src.llm.schemas import TriageSuggestion
from src.models import AppointmentRequest, Classification
from src.observability.structured_log import log_event
from src.observability.tracing import current_trace_id, span, tag_trace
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
    event_id: str | None = None  # turno creado tras la aprobación humana
    final: Classification | None = None  # con qué se agendó (puede diferir de la sugerencia)
    decided_at: datetime | None = None


class ManualReview(BaseModel):
    """Sin sugerencia del modelo: una persona clasifica desde cero."""

    model_config = ConfigDict(frozen=True)

    request_id: str
    reason: ManualReason
    detail: str
    masked_text: str
    attempts: int
    input_tokens: int = 0
    output_tokens: int = 0
    created_at: datetime
    status: ProposalStatus = ProposalStatus.PENDIENTE
    event_id: str | None = None
    final: Classification | None = None
    decided_at: datetime | None = None


TriageOutcome = EmergencyReferral | Proposal | ManualReview


@dataclass(frozen=True)
class _Prepared:
    request_id: str
    text: str
    pii_labels: tuple[str, ...]
    injection_suspected: bool
    injection_signals: tuple[str, ...]


def _prepare(request: AppointmentRequest) -> _Prepared:
    with span("guardrail_entrada", "GUARDRAIL") as guard:
        injection = check_injection(request.text)
        masked = mask_pii(injection.sanitized_text)
        guard.set_outputs({"inyeccion_sospechada": injection.suspected,
                           "senales": list(injection.signals), "pii": list(masked.labels),
                           "caracteres": len(masked.text)})
    return _Prepared(request.id, masked.text, masked.labels, injection.suspected,
                     injection.signals)


def _manual(prep: _Prepared, reason: ManualReason, detail: str, attempts: int,
            tokens: tuple[int, int] = (0, 0)) -> ManualReview:
    return ManualReview(
        request_id=prep.request_id, reason=reason, detail=detail, masked_text=prep.text,
        attempts=attempts, input_tokens=tokens[0], output_tokens=tokens[1],
        created_at=datetime.now(UTC),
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


def _call_llm(llm: TriageLLM, prep: _Prepared, retry_terms: tuple[str, ...],
              attempt: int) -> LLMResult | None:
    inputs = {"texto_enmascarado": prep.text, "terminos_rechazados": list(retry_terms)}
    with span(f"llm_intento_{attempt}", "LLM", inputs=inputs) as llm_span:
        try:
            result = llm.suggest(prep.text, retry_terms)
        except LLMError as exc:
            llm_span.set_status("ERROR")
            llm_span.set_outputs({"error": type(exc).__name__})
            return None
        llm_span.set_outputs(result.suggestion.model_dump(mode="json"))
        llm_span.set_attributes({
            "proveedor": result.provider, "modelo": result.model,
            "prompt_version": result.prompt_version,
            "tokens_entrada": result.input_tokens, "tokens_salida": result.output_tokens,
        })
    return result


def _check(suggestion: TriageSuggestion) -> OutputCheck:
    with span("guardrail_salida", "GUARDRAIL") as guard:
        check = check_output(suggestion)
        guard.set_outputs({"paso": check.passed, "error_esquema": check.schema_error is not None,
                           "terminos_clinicos": [f.term for f in check.clinical]})
    return check


def _llm_flow(llm: TriageLLM, request: AppointmentRequest) -> Proposal | ManualReview:
    prep = _prepare(request)
    if len(prep.text) > MAX_TEXT_CHARS:
        return _manual(prep, ManualReason.TEXTO_DEMASIADO_LARGO, f"{len(prep.text)} caracteres", 0)
    retry_terms: tuple[str, ...] = ()
    tokens = (0, 0)
    for attempt in (1, 2):
        result = _call_llm(llm, prep, retry_terms, attempt)
        if result is None:
            if attempt == 2:
                return _manual(prep, ManualReason.ERROR_LLM, "el proveedor falló", 2, tokens)
            continue
        tokens = (tokens[0] + result.input_tokens, tokens[1] + result.output_tokens)
        check = _check(result.suggestion)
        if check.passed and check.suggestion is not None:
            return _proposal(prep, result, check.suggestion, attempt, tokens)
        retry_terms = tuple(dict.fromkeys(f.term for f in check.clinical)) or ("esquema",)
    detail = f"términos bloqueados: {', '.join(retry_terms)}"
    return _manual(prep, ManualReason.CONTENIDO_CLINICO, detail, 2, tokens)


def outcome_kind(outcome: TriageOutcome) -> str:
    if isinstance(outcome, EmergencyReferral):
        return "derivacion_emergencia"
    if isinstance(outcome, ManualReview):
        return "revision_manual"
    return "propuesta"


def _summary(outcome: TriageOutcome) -> dict[str, object]:
    """Resumen sin texto del paciente, para el span raíz y el log."""
    if isinstance(outcome, EmergencyReferral):
        return {"reglas": list(outcome.rule_ids),
                "categorias": [c.value for c in outcome.categories]}
    if isinstance(outcome, ManualReview):
        return {"motivo_manual": outcome.reason.value, "intentos": outcome.attempts,
                "tokens_entrada": outcome.input_tokens, "tokens_salida": outcome.output_tokens}
    s = outcome.suggestion
    return {"especialidad": s.specialty.value, "urgencia": s.urgency.value,
            "modalidad": s.modality.value, "confianza": s.confidence,
            "cola": outcome.queue.value, "banderas": [f.value for f in outcome.flags],
            "intentos": outcome.attempts, "modelo": outcome.model,
            "tokens_entrada": outcome.input_tokens, "tokens_salida": outcome.output_tokens}


def triage_request(request: AppointmentRequest, llm: TriageLLM) -> TriageOutcome:
    start = time.perf_counter()
    inputs = {"request_id": request.id, "canal": request.channel.value,
              "caracteres": len(request.text)}
    with span("triage", "CHAIN", inputs=inputs) as root:
        outcome = route(request, lambda r: _llm_flow(llm, r))
        kind = outcome_kind(outcome)
        flow = "emergencia" if kind == "derivacion_emergencia" else "normal"
        summary = _summary(outcome)
        root.set_outputs({"resultado": kind, **summary})
        tag_trace({"flujo": flow, "resultado": kind, "request_id": request.id})
        trace_id = current_trace_id()
    log_event("triage", request_id=request.id, canal=request.channel.value, flujo=flow,
              resultado=kind, latencia_ms=round((time.perf_counter() - start) * 1000, 1),
              trace_id=trace_id, **_log_fields(summary))
    return outcome


def _log_fields(summary: dict[str, object]) -> dict[str, str | int | float | bool | list[str]]:
    fields: dict[str, str | int | float | bool | list[str]] = {}
    for key, value in summary.items():
        if isinstance(value, str | int | float | bool):
            fields[key] = value
        elif isinstance(value, list):
            fields[key] = [str(v) for v in value]
    return fields
