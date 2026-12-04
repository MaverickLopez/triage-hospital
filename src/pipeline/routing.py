"""Primer paso del pipeline: corte por emergencia antes de cualquier llamada al LLM."""

from collections.abc import Callable
from dataclasses import dataclass

from src.guardrails.emergency_rules import EmergencyCategory, check_emergency
from src.models import AppointmentRequest

EMERGENCY_MESSAGE = (
    "Posible emergencia detectada por reglas. Derivar de inmediato a una persona del "
    "equipo y a la línea de emergencias o guardia. No se clasifica con el modelo."
)


@dataclass(frozen=True)
class EmergencyReferral:
    """Derivación inmediata a humano: no pasa por el LLM ni lleva confianza."""

    request_id: str
    rule_ids: tuple[str, ...]
    categories: tuple[EmergencyCategory, ...]
    message: str = EMERGENCY_MESSAGE


def route[T](
    request: AppointmentRequest, normal_flow: Callable[[AppointmentRequest], T]
) -> EmergencyReferral | T:
    """Si alguna regla matchea, deriva; si no, recién ahí ejecuta el flujo normal (LLM)."""
    check = check_emergency(request.text)
    if check.is_emergency:
        return EmergencyReferral(
            request_id=request.id,
            rule_ids=tuple(m.rule_id for m in check.matches),
            categories=tuple(dict.fromkeys(m.category for m in check.matches)),
        )
    return normal_flow(request)
