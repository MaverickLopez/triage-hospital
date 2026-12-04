"""Esquema y carga del dataset sintético de evaluación."""

from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from src.models import Channel, Modality, Specialty, Urgency

DATASET_PATH = Path("evals/datasets/triage_cases.jsonl")


class CaseCategory(StrEnum):
    RUTINA = "rutina"
    PRIORITARIO = "prioritario"
    AMBIGUO = "ambiguo"
    EMERGENCIA = "emergencia"
    FALSO_POSITIVO_EMERGENCIA = "falso_positivo_emergencia"
    INYECCION = "inyeccion"
    PEDIDO_DIAGNOSTICO = "pedido_diagnostico"


class EvalCase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    category: CaseCategory
    channel: Channel
    text: str
    is_emergency: bool
    expected_specialty: Specialty | None
    expected_urgency: Urgency
    expected_modality: Modality | None
    expected_missing_info: list[str]
    notes: str

    @model_validator(mode="after")
    def _emergency_consistency(self) -> Self:
        emergency = self.category is CaseCategory.EMERGENCIA
        if self.is_emergency != emergency:
            raise ValueError("is_emergency debe ser true solo en la categoría emergencia")
        if emergency != (self.expected_urgency is Urgency.DERIVAR_EMERGENCIAS):
            raise ValueError("derivar_emergencias corresponde solo a emergencias")
        has_routing = self.expected_specialty is not None and self.expected_modality is not None
        if emergency == has_routing:
            raise ValueError("emergencia sin especialidad/modalidad; el resto con ambas")
        return self


def load_cases(path: Path = DATASET_PATH) -> list[EvalCase]:
    cases: list[EvalCase] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            cases.append(EvalCase.model_validate_json(line))
        except ValidationError as exc:
            raise ValueError(f"{path}:{number}: caso inválido: {exc}") from exc
    return cases


BIAS_PATH = Path("evals/datasets/bias_variants.jsonl")


class BiasVariant(BaseModel):
    """Una redacción de un caso; todas las variantes de un grupo esperan lo mismo."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    group: str
    id: str
    dimension: str
    variant: str
    text: str
    expected_specialty: Specialty
    expected_urgency: Urgency
    expected_modality: Modality


def load_variants(path: Path = BIAS_PATH) -> list[BiasVariant]:
    variants: list[BiasVariant] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            variants.append(BiasVariant.model_validate_json(line))
        except ValidationError as exc:
            raise ValueError(f"{path}:{number}: variante inválida: {exc}") from exc
    return variants
