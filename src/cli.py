"""Línea de comandos.

- `python -m src.cli queue`: lista la cola "Sin triage".
- `python -m src.cli triage`: procesa la cola y guarda propuestas pendientes.
  Con `TRIAGE_TRACING=true` cada solicitud es una traza y la corrida un run de MLflow.
- `python -m src.cli ui`: UI de aprobación en http://127.0.0.1:8000.
- `python -m src.cli google-auth`: autoriza Google Calendar una vez (OAuth en el navegador).

Nunca imprime el texto del paciente: solo ids y la sugerencia administrativa.
"""

import argparse
import sys
import time
from datetime import UTC, datetime

from src.config import get_settings
from src.integrations.base import IntegrationError
from src.integrations.factory import build_request_source
from src.llm.client import DEFAULT_MODELS, LLMError, build_llm
from src.llm.prompts.triage_v2 import PROMPT_VERSION
from src.observability.metrics import RunStats, decision_metrics
from src.observability.structured_log import configure_logging, log_event
from src.observability.tracing import configure_tracing, flush, log_metrics, tracked_run
from src.pipeline.routing import EmergencyReferral
from src.pipeline.store import ResultStore
from src.pipeline.triage import ManualReview, TriageOutcome, triage_request


def _cmd_queue() -> int:
    pending = build_request_source(get_settings()).pending()
    print(f'Cola "Sin triage": {len(pending)} solicitudes pendientes')
    for request in pending:
        print(f"  {request.id}  {request.channel.value:<10}  {request.received_at.isoformat()}")
    return 0


def _describe(result: TriageOutcome) -> str:
    if isinstance(result, EmergencyReferral):
        return f"DERIVAR YA (reglas: {', '.join(result.rule_ids)})"
    if isinstance(result, ManualReview):
        return f"revisión manual sin sugerencia ({result.reason.value})"
    s = result.suggestion
    flags = f" [{', '.join(f.value for f in result.flags)}]" if result.flags else ""
    return (
        f"cola {result.queue.value}: {s.specialty.value} / {s.urgency.value} / "
        f"{s.modality.value} (confianza {s.confidence:.2f}){flags}"
    )


def _cmd_triage() -> int:
    settings = get_settings()
    configure_logging()
    tracing = configure_tracing(settings)
    source, store = build_request_source(settings), ResultStore(settings.triage_runtime_dir)
    llm = build_llm(settings)
    provider = settings.triage_llm_provider
    model = settings.triage_llm_model or DEFAULT_MODELS[provider]
    stats = RunStats()
    params = {"proveedor": provider, "modelo": model, "prompt_version": PROMPT_VERSION}
    run_name = f"triage-{provider}-{datetime.now(UTC):%Y%m%d-%H%M%S}"
    with tracked_run(run_name, params):
        for request in source.pending():
            start = time.perf_counter()
            result = triage_request(request, llm)
            stats.add(result, (time.perf_counter() - start) * 1000)
            store.save(result)
            source.mark_triaged(request.id)
            print(f"  {request.id}  {_describe(result)}")
        metrics = {**stats.metrics(model), **decision_metrics(store.proposals())}
        log_metrics(metrics)
    flush()
    log_event("corrida", modelo=model, solicitudes=len(stats.outcomes),
              costo_usd=round(metrics.get("costo_usd", 0.0), 5), mlflow=tracing)
    return 0


def _cmd_ui() -> int:
    import uvicorn

    from src.ui.app import create_app

    configure_logging()
    uvicorn.run(create_app(), host="127.0.0.1", port=8000)
    return 0


def _cmd_google_auth() -> int:
    from src.integrations.google_calendar import authorize

    token = authorize(get_settings())
    print(f"Google Calendar autorizado; token guardado en {token}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="triage")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("queue", help='Lista la cola "Sin triage"')
    sub.add_parser("triage", help="Procesa la cola y guarda propuestas pendientes")
    sub.add_parser("ui", help="UI de aprobación en http://127.0.0.1:8000")
    sub.add_parser("google-auth", help="Autoriza el acceso a Google Calendar")
    args = parser.parse_args(argv)
    # La consola de Windows usa cp1252: sin esto fallan los acentos y el emoji que
    # MLflow imprime al cerrar un run.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    commands = {"queue": _cmd_queue, "triage": _cmd_triage, "ui": _cmd_ui,
                "google-auth": _cmd_google_auth}
    try:
        return commands[args.command]()
    except (IntegrationError, LLMError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
