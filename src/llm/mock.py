"""LLM simulado: reglas simples por palabras clave, determinístico y sin red.

No pretende ser bueno clasificando; sirve para tests y para correr el sistema
completo sin modelo ni credenciales. Nunca sugiere derivar a emergencias: eso es
trabajo exclusivo de la capa de reglas de emergencia.
"""

import re

from src.guardrails.emergency_rules import normalize
from src.llm.schemas import TriageSuggestion
from src.models import Modality, Specialty, Urgency

_SPECIALTY_KEYWORDS: tuple[tuple[Specialty, str], ...] = (
    (Specialty.PEDIATRIA, r"\b(hij[oa]|nen[ea]|bebe|pediatra|nino sano)\b"),
    (Specialty.TRAUMATOLOGIA, r"\b(tobillo|rodilla|columna|espalda|esguince|trauma\w*|hueso)"),
    (Specialty.GINECOLOGIA, r"\b(pap|gine\w*|anticonceptiv\w*|atraso|flujo)\b"),
    (Specialty.CARDIOLOGIA, r"\b(cardio\w*|presion|electrocardiograma|ergometria)\b"),
    (Specialty.DERMATOLOGIA, r"\b(lunar\w*|piel|derma\w*|mancha|erupcion)\b"),
    (Specialty.OFTALMOLOGIA, r"\b(ojo|ojos|lentes|anteojos|oftalmo\w*|vista|graduacion)\b"),
    (Specialty.OTORRINOLARINGOLOGIA, r"\b(oido|garganta|otorrino|nariz|ronc\w*|audiometria)"),
    (Specialty.SALUD_MENTAL, r"\b(psicolog\w*|psiquiatra|terapia|ansiedad|triste\w*)\b"),
    (Specialty.GASTROENTEROLOGIA, r"\b(panza|acidez|diarrea|gastro\w*|colonoscopia)\b"),
)
_PRIORITY = r"\b(hace \d+ dias|empeora|peor|fiebre|hinchad[oa]|desde ayer|ayer)\b"
_VIRTUAL = r"\b(receta|resultados|renovar|renueve)\b"
_DURATION = r"\b(hace|desde|ayer|anual|cada|control)\b"


def _specialty(text: str) -> Specialty | None:
    for specialty, pattern in _SPECIALTY_KEYWORDS:
        if re.search(pattern, text):
            return specialty
    return None


def mock_suggestion(text: str) -> TriageSuggestion:
    normalized = normalize(text)
    specialty = _specialty(normalized)
    missing = [] if re.search(_DURATION, normalized) else ["hace cuánto ocurre"]
    if specialty is None:
        missing.append("motivo del turno o especialidad buscada")
    return TriageSuggestion(
        specialty=specialty or Specialty.CLINICA_GENERAL,
        urgency=Urgency.PRIORITARIA if re.search(_PRIORITY, normalized) else Urgency.RUTINA,
        modality=Modality.VIRTUAL if re.search(_VIRTUAL, normalized) else Modality.PRESENCIAL,
        missing_info=missing,
        rationale="Sugerencia del modo simulado según palabras clave del pedido de turno.",
        confidence=0.6 if specialty else 0.3,
    )
