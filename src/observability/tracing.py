"""Tracing con MLflow: un span por paso del pipeline.

Desactivado por defecto (`TRIAGE_TRACING=false`): en ese modo los spans son no-op y
no se importa ni contacta ningún servidor, así el modo mock y los tests corren sin
MLflow. Spans manuales, sin `mlflow.langchain.autolog()`: así se controla
exactamente qué sale del proceso.

Privacidad: ningún span recibe el texto crudo. Solo se exporta el texto ya
enmascarado y, como segunda barrera, un procesador vuelve a pasar `mask_pii` por
todo string de inputs/outputs antes de exportar.
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any, Protocol

from src.config import Settings
from src.guardrails.pii import mask_pii


class Span(Protocol):
    def set_inputs(self, inputs: Any) -> None: ...  # noqa: ANN401 - payload JSON libre
    def set_outputs(self, outputs: Any) -> None: ...  # noqa: ANN401
    def set_attributes(self, attributes: dict[str, Any]) -> None: ...
    def set_status(self, status: Any) -> None: ...  # noqa: ANN401


class _NoopSpan:
    def set_inputs(self, inputs: Any) -> None:  # noqa: ANN401
        return None

    def set_outputs(self, outputs: Any) -> None:  # noqa: ANN401
        return None

    def set_attributes(self, attributes: dict[str, Any]) -> None:
        return None

    def set_status(self, status: Any) -> None:  # noqa: ANN401
        return None


_NOOP = _NoopSpan()
_state = {"enabled": False}


def redact(value: object) -> object:
    """Enmascara PII en todo string anidado (idempotente sobre texto ya enmascarado)."""
    if isinstance(value, str):
        return mask_pii(value).text
    if isinstance(value, Mapping):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    return value


def _redact_span(span: Any) -> None:  # noqa: ANN401 - LiveSpan de MLflow
    span.set_inputs(redact(span.inputs))
    span.set_outputs(redact(span.outputs))


def configure_tracing(settings: Settings) -> bool:
    """Activa el tracing si `TRIAGE_TRACING` está prendido. Devuelve si quedó activo."""
    if not settings.triage_tracing:
        _state["enabled"] = False
        return False
    import mlflow

    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    mlflow.set_experiment(settings.triage_mlflow_experiment)
    mlflow.tracing.configure(span_processors=[_redact_span])
    mlflow.tracing.enable()
    _state["enabled"] = True
    return True


def disable_tracing() -> None:
    _state["enabled"] = False


def tracing_enabled() -> bool:
    return _state["enabled"]


@contextmanager
def span(name: str, span_type: str = "UNKNOWN",
         inputs: Mapping[str, object] | None = None) -> Iterator[Span]:
    if not _state["enabled"]:
        yield _NOOP
        return
    import mlflow

    with mlflow.start_span(name=name, span_type=span_type) as live:
        if inputs is not None:
            live.set_inputs(dict(inputs))
        yield live


def tag_trace(tags: dict[str, str]) -> None:
    if _state["enabled"]:
        import mlflow

        mlflow.update_current_trace(tags=tags)


def current_trace_id() -> str | None:
    if not _state["enabled"]:
        return None
    import mlflow

    active = mlflow.get_current_active_span()
    return None if active is None else str(active.trace_id)


@contextmanager
def tracked_run(name: str, params: Mapping[str, str]) -> Iterator[None]:
    """Run de MLflow que agrupa las trazas de una corrida; no-op si está desactivado."""
    if not _state["enabled"]:
        yield
        return
    import mlflow

    with mlflow.start_run(run_name=name):
        mlflow.log_params(dict(params))
        yield


def log_metrics(metrics: Mapping[str, float]) -> None:
    if _state["enabled"]:
        import mlflow

        mlflow.log_metrics(dict(metrics))


def flush() -> None:
    if _state["enabled"]:
        import mlflow

        mlflow.flush_trace_async_logging()
