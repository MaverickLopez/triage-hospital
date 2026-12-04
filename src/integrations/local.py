"""Simulador local: cola "Sin triage" en JSONL y agenda en JSON, sin credenciales."""

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from src.integrations.base import (
    BookingConfirmation,
    BookingRequest,
    CalendarConnector,
    IntegrationError,
    RequestSource,
)
from src.models import AppointmentRequest

SLOT = timedelta(minutes=30)


def _read_json(path: Path, default: object) -> object:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrationError(f"No se pudo leer {path}: {exc}") from exc


def _write_json(path: Path, data: object) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        raise IntegrationError(f"No se pudo escribir {path}: {exc}") from exc


def load_requests(path: Path) -> list[AppointmentRequest]:
    """Lee un JSONL de solicitudes; falla indicando la línea inválida."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise IntegrationError(f"No se pudo leer la cola {path}: {exc}") from exc
    requests: list[AppointmentRequest] = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            requests.append(AppointmentRequest.model_validate_json(line))
        except ValidationError as exc:
            raise IntegrationError(f"{path}:{number}: solicitud inválida: {exc}") from exc
    return requests


class LocalRequestQueue(RequestSource):
    """Lee la cola de un JSONL; los ids ya triados se guardan aparte."""

    def __init__(self, queue_path: Path, processed_path: Path) -> None:
        self._queue_path = queue_path
        self._processed_path = processed_path

    def _processed(self) -> set[str]:
        data = _read_json(self._processed_path, [])
        if not isinstance(data, list):
            raise IntegrationError(f"{self._processed_path}: se esperaba una lista de ids")
        return {str(item) for item in data}

    def pending(self) -> list[AppointmentRequest]:
        done = self._processed()
        return [r for r in load_requests(self._queue_path) if r.id not in done]

    def mark_triaged(self, request_id: str) -> None:
        done = self._processed()
        done.add(request_id)
        _write_json(self._processed_path, sorted(done))


class LocalCalendarSimulator(CalendarConnector):
    """Agenda simulada: asigna turnos consecutivos de 30 minutos en un JSON."""

    def __init__(self, path: Path, first_slot: Callable[[], datetime]) -> None:
        self._path = path
        self._first_slot = first_slot

    def bookings(self) -> list[BookingConfirmation]:
        data = _read_json(self._path, [])
        if not isinstance(data, list):
            raise IntegrationError(f"{self._path}: se esperaba una lista de turnos")
        return [BookingConfirmation.model_validate(item) for item in data]

    def book(self, booking: BookingRequest) -> BookingConfirmation:
        existing = self.bookings()
        start = existing[-1].end if existing else self._first_slot()
        confirmation = BookingConfirmation(
            event_id=f"local-{len(existing) + 1:05d}",
            request_id=booking.request_id,
            start=start,
            end=start + SLOT,
        )
        _write_json(self._path, [b.model_dump(mode="json") for b in [*existing, confirmation]])
        return confirmation
