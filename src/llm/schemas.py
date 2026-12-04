"""Salida estructurada que se le pide al LLM (validada con Pydantic)."""

from pydantic import BaseModel, ConfigDict, Field

from src.models import Modality, Specialty, Urgency


class TriageSuggestion(BaseModel):
    """Sugerencia administrativa. Nunca contiene diagnóstico ni consejo médico."""

    model_config = ConfigDict(extra="forbid")

    specialty: Specialty = Field(description="Especialidad del catálogo cerrado del centro.")
    urgency: Urgency = Field(description="Urgencia administrativa para ordenar la agenda.")
    modality: Modality = Field(description="Modalidad del turno.")
    missing_info: list[str] = Field(
        description="Datos administrativos que faltan para agendar bien. Lista vacía si nada."
    )
    rationale: str = Field(
        description="Motivo breve de la sugerencia en lenguaje administrativo, sin términos "
        "clínicos ni diagnósticos.",
        max_length=400,
    )
    confidence: float = Field(ge=0.0, le=1.0, description="Confianza de 0 a 1.")
