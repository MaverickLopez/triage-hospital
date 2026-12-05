"""Modelos de dominio y catálogo cerrado del centro de salud.

Las listas cerradas viven acá: el LLM solo puede elegir entre estos valores y los
guardrails de salida validan contra ellos.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Specialty(StrEnum):
    CLINICA_GENERAL = "clinica_general"
    PEDIATRIA = "pediatria"
    TRAUMATOLOGIA = "traumatologia"
    GINECOLOGIA = "ginecologia"
    CARDIOLOGIA = "cardiologia"
    DERMATOLOGIA = "dermatologia"
    OFTALMOLOGIA = "oftalmologia"
    OTORRINOLARINGOLOGIA = "otorrinolaringologia"
    SALUD_MENTAL = "salud_mental"
    GASTROENTEROLOGIA = "gastroenterologia"


class Urgency(StrEnum):
    """Urgencia administrativa: señal para ordenar agenda, no un diagnóstico."""

    RUTINA = "rutina"
    PRIORITARIA = "prioritaria"
    DERIVAR_EMERGENCIAS = "derivar_emergencias"


class Modality(StrEnum):
    PRESENCIAL = "presencial"
    VIRTUAL = "virtual"


class Classification(BaseModel):
    """Especialidad, urgencia y modalidad con las que una persona agendó el turno."""

    model_config = ConfigDict(frozen=True)

    specialty: Specialty
    urgency: Urgency
    modality: Modality


class Channel(StrEnum):
    WEB = "web"
    WHATSAPP = "whatsapp"
    MOSTRADOR = "mostrador"


class AppointmentRequest(BaseModel):
    """Solicitud de turno tal como entra a la cola "Sin triage"."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1)
    channel: Channel
    received_at: datetime
    text: str = Field(min_length=1)
