"""Línea de comandos.

- `python -m src.cli queue`: lista la cola "Sin triage".
- `python -m src.cli triage`: procesa la cola y guarda propuestas pendientes.

Nunca imprime el texto del paciente: solo ids y la sugerencia administrativa.
"""

import argparse
import sys

from src.config import get_settings
from src.integrations.base import IntegrationError
from src.integrations.factory import build_request_source
from src.llm.client import LLMError, build_llm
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
    source, store = build_request_source(settings), ResultStore(settings.triage_runtime_dir)
    llm = build_llm(settings)
    for request in source.pending():
        result = triage_request(request, llm)
        store.save(result)
        source.mark_triaged(request.id)
        print(f"  {request.id}  {_describe(result)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="triage")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("queue", help='Lista la cola "Sin triage"')
    sub.add_parser("triage", help="Procesa la cola y guarda propuestas pendientes")
    args = parser.parse_args(argv)
    commands = {"queue": _cmd_queue, "triage": _cmd_triage}
    try:
        return commands[args.command]()
    except (IntegrationError, LLMError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
