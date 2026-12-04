"""Conector de Google Calendar (API v3, google-api-python-client 2.203.0).

- Busca el primer hueco libre de 30 minutos en días hábiles de 9 a 17 h, a partir
  de la mañana siguiente, mirando los eventos existentes del calendario.
- Idempotente por solicitud: guarda `triage_request_id` como propiedad privada del
  evento y, si ya existe un evento para esa solicitud, lo devuelve sin crear otro.
- El evento no lleva texto del paciente ni datos personales: solo especialidad,
  modalidad, urgencia administrativa y el id de la solicitud.

Autorización OAuth de app instalada, una sola vez: `python -m src.cli google-auth`.
Alcance mínimo: `calendar.events` (leer y crear eventos, sin acceso a otros datos).
"""

from collections.abc import Callable, Iterator
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from src.config import Settings
from src.integrations.base import (
    BookingConfirmation,
    BookingRequest,
    CalendarConnector,
    IntegrationError,
)

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
SLOT = timedelta(minutes=30)
WORK_START, WORK_END = time(9, 0), time(17, 0)
SEARCH_DAYS = 14
PRIVATE_KEY = "triage_request_id"

Interval = tuple[datetime, datetime]


def _candidates(start: datetime, days: int) -> Iterator[datetime]:
    """Turnos de 30 min en días hábiles dentro del horario, desde `start`."""
    tz = start.tzinfo
    for offset in range(days):
        day = start.date() + timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        slot = datetime.combine(day, WORK_START, tzinfo=tz)
        while slot + SLOT <= datetime.combine(day, WORK_END, tzinfo=tz):
            if slot >= start:
                yield slot
            slot += SLOT


def first_free_slot(busy: list[Interval], start: datetime,
                    days: int = SEARCH_DAYS) -> datetime | None:
    for slot in _candidates(start, days):
        if all(slot + SLOT <= b_start or slot >= b_end for b_start, b_end in busy):
            return slot
    return None


def _event_interval(event: dict[str, Any], tz: Any) -> Interval | None:  # noqa: ANN401
    start, end = event.get("start", {}), event.get("end", {})
    if "dateTime" in start and "dateTime" in end:
        return datetime.fromisoformat(start["dateTime"]), datetime.fromisoformat(end["dateTime"])
    if "date" in start and "date" in end:  # evento de día completo: bloquea el día
        first, last = date.fromisoformat(start["date"]), date.fromisoformat(end["date"])
        return datetime.combine(first, time(0), tzinfo=tz), datetime.combine(last, time(0),
                                                                             tzinfo=tz)
    return None


