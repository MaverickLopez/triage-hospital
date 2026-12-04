"""Construye las integraciones según la configuración."""

from datetime import datetime, time, timedelta

from src.config import Settings
from src.integrations.base import CalendarConnector, IntegrationError, RequestSource
from src.integrations.local import LocalCalendarSimulator, LocalRequestQueue


def build_request_source(settings: Settings) -> RequestSource:
    return LocalRequestQueue(
        queue_path=settings.triage_queue_path,
        processed_path=settings.triage_runtime_dir / "triaged_ids.json",
    )


def _next_morning() -> datetime:
    tomorrow = datetime.now().astimezone() + timedelta(days=1)
    return datetime.combine(tomorrow.date(), time(9, 0), tzinfo=tomorrow.tzinfo)


def build_calendar(settings: Settings) -> CalendarConnector:
    if settings.triage_calendar_backend == "local":
        return LocalCalendarSimulator(settings.triage_runtime_dir / "agenda.json", _next_morning)
    if settings.triage_calendar_backend == "google":
        from src.integrations.google_calendar import build_google_calendar

        return build_google_calendar(settings, _next_morning)
    raise IntegrationError(f"Backend de agenda desconocido: {settings.triage_calendar_backend}")
