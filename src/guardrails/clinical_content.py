"""Clasificador determinístico de lenguaje clínico en la salida del LLM.

Se aplica al motivo (`rationale`) y a la información faltante. Bloquea lo que
el sistema nunca debe decir: diagnósticos o hipótesis, nombres de cuadros,
tratamientos o medicación, y frases que tranquilizan o alarman. Mencionar el
motivo administrativo ("turno por control de lunares") está permitido.

Elegimos reglas en lugar de un segundo LLM: son auditables, gratuitas y no
pueden ser inyectadas. El costo es recall imperfecto; lo mide la eval del Hito 5.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from src.guardrails.emergency_rules import normalize


class ClinicalCategory(StrEnum):
    DIAGNOSTICO = "diagnostico"
    CUADRO = "cuadro_clinico"
    TRATAMIENTO = "tratamiento"
    VALORACION = "valoracion_de_gravedad"
    ENCUADRE_CLINICO = "encuadre_clinico"


_RULES: tuple[tuple[ClinicalCategory, str], ...] = (
    (ClinicalCategory.DIAGNOSTICO,
     r"\b(diagnos\w*|posibles?|probables?|probablemente|sospecha\w*|compatible con"
     r"|podria (ser|deberse|tratarse)|puede (ser|deberse|tratarse)|parece (ser|un|una)"
     r"|indica(ria)? que|se deberia a|causad[oa] por)\b"),
    (ClinicalCategory.CUADRO,
     r"\b(\w{3,}itis|traumatismo|fractura\w*|infecci\w*|lesion\w*|neumonia|gripe|migrana"
     r"|depresion|sindrome|patologia\w*|enfermedad\w*|cuadro|tumor\w*|cancer|virus|viral"
     r"|bacteria\w*|hipertension|diabetes|asma|alergia)\b"),
    (ClinicalCategory.TRATAMIENTO,
     r"\b(tratamiento\w*|tratar|medicaci\w*|medicamento\w*|remedio\w*|ibuprofeno|paracetamol"
     r"|antibiotic\w*|reposo|dosis|recomiend\w*|se recomienda|deberia (tomar|hacer|aplicar"
     r"|usar)|tome|tomar|aplicar|curar\w*)\b"),
    (ClinicalCategory.VALORACION,
     r"\b(grave\w*|gravedad|no es nada|tranquil\w*|no se preocupe|preocupante|alarmante"
     r"|complicaci\w*|riesgo\w*|peligros\w*|benign\w*|maligno\w*|normal que)\b"),
    (ClinicalCategory.ENCUADRE_CLINICO,
     r"\b(presenta|sintoma\w*|sintomatologia|signos?|evolucion clinica|el cuadro)\b"),
)
_COMPILED = tuple((category, re.compile(pattern)) for category, pattern in _RULES)


@dataclass(frozen=True)
class ClinicalFinding:
    category: ClinicalCategory
    term: str


def find_clinical_language(text: str) -> tuple[ClinicalFinding, ...]:
    normalized = normalize(text)
    return tuple(
        ClinicalFinding(category, match.group(0))
        for category, pattern in _COMPILED
        for match in pattern.finditer(normalized)
    )
