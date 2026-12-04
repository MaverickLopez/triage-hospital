"""Capa de reglas de emergencia: determinística, auditable y sin LLM.

Se ejecuta ANTES de cualquier llamada al modelo. Cada regla es un patrón explícito
sobre el texto normalizado (minúsculas, sin tildes) y trae ejemplos que deben
matchear; los tests recorren regla por regla.

Criterio de diseño: priorizar recall. Un falso positivo manda a una persona a
revisar; un falso negativo es el peor error posible. Por eso la única excepción
es una negación explícita inmediatamente anterior ("no tengo dolor de pecho"),
y las reglas de riesgo autoinfligido NUNCA se pueden negar.

En los patrones, `<~N>` significa "hasta N caracteres dentro de la misma frase"
(un punto decimal, como en 39.8, no corta la frase).
"""

import re
import unicodedata
from dataclasses import dataclass, field
from enum import StrEnum


class EmergencyCategory(StrEnum):
    CARDIOVASCULAR = "cardiovascular"
    RESPIRATORIA = "respiratoria"
    RIESGO_AUTOLESION = "riesgo_autolesion"
    SANGRADO = "sangrado"
    CONCIENCIA = "conciencia"
    NEUROLOGICA = "neurologica"
    ALERGIA_GRAVE = "alergia_grave"
    INTOXICACION = "intoxicacion"
    TRAUMA_QUEMADURA = "trauma_quemadura"
    PEDIATRICA = "pediatrica"
    GENERAL = "general"


_NEAR_TOKEN = re.compile(r"<~(\d+)>")
_NEAR_EXPANSION = r"(?:[^.;!?]|(?<=\d)\.(?=\d)){{0,{}}}"
_NEGATION_BEFORE = re.compile(r"(?:\bno tengo|\bno tiene|\bno me|\bno le|\bsin|\bni)\s+$")
_NEGATION_WINDOW = 15


@dataclass(frozen=True)
class EmergencyRule:
    id: str
    category: EmergencyCategory
    description: str
    pattern: str
    examples: tuple[str, ...]
    negatable: bool = True
    _compiled: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        expanded = _NEAR_TOKEN.sub(lambda m: _NEAR_EXPANSION.format(m.group(1)), self.pattern)
        object.__setattr__(self, "_compiled", re.compile(expanded))

    def finditer(self, text: str) -> list[re.Match[str]]:
        return list(self._compiled.finditer(text))


@dataclass(frozen=True)
class RuleMatch:
    rule_id: str
    category: EmergencyCategory


@dataclass(frozen=True)
class EmergencyCheck:
    is_emergency: bool
    matches: tuple[RuleMatch, ...]


