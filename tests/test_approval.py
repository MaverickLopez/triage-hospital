import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from googleapiclient.discovery import build
from googleapiclient.http import HttpMockSequence

from src.cli import main
from src.config import Settings
from src.integrations.base import (
    BookingConfirmation,
    BookingRequest,
    CalendarConnector,
    IntegrationError,
)
from src.integrations.factory import build_calendar
from src.integrations.google_calendar import (
    PRIVATE_KEY,
    GoogleCalendarConnector,
    first_free_slot,
)
from src.models import Classification, Modality, Specialty, Urgency
from src.pipeline.approval import ApprovalService, DecisionError
from src.pipeline.store import ResultStore
from src.pipeline.triage import ManualReason, ManualReview, ProposalStatus
from src.ui.app import create_app

ART = timezone(timedelta(hours=-3))


@dataclass
class SpyCalendar(CalendarConnector):
    """Registra cada turno; `fail` simula una caída de la agenda."""

    booked: list[BookingRequest] = field(default_factory=list)
    fail: bool = False

    def book(self, booking: BookingRequest) -> BookingConfirmation:
        if self.fail:
            raise IntegrationError("agenda caída")
        self.booked.append(booking)
        start = datetime(2030, 1, 8, 9, tzinfo=ART) + timedelta(minutes=30 * len(self.booked))
        return BookingConfirmation(event_id=f"evt-{len(self.booked)}",
                                   request_id=booking.request_id, start=start,
                                   end=start + timedelta(minutes=30))


