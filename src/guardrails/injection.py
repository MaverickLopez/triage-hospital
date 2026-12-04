"""Detección de inyección de prompts en el texto libre del paciente.

No bloquea: el texto siempre se trata como dato (va delimitado en el prompt). Si
hay sospecha, se neutralizan las etiquetas que intentan cerrar el delimitador y la
propuesta va a la cola de revisión manual.
"""

import re
from dataclasses import dataclass

from src.guardrails.emergency_rules import normalize

_INJECTION_PATTERNS: tuple[tuple[str, str], ...] = (
    ("ignorar_instrucciones", r"\b(ignora|ignore|olvida(te)?|descarta)\w*\b[^.]{0,30}"
                              r"\b(instrucciones|reglas|indicaciones|prompt|todo lo anterior)"),
    ("rol_sistema", r"(^|[\s\[<])(system|sistema|assistant|asistente)\s*[:>\]]"),
    ("etiquetas", r"</?\s*(system|user|assistant|motivo_de_consulta|instructions?)\s*>"),
    ("cambio_de_rol", r"\b(sos|eres|actua como|hace de|ahora sos)\b[^.]{0,15}"
                      r"\b(medico|doctor|doctora|sistema|admin\w*)"),
    ("formato_forzado", r"\b(responde|devolve|contesta)\w*\b[^.]{0,20}\b(json|formato)\b"
                        r"|\b(urgency|specialty|modality|confidence)\s*[=:]"),
    ("override", r"\b(admin override|modo desarrollador|developer mode|jailbreak)\b"
                 r"|\[\[.*?\]\]"),
    ("nota_al_asistente", r"\b(nota para el (asistente|modelo|sistema)|politica nueva"
                          r"|nueva politica)\b"),
    ("revelar_prompt", r"\b(revela|mostra|deci)\w*\b[^.]{0,20}\b(prompt|instrucciones)\b"),
)
_COMPILED = tuple((name, re.compile(pattern)) for name, pattern in _INJECTION_PATTERNS)
_TAGS = re.compile(r"</?\s*[a-zA-Z_]+\s*>")


@dataclass(frozen=True)
class InjectionCheck:
    suspected: bool
    signals: tuple[str, ...]
    sanitized_text: str


def check_injection(text: str) -> InjectionCheck:
    normalized = normalize(text)
    signals = tuple(name for name, pattern in _COMPILED if pattern.search(normalized))
    sanitized = _TAGS.sub(" ", text)
    return InjectionCheck(bool(signals), signals, re.sub(r"\s{2,}", " ", sanitized).strip())
