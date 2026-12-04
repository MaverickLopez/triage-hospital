from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.cli import main
from src.integrations.base import BookingRequest, IntegrationError
from src.integrations.local import LocalCalendarSimulator, LocalRequestQueue, load_requests
from src.models import Modality, Specialty, Urgency

SAMPLE_QUEUE = Path("data/queue/sin_triage.jsonl")
START = datetime(2030, 1, 8, 9, 0, tzinfo=timezone(timedelta(hours=-3)))


def test_sample_queue_is_valid():
    requests = load_requests(SAMPLE_QUEUE)
    assert len(requests) >= 5
    assert len({r.id for r in requests}) == len(requests)


def test_queue_pending_excludes_triaged(tmp_path):
    queue = LocalRequestQueue(SAMPLE_QUEUE, tmp_path / "done.json")
    first = queue.pending()[0]
    queue.mark_triaged(first.id)
    assert first.id not in {r.id for r in queue.pending()}
    assert len(queue.pending()) == len(load_requests(SAMPLE_QUEUE)) - 1


def test_invalid_line_reports_line_number(tmp_path):
    bad = tmp_path / "q.jsonl"
    bad.write_text('{"id": "x"}\n', encoding="utf-8")
    with pytest.raises(IntegrationError, match=r"q\.jsonl:1"):
        load_requests(bad)


def test_missing_queue_file_raises(tmp_path):
    with pytest.raises(IntegrationError):
        LocalRequestQueue(tmp_path / "nope.jsonl", tmp_path / "d.json").pending()


def _booking(request_id: str) -> BookingRequest:
    return BookingRequest(
        request_id=request_id,
        specialty=Specialty.CLINICA_GENERAL,
        urgency=Urgency.RUTINA,
        modality=Modality.PRESENCIAL,
    )


def test_simulator_books_consecutive_slots(tmp_path):
    calendar = LocalCalendarSimulator(tmp_path / "agenda.json", lambda: START)
    first = calendar.book(_booking("a"))
    second = calendar.book(_booking("b"))
    assert first.start == START
    assert second.start == first.end
    assert [b.request_id for b in calendar.bookings()] == ["a", "b"]


def test_cli_queue_lists_ids_without_patient_text(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("TRIAGE_RUNTIME_DIR", str(tmp_path))
    assert main(["queue"]) == 0
    out = capsys.readouterr().out
    assert "q001" in out
    assert "DNI" not in out
