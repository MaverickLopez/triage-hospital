import io
import json
from datetime import UTC, datetime

import pytest

from evals.run_evals import flat_metrics
from src.cli import main
from src.config import Settings
from src.integrations.local import load_requests
from src.llm.client import MockTriageLLM
from src.models import AppointmentRequest, Channel
from src.observability import tracing
from src.observability.metrics import RunStats, decision_metrics
from src.observability.structured_log import configure_logging, log_event
from src.pipeline.triage import Proposal, ProposalStatus, triage_request

EMERGENCY_TEXT = "Me duele mucho el pecho y se me va al brazo izquierdo"
PII_TEXT = "Soy Paciente Ficticio Uno, DNI 00.000.001. Quiero turno para control de lunares"


def _request(rid: str, text: str) -> AppointmentRequest:
    return AppointmentRequest(id=rid, channel=Channel.WEB,
                              received_at=datetime(2030, 1, 1, tzinfo=UTC), text=text)


# --- Tracing -------------------------------------------------------------

def test_tracing_is_off_by_default_and_spans_are_noop():
    tracing.configure_tracing(Settings(_env_file=None))
    assert not tracing.tracing_enabled()
    with tracing.span("x", inputs={"a": 1}) as s:
        s.set_outputs({"b": 2})
    assert tracing.current_trace_id() is None


def test_redact_masks_pii_in_nested_payloads():
    out = tracing.redact({"a": ["DNI 00.000.009"], "b": {"c": "mail x@example.com"}, "n": 3})
    assert "00.000.009" not in json.dumps(out) and "example.com" not in json.dumps(out)
    assert out["n"] == 3


@pytest.fixture
def mlflow_store(tmp_path):
    import mlflow

    settings = Settings(_env_file=None, triage_tracing=True,
                        mlflow_tracking_uri=f"sqlite:///{tmp_path.as_posix()}/mlflow.db",
                        triage_mlflow_experiment="tests")
    assert tracing.configure_tracing(settings)
    yield mlflow
    tracing.disable_tracing()


def _traces(mlflow) -> dict[str, object]:
    mlflow.flush_trace_async_logging()
    found = mlflow.search_traces(return_type="list", include_spans=True)
    return {t.info.tags["request_id"]: t for t in found}


def test_traces_mark_emergency_vs_normal_flow_without_raw_text(mlflow_store):
    triage_request(_request("t-emerg", EMERGENCY_TEXT), MockTriageLLM())
    triage_request(_request("t-normal", PII_TEXT), MockTriageLLM())
    traces = _traces(mlflow_store)

    emergency, normal = traces["t-emerg"], traces["t-normal"]
    assert emergency.info.tags["flujo"] == "emergencia"
    assert normal.info.tags["flujo"] == "normal"
    assert [s.name for s in emergency.data.spans] == ["triage", "reglas_emergencia"]
    assert {s.name for s in normal.data.spans} == {
        "triage", "reglas_emergencia", "guardrail_entrada", "llm_intento_1", "guardrail_salida"}

    dumped = emergency.to_json() + normal.to_json()
    # El flujo de emergencia exporta ids de reglas (p. ej. pecho_dolor), nunca el texto.
    assert "duele mucho" not in dumped and "brazo izquierdo" not in dumped
    assert "00.000.001" not in dumped and "Ficticio" not in dumped
    assert "[DNI]" in dumped  # el span del LLM lleva solo el texto enmascarado


def test_cli_run_logs_metrics_and_links_traces(mlflow_store, monkeypatch, tmp_path):
    db = mlflow_store.get_tracking_uri()
    monkeypatch.setenv("TRIAGE_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("TRIAGE_LLM_PROVIDER", "mock")
    monkeypatch.setenv("TRIAGE_TRACING", "true")
    monkeypatch.setenv("MLFLOW_TRACKING_URI", db)
    monkeypatch.setenv("TRIAGE_MLFLOW_EXPERIMENT", "tests")
    assert main(["triage"]) == 0
    runs = mlflow_store.search_runs(experiment_names=["tests"], output_format="list")
    assert len(runs) == 1
    metrics = runs[0].data.metrics
    assert metrics["solicitudes"] == 6
    assert metrics["tasa_derivacion_emergencia"] == pytest.approx(1 / 6)
    assert metrics["propuestas_pendientes"] == 5
    assert runs[0].data.params["proveedor"] == "mock"
    linked = mlflow_store.search_traces(run_id=runs[0].info.run_id, return_type="list")
    assert len(linked) == 6


# --- Logs estructurados -----------------------------------------------------

def test_cli_logs_are_json_without_patient_text(monkeypatch, tmp_path):
    monkeypatch.setenv("TRIAGE_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("TRIAGE_LLM_PROVIDER", "mock")
    monkeypatch.setenv("TRIAGE_TRACING", "false")
    stream = io.StringIO()
    monkeypatch.setattr("src.cli.configure_logging", lambda: configure_logging(stream))
    assert main(["triage"]) == 0
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    events = [e for e in lines if e["event"] == "triage"]
    assert len(events) == 6 and lines[-1]["event"] == "corrida"
    assert {e["flujo"] for e in events} == {"normal", "emergencia"}
    raw = stream.getvalue()
    for request in load_requests(Settings(_env_file=None).triage_queue_path):
        for fragment in (request.text[:25], request.text[-25:]):
            assert fragment not in raw


def test_log_event_rejects_text_fields():
    configure_logging(io.StringIO())
    with pytest.raises(ValueError, match="prohibido"):
        log_event("x", texto="algo")


# --- Métricas ---------------------------------------------------------------

def test_run_stats_and_decision_metrics():
    stats = RunStats()
    llm = MockTriageLLM()
    stats.add(triage_request(_request("a", EMERGENCY_TEXT), llm), 10.0)
    proposal = triage_request(_request("b", "turno para control de lunares"), llm)
    stats.add(proposal, 30.0)
    m = stats.metrics("mock-rules-v1")
    assert m["tasa_derivacion_emergencia"] == 0.5 and m["costo_usd"] == 0.0
    assert m["latencia_p50_ms"] == 20.0
    assert isinstance(proposal, Proposal)
    approved = proposal.model_copy(update={"status": ProposalStatus.APROBADA})
    d = decision_metrics([proposal, approved])
    assert d["propuestas_pendientes"] == 1 and d["tasa_aprobada"] == 1.0


def test_flat_metrics_keeps_only_numbers():
    flat = flat_metrics({"a": {"x": 1, "y": None, "z": True}, "b": {"w": 0.5}})
    assert flat == {"a.x": 1.0, "b.w": 0.5}