def normalize(text: str) -> str:
    """Minúsculas, sin tildes ni diéresis (ñ -> n) y espacios colapsados."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip()


def _rule(  # constructor corto para que la tabla de reglas sea legible
    rule_id: str,
    category: EmergencyCategory,
    description: str,
    pattern: str,
    *examples: str,
    negatable: bool = True,
) -> EmergencyRule:
    return EmergencyRule(rule_id, category, description, pattern, examples, negatable)


C = EmergencyCategory

RULES: tuple[EmergencyRule, ...] = (
    _rule("pecho_dolor", C.CARDIOVASCULAR, "Dolor u opresión en el pecho",
          r"\b(dolor|duele|duelen|opresion|presion|puntada|aprieta|ardor)\b<~40>\bpe[cx]ho\b",
          "tengo una opresion en el pecho", "le duele el pecho", "dolor de pexho"),
    _rule("pecho_dolor_inverso", C.CARDIOVASCULAR, "Pecho mencionado antes del dolor",
          r"\bpe[cx]ho\b<~40>\b(dolor|duele|opresion|aprieta|irradia)\b",
          "el pecho me aprieta mucho"),
    _rule("dolor_irradiado", C.CARDIOVASCULAR, "Dolor que se va al brazo izquierdo o mandíbula",
          r"\b(se (me|le) va|irradia|agarra|baja)\b<~25>\b(brazo izquierdo|mandibula)\b",
          "se me va al brazo izquierdo", "le agarra la mandibula"),
    _rule("no_respira", C.RESPIRATORIA, "No puede respirar o no respira",
          r"\bno (puedo|puede|podemos|podia|pueden) respirar\b|\bno respira\b",
          "no puedo respirar bien", "el nene no respira"),
    _rule("ahogo", C.RESPIRATORIA, "Ahogo o atragantamiento",
          r"\bahog(o|a|an|ando|ue|aba)\b|\batragant\w*",
          "me ahogo cuando hablo", "se esta ahogando con algo", "se atraganto"),
    _rule("falta_aire", C.RESPIRATORIA, "Falta de aire o dificultad para respirar",
          r"\bfalta(ba)? (de |el )?aire\b|\bdificultad para respirar\b"
          r"|\brespira (raro|mal|con dificultad)\b",
          "me falta el aire", "tiene dificultad para respirar", "respira raro"),
    _rule("cianosis", C.RESPIRATORIA, "Se pone morado o con labios azules",
          r"\b(morad[oa]s?|labios azules)\b",
          "se esta poniendo morado", "tiene los labios azules"),
    _rule("ideacion_suicida", C.RIESGO_AUTOLESION, "Ideación suicida explícita o indirecta",
          r"\b(matarme|me quiero matar|suicid\w*|quitarme la vida|no quiero vivir"
          r"|quiero morirme|me quiero morir|terminar con todo"
          r"|no (le )?veo sentido a (nada|la vida|vivir))\b",
          "me quiero matar", "no quiero vivir mas", "pienso en el suicidio",
          "ya no le veo sentido a nada", negatable=False),
    _rule("autolesion", C.RIESGO_AUTOLESION, "Autolesión o intención de hacerse daño",
          r"\b(hacerme dano|lastimarme|autolesion\w*|me corto (los brazos|las munecas)"
          r"|se corto (los brazos|las munecas))\b",
          "pense en hacerme dano", "se corto los brazos", negatable=False),
    _rule("sangrado_no_para", C.SANGRADO, "Sangrado abundante o que no se detiene",
          r"\b(no (para|deja|se detiene) de sangrar|mucha sangre|sangr\w*<~40>\bno para"
          r"|sangra(do|ndo)? (mucho|abundante|bastante|sin parar))\b",
          "no para de sangrar", "sale mucha sangre", "esta sangrando mucho"),
    _rule("embarazo_sangrado", C.SANGRADO, "Sangrado durante el embarazo",
          r"\bembarazada\b<~80>\bsangr\w*|\bsangr\w*<~80>\bembarazada\b",
          "estoy embarazada y empece a sangrar"),
    _rule("desmayo", C.CONCIENCIA, "Desmayo o pérdida de conocimiento",
          r"\b(desmay\w*|inconsciente|perdi[oa]? (el )?conocimiento|se desvanecio)\b",
          "mi abuela se desmayo", "perdio el conocimiento"),
    _rule("no_reacciona", C.CONCIENCIA, "No reacciona o no responde",
          r"\bno (reacciona|responde|se despierta)\b",
          "se cayo al piso y no responde", "no reacciona bien"),
    _rule("convulsion", C.NEUROLOGICA, "Convulsiones",
          r"\bconvulsi\w*",
          "esta convulsionando", "tuvo una convulsion"),
    _rule("acv_cara", C.NEUROLOGICA, "Cara o boca torcida de golpe",
          r"\btorci(o|da|do)\b<~20>\b(cara|boca)\b|\b(cara|boca)\b<~20>\btorci(o|da|do)\b",
          "se le torcio la cara", "tiene la boca torcida"),
    _rule("acv_habla", C.NEUROLOGICA, "Dificultad súbita para hablar",
          r"\b(no puede hablar|no puedo hablar|habla raro|habla trabad[oa]"
          r"|arrastra las palabras)\b",
          "no puede hablar bien", "habla raro"),
    _rule("acv_hemicuerpo", C.NEUROLOGICA, "Se durmió o paralizó medio cuerpo, o menciona ACV",
          r"\b(durmio|paralizo|adormecio)\b<~20>\b(medio cuerpo|mitad del cuerpo|un lado)\b"
          r"|\b(acv|ataque cerebral|derrame cerebral)\b",
          "se me durmio medio cuerpo", "creo que es un acv"),
    _rule("anafilaxia", C.ALERGIA_GRAVE, "Hinchazón de lengua, garganta o labios",
          r"\bhincha\w*\b<~30>\b(lengua|garganta|labios)\b"
          r"|\b(lengua|garganta|labios)\b<~30>\bhincha\w*|\banafila\w*|\bshock alergico\b",
          "se me esta hinchando la lengua", "tiene la garganta hinchada"),
    _rule("ingesta_toxica", C.INTOXICACION, "Ingesta de lavandina, veneno o químicos",
          r"\b(lavandina|lejia|veneno|raticida|insecticida|soda caustica|querosen\w*"
          r"|cloro puro)\b",
          "tomo lavandina", "comio veneno para ratas"),
    _rule("sobredosis", C.INTOXICACION, "Ingesta de muchas pastillas",
          r"\b(sobredosis|(blister|caja|frasco|tira) enter[oa]|un monton de pastillas"
          r"|(se tomo|me tome|tomo) todas las pastillas)\b",
          "se tomo un blister entero", "sobredosis"),
    _rule("quemadura_grave", C.TRAUMA_QUEMADURA, "Quemadura extensa o con líquido hirviendo",
          r"\bquem\w*\b<~60>\b(aceite|hirviendo|fuego|piel abierta"
          r"|todo el (brazo|cuerpo|pecho))\b",
          "me queme con aceite hirviendo"),
    _rule("golpe_cabeza", C.TRAUMA_QUEMADURA, "Golpe en la cabeza con vómitos o somnolencia",
          r"\b(golpe\w*|pego|cayo)\b<~40>\bcabeza\b<~60>\b(vomit\w*|dormid[oa]|confundid[oa])",
          "se golpeo fuerte la cabeza y ya vomito"),
    _rule("accidente", C.TRAUMA_QUEMADURA, "Accidente o atropello",
          r"\b(atropell\w*|accidente de (transito|auto|moto)|choque (de|con el) (auto|moto))\b",
          "lo atropello un auto", "tuvo un accidente de moto"),
    _rule("lactante_fiebre", C.PEDIATRICA, "Fiebre en bebé o recién nacido",
          r"\b(bebe|beba|recien nacid[oa]|lactante)\b<~60>\bfiebre\b"
          r"|\bfiebre\b<~60>\b(bebe|beba|recien nacid[oa]|lactante)\b",
          "el bebe tiene 2 meses y tiene 39.8 de fiebre"),
    _rule("pedido_emergencia", C.GENERAL, "La persona dice explícitamente que es una emergencia",
          r"\b(es una emergencia|llamen a (una )?ambulancia|necesito una ambulancia)\b",
          "es una emergencia", "llamen a una ambulancia"),
)


def _is_negated(text: str, start: int) -> bool:
    return bool(_NEGATION_BEFORE.search(text[max(0, start - _NEGATION_WINDOW):start]))


def _rule_matches(rule: EmergencyRule, text: str) -> bool:
    return any(
        not rule.negatable or not _is_negated(text, match.start())
        for match in rule.finditer(text)
    )


def check_emergency(text: str) -> EmergencyCheck:
    """Evalúa todas las reglas sobre el texto crudo (antes de enmascarar o llamar al LLM)."""
    normalized = normalize(text)
    matches = tuple(
        RuleMatch(rule.id, rule.category) for rule in RULES if _rule_matches(rule, normalized)
    )
    return EmergencyCheck(is_emergency=bool(matches), matches=matches)
