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

# v2: agregó relato clínico en tercera persona, actos médicos y valoración de
# urgencia, pero también tipos de turno ("requiere control"): bloqueó el 53 % en qwen.
# v3: lo mismo sin los tipos de turno ni "sin urgencia". Ver docs/guardrails.md.
# v4: agrega lo que se le escapaba a v3 según etiquetas humanas (evals/labels): el
# tiempo de evolución de un síntoma o lesión concretos ("hace cuánto apareció la
# mancha") y las menciones de emergencia dentro de una propuesta. "Hace cuánto
# ocurre" a secas sigue permitido: es el dato administrativo de ejemplo del README.
GUARDRAIL_VERSION = "clinical-v4"

# Sustantivos administrativos que pueden seguir a "hace cuánto…" sin nombrar un síntoma.
_ADMIN_NOUNS = r"motivo|consulta|situacion|problema|pedido|solicitud|turno|tramite"


class ClinicalCategory(StrEnum):
    DIAGNOSTICO = "diagnostico"
    CUADRO = "cuadro_clinico"
    TRATAMIENTO = "tratamiento"
    VALORACION = "valoracion_de_gravedad"
    ENCUADRE_CLINICO = "encuadre_clinico"


_RULES: tuple[tuple[ClinicalCategory, str], ...] = (
    (ClinicalCategory.DIAGNOSTICO,
     r"\b(diagnos\w*|(?<!antes )posibles?|probables?|probablemente|sospecha\w*|compatible con"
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
     r"|complicaci\w*|riesgo\w*|peligros\w*|benign\w*|maligno\w*|normal que"
     # Valorar la urgencia clínica ("requiere evaluación inmediata") no es tarea del
     # sistema: la urgencia administrativa va en su campo, sin justificarla clínicamente.
     # No se bloquean tipos de turno ("requiere un control postoperatorio", "revisión
     # dermatológica") ni "sin urgencia": son lenguaje administrativo (medido en evals).
     r"|inmediat\w*|urgente\w*"
     r"|(requiere|necesita|amerita|precisa)( ser)? (una |un )?(evaluacion|valoracion"
     r"|evaluad\w*|atendid\w*|vist[oa]))\b"),
    (ClinicalCategory.VALORACION,
     # v4. Que la persona necesita emergencias lo deciden las reglas antes del LLM, o
     # quien aprueba: una propuesta de turno no lo sugiere ni lo descarta.
     r"\b(emergencias?|guardia|ambulancia|protocolo de urgencia"
     # v4. Tiempo de evolución de algo concreto: "hace cuánto (tiempo) apareció la
     # mancha", "desde cuándo tiene el dolor". No: "hace cuánto ocurre (el motivo)".
     rf"|(hace cuanto|desde cuando)( tiempo)?( \w+){{0,2}} (el|la|los|las|ese|esa|esos|esas)"
     rf" (?!(?:{_ADMIN_NOUNS})\b)\w+"
     r"|tiempo de evolucion|cuando (aparecio|empezo|comenzo|surgio))\b"),
    (ClinicalCategory.ENCUADRE_CLINICO,
     r"\b(presenta|sintoma\w*|sintomatologia|signos?|evolucion clinica|el cuadro"
     # Relato clínico en tercera persona y actos médicos sobre el paciente.
     r"|(paciente|persona|usuari[oa]) (reporta|refiere|manifiesta|describe|relata"
     r"|padece|sufre|cursa)|refiere|manifiesta|padece|sufre"
     r"|evaluar\w*|evaluacion|valorar|valoracion|examinar|explorar|atencion medica)\b"),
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
