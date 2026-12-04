"""Pipeline de triage: corte por emergencia → LLM → propuesta pendiente.

Nada se agenda acá: el resultado es siempre una propuesta para revisión humana
o una derivación inmediata.
"""

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from src.llm.client import TriageLLM
from src.llm.schemas import TriageSuggestion
from src.models import AppointmentRequest
from src.pipeline.routing import EmergencyReferral, route


class ProposalStatus(StrEnum):
    PENDIENTE = "pendiente"
    APROBADA = "aprobada"
    EDITADA = "editada"
    RECHAZADA = "rechazada"


class Proposal(BaseModel):
    model_config = ConfigDict(frozen=True)

    request_id: str
    suggestion: TriageSuggestion
    status: ProposalStatus = ProposalStatus.PENDIENTE
    provider: str
    model: str
    prompt_version: str
    input_tokens: int
    output_tokens: int
    created_at: datetime


def _llm_flow(llm: TriageLLM, request: AppointmentRequest) -> Proposal:
    result = llm.suggest(request.text)
    return Proposal(
        request_id=request.id,
        suggestion=result.suggestion,
        provider=result.provider,
        model=result.model,
        prompt_version=result.prompt_version,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        created_at=datetime.now(UTC),
    )


def triage_request(request: AppointmentRequest, llm: TriageLLM) -> EmergencyReferral | Proposal:
    return route(request, lambda r: _llm_flow(llm, r))
