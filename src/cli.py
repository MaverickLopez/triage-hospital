"""Línea de comandos: `python -m src.cli queue` lista la cola "Sin triage".

No imprime el texto del paciente: solo id, canal y hora de llegada.
"""

import argparse
import sys

from src.config import get_settings
from src.integrations.base import IntegrationError
from src.integrations.factory import build_request_source


def _cmd_queue() -> int:
    try:
        pending = build_request_source(get_settings()).pending()
    except IntegrationError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f'Cola "Sin triage": {len(pending)} solicitudes pendientes')
    for request in pending:
        print(f"  {request.id}  {request.channel.value:<10}  {request.received_at.isoformat()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="triage")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("queue", help='Lista la cola "Sin triage"')
    args = parser.parse_args(argv)
    if args.command == "queue":
        return _cmd_queue()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
