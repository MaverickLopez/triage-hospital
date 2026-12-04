"""Logs estructurados en JSON, una línea por evento.

Solo campos administrativos (ids, etiquetas, conteos, latencias). Nunca texto del
paciente, ni crudo ni enmascarado: para ver el texto enmascarado está la traza.
"""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import TextIO

LogValue = str | int | float | bool | None | list[str]

_LOGGER = logging.getLogger("triage")
_FORBIDDEN_FIELDS = {"text", "texto", "masked_text", "texto_enmascarado", "motivo"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "event": record.getMessage(),
        }
        payload.update(getattr(record, "fields", {}))
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(stream: TextIO = sys.stderr, level: int = logging.INFO) -> None:
    """Idempotente: reemplaza el handler anterior (útil en tests con otro stream)."""
    for handler in list(_LOGGER.handlers):
        _LOGGER.removeHandler(handler)
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    _LOGGER.addHandler(handler)
    _LOGGER.setLevel(level)
    _LOGGER.propagate = False


def log_event(event: str, **fields: LogValue) -> None:
    leaked = _FORBIDDEN_FIELDS & fields.keys()
    if leaked:
        raise ValueError(f"campo prohibido en logs: {sorted(leaked)}")
    _LOGGER.info(event, extra={"fields": fields})