class GoogleCalendarConnector(CalendarConnector):
    def __init__(self, service: Any, calendar_id: str,  # noqa: ANN401 - recurso de la API
                 first_slot: Callable[[], datetime]) -> None:
        self._service = service
        self._calendar_id = calendar_id or "primary"
        self._first_slot = first_slot

    def book(self, booking: BookingRequest) -> BookingConfirmation:
        try:
            existing = self._existing(booking.request_id)
            if existing is not None:
                return existing
            start = self._free_slot()
            event = self._service.events().insert(
                calendarId=self._calendar_id, body=self._body(booking, start)).execute()
        except IntegrationError:
            raise
        except Exception as exc:  # HttpError, red, credenciales vencidas
            raise IntegrationError(f"Google Calendar: {type(exc).__name__}: {exc}") from exc
        return BookingConfirmation(event_id=str(event["id"]), request_id=booking.request_id,
                                   start=start, end=start + SLOT)

    def _existing(self, request_id: str) -> BookingConfirmation | None:
        found = self._service.events().list(
            calendarId=self._calendar_id, privateExtendedProperty=f"{PRIVATE_KEY}={request_id}",
            singleEvents=True, maxResults=1).execute()
        items = found.get("items", [])
        if not items:
            return None
        interval = _event_interval(items[0], None)
        if interval is None:
            raise IntegrationError(f"Evento existente sin horario para {request_id}")
        return BookingConfirmation(event_id=str(items[0]["id"]), request_id=request_id,
                                   start=interval[0], end=interval[1])

    def _busy(self, start: datetime) -> list[Interval]:
        events = self._service.events()
        request = events.list(
            calendarId=self._calendar_id, timeMin=start.isoformat(),
            timeMax=(start + timedelta(days=SEARCH_DAYS)).isoformat(),
            singleEvents=True, orderBy="startTime", maxResults=250)
        busy: list[Interval] = []
        while request is not None:
            page = request.execute()
            for event in page.get("items", []):
                if event.get("transparency") == "transparent":
                    continue  # marcado como "disponible"
                interval = _event_interval(event, start.tzinfo)
                if interval is not None:
                    busy.append(interval)
            request = events.list_next(request, page)
        return busy

    def _free_slot(self) -> datetime:
        start = self._first_slot()
        slot = first_free_slot(self._busy(start), start)
        if slot is None:
            raise IntegrationError(f"Sin turnos libres en los próximos {SEARCH_DAYS} días")
        return slot

    @staticmethod
    def _body(booking: BookingRequest, start: datetime) -> dict[str, Any]:
        return {
            "summary": f"Turno {booking.specialty.value} ({booking.modality.value})",
            "description": (
                f"Solicitud: {booking.request_id}\n"
                f"Urgencia administrativa: {booking.urgency.value}\n"
                "Agendado por triage-hospital tras aprobación humana."
            ),
            "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": (start + SLOT).isoformat()},
            "extendedProperties": {"private": {PRIVATE_KEY: booking.request_id,
                                               "triage_urgency": booking.urgency.value}},
        }


# --- Credenciales ------------------------------------------------------------

def _paths(settings: Settings) -> tuple[Path, Path]:
    missing = [name for name, value in (
        ("TRIAGE_GOOGLE_CREDENTIALS_FILE", settings.triage_google_credentials_file),
        ("TRIAGE_GOOGLE_TOKEN_FILE", settings.triage_google_token_file)) if not value]
    if missing:
        raise IntegrationError(f"Google Calendar: faltan variables {', '.join(missing)}")
    return Path(settings.triage_google_credentials_file), Path(settings.triage_google_token_file)


def authorize(settings: Settings) -> Path:
    """Flujo OAuth en el navegador; guarda el token para las próximas corridas."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    credentials_file, token_file = _paths(settings)
    if not credentials_file.exists():
        raise IntegrationError(f"No existe {credentials_file} (cliente OAuth de escritorio)")
    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_file), SCOPES)
    creds = flow.run_local_server(port=0)
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(creds.to_json(), encoding="utf-8")
    return token_file


def _load_credentials(token_file: Path) -> Any:  # noqa: ANN401 - Credentials de google-auth
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not token_file.exists():
        raise IntegrationError("Google Calendar sin autorizar: corré python -m src.cli google-auth")
    creds = Credentials.from_authorized_user_file(  # type: ignore[no-untyped-call]
        str(token_file), SCOPES)
    if creds.valid:
        return creds
    if not creds.refresh_token:
        raise IntegrationError("Token de Google inválido: corré python -m src.cli google-auth")
    try:
        creds.refresh(Request())
    except RefreshError as exc:
        raise IntegrationError(f"No se pudo renovar el token de Google: {exc}") from exc
    token_file.write_text(creds.to_json(), encoding="utf-8")
    return creds


def build_google_calendar(settings: Settings,
                          first_slot: Callable[[], datetime]) -> GoogleCalendarConnector:
    from googleapiclient.discovery import build

    _, token_file = _paths(settings)
    service = build("calendar", "v3", credentials=_load_credentials(token_file),
                    cache_discovery=False)
    return GoogleCalendarConnector(service, settings.triage_google_calendar_id, first_slot)
