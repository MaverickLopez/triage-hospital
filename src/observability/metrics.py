"""Métricas agregadas de una corrida del triage (se loguean al run de MLflow)."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import median, quantiles

from src.llm.pricing import cost_usd
from src.pipeline.routing import EmergencyReferral
from src.pipeline.triage import (
    ManualReason,
    ManualReview,
    Proposal,
    ProposalStatus,
    ReviewQueue,
    TriageOutcome,
)


def _p95(values: Sequence[float]) -> float:
    return quantiles(values, n=20)[-1] if len(values) >= 2 else (values[0] if values else 0.0)


@dataclass
class RunStats:
    outcomes: list[TriageOutcome] = field(default_factory=list)
    latencies_ms: list[float] = field(default_factory=list)

    def add(self, outcome: TriageOutcome, latency_ms: float) -> None:
        self.outcomes.append(outcome)
        self.latencies_ms.append(latency_ms)

    def metrics(self, model: str) -> dict[str, float]:
        """`model`: el de la corrida; el costo incluye tokens de casos que fueron a revisión."""
        n = len(self.outcomes)
        if n == 0:
            return {"solicitudes": 0.0}
        proposals = [o for o in self.outcomes if isinstance(o, Proposal)]
        manual = [o for o in self.outcomes if isinstance(o, ManualReview)]
        llm_flow = len(proposals) + len(manual)
        tokens_in = (sum(p.input_tokens for p in proposals)
                     + sum(m.input_tokens for m in manual))
        tokens_out = (sum(p.output_tokens for p in proposals)
                      + sum(m.output_tokens for m in manual))
        blocked = sum(m.reason is ManualReason.CONTENIDO_CLINICO for m in manual)
        to_manual = len(manual) + sum(p.queue is ReviewQueue.REVISION_MANUAL for p in proposals)
        return {
            "solicitudes": float(n),
            "tasa_derivacion_emergencia": sum(
                isinstance(o, EmergencyReferral) for o in self.outcomes) / n,
            "tasa_bloqueo_clinico": blocked / llm_flow if llm_flow else 0.0,
            "tasa_revision_manual": to_manual / llm_flow if llm_flow else 0.0,
            "latencia_p50_ms": median(self.latencies_ms),
            "latencia_p95_ms": _p95(self.latencies_ms),
            "tokens_entrada_por_solicitud": tokens_in / llm_flow if llm_flow else 0.0,
            "tokens_salida_por_solicitud": tokens_out / llm_flow if llm_flow else 0.0,
            "costo_usd": cost_usd(model, tokens_in, tokens_out),
        }


def decision_metrics(proposals: Sequence[Proposal]) -> dict[str, float]:
    """Tasas de decisión humana sobre las propuestas guardadas (aprobación en Hito 7)."""
    decided = [p for p in proposals if p.status is not ProposalStatus.PENDIENTE]
    out = {"propuestas_pendientes": float(len(proposals) - len(decided)),
           "propuestas_decididas": float(len(decided))}
    for status in (ProposalStatus.APROBADA, ProposalStatus.EDITADA, ProposalStatus.RECHAZADA):
        out[f"tasa_{status.value}"] = (
            sum(p.status is status for p in decided) / len(decided) if decided else 0.0)
    return out
