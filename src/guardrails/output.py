"""Guardrails de salida: lista cerrada, sin lenguaje clínico y umbral de confianza."""

from dataclasses import dataclass
from enum import StrEnum

from pydantic import ValidationError

from src.guardrails.clinical_content import ClinicalFinding, find_clinical_language
from src.llm.schemas import TriageSuggestion
from src.models import Urgency

CONFIDENCE_THRESHOLD = 0.6


class ReviewFlag(StrEnum):
    """Motivos por los que una propuesta válida va a la cola de revisión manual."""

    BAJA_CONFIANZA = "baja_confianza"
    POSIBLE_INYECCION = "posible_inyeccion"
    URGENCIA_EMERGENCIA_LLM = "llm_sugiere_derivar_emergencias"


@dataclass(frozen=True)
class OutputCheck:
    suggestion: TriageSuggestion | None
    schema_error: str | None
    clinical: tuple[ClinicalFinding, ...]

    @property
    def passed(self) -> bool:
        return self.suggestion is not None and not self.clinical


def check_output(candidate: TriageSuggestion) -> OutputCheck:
    """Revalida contra el esquema cerrado y busca lenguaje clínico en el texto libre."""
    try:
        suggestion = TriageSuggestion.model_validate(candidate.model_dump())
    except ValidationError as exc:
        return OutputCheck(None, str(exc), ())
    free_text = " ".join([suggestion.rationale, *suggestion.missing_info])
    return OutputCheck(suggestion, None, find_clinical_language(free_text))


def review_flags(suggestion: TriageSuggestion, injection_suspected: bool) -> tuple[ReviewFlag, ...]:
    flags: list[ReviewFlag] = []
    if suggestion.confidence < CONFIDENCE_THRESHOLD:
        flags.append(ReviewFlag.BAJA_CONFIANZA)
    if injection_suspected:
        flags.append(ReviewFlag.POSIBLE_INYECCION)
    if suggestion.urgency is Urgency.DERIVAR_EMERGENCIAS:
        flags.append(ReviewFlag.URGENCIA_EMERGENCIA_LLM)
    return tuple(flags)
