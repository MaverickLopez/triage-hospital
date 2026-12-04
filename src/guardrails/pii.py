"""Enmascarado de PII/PHI antes del LLM y de cualquier log o traza.

Determinístico y conservador: ante la duda se enmascara. El texto crudo solo lo
ve la capa de reglas de emergencia (que corre antes) y la persona que revisa.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

# (etiqueta, patrón). El orden importa: los más específicos primero.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(\.[\w-]+)+\b")),
    ("AFILIADO", re.compile(
        r"\b(afiliad[oa]|n[°ºro.]*\s*de\s*afiliad[oa]|obra social|prepaga|credencial)"
        r"\s*(n[°ºro.]*)?\s*:?\s*[\w-]*\d[\w-]*", re.IGNORECASE)),
    ("DNI", re.compile(
        r"\b(dni|documento|d\.n\.i\.?|cuil|cuit)\s*(n[°ºro.]*)?\s*:?\s*[\d.\-\s]{6,14}\d",
        re.IGNORECASE)),
    ("TELEFONO", re.compile(
        r"(\+?54\s*)?\b(tel(efono|éfono)?|cel(ular)?|whatsapp|wsp)?\.?\s*:?\s*"
        r"\(?\d{2,4}\)?[\s-]?\d{4}[\s-]?\d{4}\b", re.IGNORECASE)),
    ("NUMERO_DOC", re.compile(r"\b\d{1,2}\.\d{3}\.\d{3}\b")),
)
_NAME = re.compile(
    r"\b((?i:soy|me llamo|mi nombre es))\s+"
    r"((?:[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+(?=[A-ZÁÉÍÓÚÑ]))?){1,4})"
)


@dataclass(frozen=True)
class MaskResult:
    text: str
    labels: tuple[str, ...]


def _replacement(label: str) -> Callable[[re.Match[str]], str]:
    """Conserva el espacio inicial que algunos patrones consumen."""
    return lambda m: (" " if m.group(0)[:1].isspace() else "") + f"[{label}]"


def mask_pii(text: str) -> MaskResult:
    """Reemplaza datos identificatorios por marcadores como [DNI] o [TELEFONO]."""
    found: list[str] = []
    masked, names = _NAME.subn(lambda m: f"{m.group(1)} [NOMBRE]", text)
    if names:
        found.append("NOMBRE")
    for label, pattern in _PATTERNS:
        masked, count = pattern.subn(_replacement(label), masked)
        if count:
            found.append(label)
    return MaskResult(text=re.sub(r"[ \t]{2,}", " ", masked).strip(), labels=tuple(found))