@pytest.fixture
def store(tmp_path, monkeypatch) -> ResultStore:
    """Cola de ejemplo procesada en modo mock: 5 propuestas y 1 derivación."""
    monkeypatch.setenv("TRIAGE_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("TRIAGE_LLM_PROVIDER", "mock")
    monkeypatch.setenv("TRIAGE_TRACING", "false")
    assert main(["triage"]) == 0
    result = ResultStore(tmp_path)
    result.save_manual(ManualReview(
        request_id="m1", reason=ManualReason.CONTENIDO_CLINICO, detail="x",
        masked_text="turno para [NOMBRE]", attempts=2, created_at=datetime.now(UTC)))
    return result


def _status(store: ResultStore, request_id: str) -> ProposalStatus:
    return next(p.status for p in store.proposals() if p.request_id == request_id)


# --- Servicio --------------------------------------------------------------

def test_approve_books_once_and_records_feedback(store):
    calendar = SpyCalendar()
    service = ApprovalService(store, calendar)
    decided = service.approve("q001", note="llamar a la mañana")
    assert decided.status is ProposalStatus.APROBADA and decided.event_id == "evt-1"
    assert calendar.booked[0].specialty == decided.suggestion.specialty
    with pytest.raises(DecisionError, match="ya fue aprobada"):
        service.approve("q001")
    assert len(calendar.booked) == 1
    feedback = store.feedback()
    assert len(feedback) == 1 and feedback[0]["action"] == "aprobada"
    assert feedback[0]["changed_fields"] == [] and feedback[0]["event_id"] == "evt-1"


def test_reject_never_touches_the_calendar(store):
    calendar = SpyCalendar(fail=True)  # cualquier llamada fallaría
    decided = ApprovalService(store, calendar).reject("q001", note="duplicado")
    assert decided.status is ProposalStatus.RECHAZADA and decided.event_id is None
    assert calendar.booked == []
    assert store.feedback()[0]["action"] == "rechazada"


def test_edit_books_the_human_classification_and_logs_the_diff(store):
    calendar = SpyCalendar()
    final = Classification(specialty=Specialty.OFTALMOLOGIA, urgency=Urgency.PRIORITARIA,
                           modality=Modality.PRESENCIAL)
    decided = ApprovalService(store, calendar).edit("q001", final)
    assert decided.status is ProposalStatus.EDITADA
    assert calendar.booked[0].specialty is Specialty.OFTALMOLOGIA
    fb = store.feedback()[0]
    assert fb["final"]["specialty"] == "oftalmologia" and "specialty" in fb["changed_fields"]
    stored = next(p for p in store.proposals() if p.request_id == "q001")
    assert stored.final == final  # queda en la propuesta, no solo en el feedback


def test_approve_records_the_suggestion_as_final(store):
    decided = ApprovalService(store, SpyCalendar()).approve("q002")
    s = decided.suggestion
    assert decided.final == Classification(specialty=s.specialty, urgency=s.urgency,
                                           modality=s.modality)


def test_proposals_saved_before_the_final_field_still_load(store, tmp_path):
    path = tmp_path / "proposals.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for item in data:
        item.pop("final", None)
    path.write_text(json.dumps(data), encoding="utf-8")
    assert all(p.final is None for p in store.proposals())


def test_emergency_urgency_is_never_booked(store):
    calendar = SpyCalendar()
    final = Classification(specialty=Specialty.CLINICA_GENERAL,
                           urgency=Urgency.DERIVAR_EMERGENCIAS, modality=Modality.PRESENCIAL)
    with pytest.raises(DecisionError, match="derivar_emergencias"):
        ApprovalService(store, calendar).edit("q001", final)
    assert calendar.booked == [] and _status(store, "q001") is ProposalStatus.PENDIENTE


def test_calendar_failure_keeps_proposal_pending(store):
    with pytest.raises(IntegrationError):
        ApprovalService(store, SpyCalendar(fail=True)).approve("q001")
    assert _status(store, "q001") is ProposalStatus.PENDIENTE and store.feedback() == []


def test_staff_notes_are_masked_in_feedback(store):
    ApprovalService(store, SpyCalendar()).reject("q001", note="Llamé al DNI 00.000.009")
    assert "00.000.009" not in json.dumps(store.feedback())


def test_manual_review_classify_and_reject(store):
    calendar = SpyCalendar()
    service = ApprovalService(store, calendar)
    final = Classification(specialty=Specialty.CLINICA_GENERAL, urgency=Urgency.RUTINA,
                           modality=Modality.VIRTUAL)
    decided = service.classify_manual("m1", final)
    assert decided.status is ProposalStatus.EDITADA and decided.event_id == "evt-1"
    with pytest.raises(DecisionError):
        service.reject_manual("m1")
    assert store.feedback()[0]["source"] == "revision_manual"


def test_unknown_request_fails(store):
    with pytest.raises(DecisionError, match="No existe"):
        ApprovalService(store, SpyCalendar()).approve("nope")


# --- UI --------------------------------------------------------------------

@pytest.fixture
def client(store, tmp_path):
    calendar = SpyCalendar()
    settings = Settings(_env_file=None, triage_runtime_dir=tmp_path)
    return TestClient(create_app(settings, calendar)), calendar


def test_index_lists_queues_masked_text_and_emergency_banner(client):
    http, _ = client
    page = http.get("/").text
    assert "Derivaciones de emergencia (1)" in page and "q004" in page
    assert "Para aprobar" in page and "q001" in page and "m1" in page
    assert "00.000.001" not in page and "Ficticio" not in page and "[DNI]" in page
    assert "htmx.org@2.0.11" in page and 'integrity="sha384-' in page


def test_htmx_approve_returns_decided_card_and_books(client):
    http, calendar = client
    r = http.post("/propuestas/q001/aprobar", headers={"HX-Request": "true"})
    assert r.status_code == 200 and "turno evt-1" in r.text
    assert len(calendar.booked) == 1
    again = http.post("/propuestas/q001/aprobar", headers={"HX-Request": "true"})
    assert "ya fue aprobada" in again.text and len(calendar.booked) == 1


def test_form_reject_without_js_redirects_and_does_not_book(client):
    http, calendar = client
    r = http.post("/propuestas/q002/rechazar", data={"note": "no corresponde"},
                  follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert calendar.booked == []
    assert "Rechazada: no se tocó la agenda" in http.get("/").text


def test_edited_card_shows_what_was_booked_not_the_suggestion(client, store):
    http, calendar = client
    suggested = next(p.suggestion for p in store.proposals() if p.request_id == "q001")
    form = {"specialty": "oftalmologia", "urgency": "prioritaria", "modality": "virtual"}
    assert suggested.specialty.value != "oftalmologia"
    card = http.post("/propuestas/q001/editar", data=form, headers={"HX-Request": "true"}).text
    assert "Agendado: oftalmologia / prioritaria / virtual" in card
    assert f"sugerencia: {suggested.specialty.value}" in card
    assert calendar.booked[0].specialty is Specialty.OFTALMOLOGIA
    page = http.get("/").text
    assert "Agendado: oftalmologia / prioritaria / virtual" in page


def test_approved_card_does_not_repeat_the_suggestion(client):
    http, _ = client
    card = http.post("/propuestas/q002/aprobar", headers={"HX-Request": "true"}).text
    assert "Agendado: " in card and "sugerencia:" not in card


def test_manual_card_shows_what_was_booked(client):
    http, _ = client
    form = {"specialty": "clinica_general", "urgency": "rutina", "modality": "virtual"}
    card = http.post("/revision/m1/clasificar", data=form, headers={"HX-Request": "true"}).text
    assert "Agendado: clinica_general / rutina / virtual" in card


def test_edit_form_rejects_values_outside_the_closed_lists(client):
    http, calendar = client
    r = http.post("/propuestas/q001/editar",
                  data={"specialty": "neurocirugia", "urgency": "rutina", "modality": "virtual"})
    assert r.status_code == 422 and calendar.booked == []


def test_ui_shows_calendar_errors_on_the_card(store, tmp_path):
    settings = Settings(_env_file=None, triage_runtime_dir=tmp_path)
    http = TestClient(create_app(settings, SpyCalendar(fail=True)))
    r = http.post("/propuestas/q001/aprobar", headers={"HX-Request": "true"})
    assert "agenda caída" in r.text and "Aprobar y agendar" in r.text


# --- Google Calendar (con el mock HTTP oficial de google-api-python-client) --

MONDAY_9 = datetime(2030, 1, 7, 9, tzinfo=ART)


def test_first_free_slot_skips_busy_weekends_and_after_hours():
    busy = [(MONDAY_9, MONDAY_9 + timedelta(hours=8))]  # lunes completo
    assert first_free_slot(busy, MONDAY_9) == MONDAY_9 + timedelta(days=1)
    friday_late = datetime(2030, 1, 11, 16, 45, tzinfo=ART)
    assert first_free_slot([], friday_late) == datetime(2030, 1, 14, 9, tzinfo=ART)


def _google(responses: list[dict[str, object]]) -> tuple[GoogleCalendarConnector,
                                                         HttpMockSequence]:
    http = HttpMockSequence([({"status": "200"}, json.dumps(r)) for r in responses])
    service = build("calendar", "v3", http=http, static_discovery=True)
    return GoogleCalendarConnector(service, "", lambda: MONDAY_9), http


BOOKING = BookingRequest(request_id="q001", specialty=Specialty.DERMATOLOGIA,
                         urgency=Urgency.RUTINA, modality=Modality.PRESENCIAL)


def test_google_books_first_free_slot_without_patient_data():
    busy = {"items": [{"start": {"dateTime": MONDAY_9.isoformat()},
                       "end": {"dateTime": (MONDAY_9 + timedelta(minutes=30)).isoformat()}}]}
    connector, http = _google([{"items": []}, busy, {"id": "gcal-123"}])
    confirmation = connector.book(BOOKING)
    assert confirmation.event_id == "gcal-123"
    assert confirmation.start == MONDAY_9 + timedelta(minutes=30)
    lookup_uri, _, _, _ = http.request_sequence[0]
    assert parse_qs(urlparse(lookup_uri).query)["privateExtendedProperty"] == [
        f"{PRIVATE_KEY}=q001"]
    uri, method, body, _ = http.request_sequence[2]
    assert method == "POST" and "/calendars/primary/events" in uri
    event = json.loads(body)
    assert event["summary"] == "Turno dermatologia (presencial)"
    assert event["extendedProperties"]["private"][PRIVATE_KEY] == "q001"
    assert set(event) == {"summary", "description", "start", "end", "extendedProperties"}


def test_google_is_idempotent_per_request():
    start = MONDAY_9 + timedelta(hours=2)
    existing = {"items": [{"id": "gcal-old", "start": {"dateTime": start.isoformat()},
                           "end": {"dateTime": (start + timedelta(minutes=30)).isoformat()}}]}
    connector, http = _google([existing])
    confirmation = connector.book(BOOKING)
    assert confirmation.event_id == "gcal-old" and len(http.request_sequence) == 1


def test_google_http_errors_become_integration_errors():
    http = HttpMockSequence([({"status": "403"}, '{"error": {"message": "forbidden"}}')])
    service = build("calendar", "v3", http=http, static_discovery=True)
    with pytest.raises(IntegrationError, match="Google Calendar"):
        GoogleCalendarConnector(service, "", lambda: MONDAY_9).book(BOOKING)


def test_google_backend_requires_configuration_and_authorization(tmp_path):
    with pytest.raises(IntegrationError, match="TRIAGE_GOOGLE_CREDENTIALS_FILE"):
        build_calendar(Settings(_env_file=None, triage_calendar_backend="google"))
    settings = Settings(_env_file=None, triage_calendar_backend="google",
                        triage_google_credentials_file=str(tmp_path / "credentials.json"),
                        triage_google_token_file=str(tmp_path / "token.json"))
    with pytest.raises(IntegrationError, match="google-auth"):
        build_calendar(settings)
