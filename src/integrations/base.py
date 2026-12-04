"""Contratos abstractos de integración: cola de entrada y agenda.

El resto del sistema depende solo de estas interfaces; las implementaciones
(simulador local, Google Calendar) se eligen por configuración.
"""

from abc import ABC, abstractmethod
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from src.models import AppointmentRequest, Modality, Specialty, Urgency


class IntegrationError(Exception):
    """Error de una integración externa o de su almacenamiento."""


class BookingRequest(BaseModel):
    """Turno ya aprobado por una persona, listo para agendar."""

    model_config = ConfigDict(frozen=True)

    request_id: str
    specialty: Specialty
    urgency: Urgency
    modality: Modality


class BookingConfirmation(BaseModel):
    model_config = ConfigDict(frozen=True)

    event_id: str
    request_id: str
    start: datetime
    end: datetime


class RequestSource(ABC):
    """Cola de solicitudes "Sin triage"."""

    @abstractmethod
    def pending(self) -> list[AppointmentRequest]:
        """Solicitudes que todavía no pasaron por triage, en orden de llegada."""

    @abstractmethod
    def mark_triaged(self, request_id: str) -> None:
        """Saca una solicitud de la cola "Sin triage"."""


class CalendarConnector(ABC):
    """Agenda del centro. Solo se llama tras aprobación humana."""

    @abstractmethod
    def book(self, booking: BookingRequest) -> BookingConfirmation:
        """Agenda un turno y devuelve la confirmación."""
