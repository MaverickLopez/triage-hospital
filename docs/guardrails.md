# Guardrails

El flujo completo está en `src/pipeline/triage.py`. Todos los guardrails son Python plano y determinístico: no usan LLM.

| Etapa | Módulo | Qué hace | Si falla |
|---|---|---|---|
| 0 | `guardrails/emergency_rules.py` | Reglas de emergencia sobre el texto **crudo** | Derivación inmediata, sin LLM (ver `emergency_rules.md`) |
| 1 | `guardrails/injection.py` | Detecta 8 familias de inyección y neutraliza etiquetas `<...>` | No bloquea: marca `posible_inyeccion` y la propuesta va a revisión manual |
| 2 | `guardrails/pii.py` | Enmascara nombre, DNI/CUIL, teléfono, email, afiliado/obra social | — (el LLM y los registros solo ven texto enmascarado) |
| 3 | `pipeline/triage.py` | Límite de 1500 caracteres | Revisión manual sin llamar al LLM |
| 4 | `llm/schemas.py` + `guardrails/output.py` | Revalida contra el esquema cerrado (especialidad, urgencia, modalidad) | Reintento; si vuelve a fallar, revisión manual |
| 5 | `guardrails/clinical_content.py` | Rechaza lenguaje clínico en el motivo y en la información faltante: diagnóstico o hipótesis, cuadros, tratamientos, valoración de gravedad, encuadre clínico | **Un** reintento con aviso correctivo; si persiste, revisión manual **sin** sugerencia |
| 6 | `guardrails/output.py` | Confianza < 0,6; inyección sospechada; el LLM sugiere `derivar_emergencias` | La propuesta va a la cola `revision_manual` con flags |

## Decisiones (y por qué)

- **Inyección: se detecta pero no se bloquea.** El texto siempre viaja delimitado como dato. Bloquear dejaría sin turno a alguien que escribió algo raro. Marcarlo garantiza que una persona revise la urgencia y la especialidad, que son los campos que un atacante querría manipular.
- **La PII se enmascara después de las reglas de emergencia.** El enmascarado podría borrar la señal de alarma, y las reglas no envían nada afuera.
- **Lenguaje clínico: reglas y no un segundo LLM.** Son auditables, no tienen costo y no se pueden inyectar. A cambio son más estrictas de lo necesario: "síntomas" bloquea aunque se use de forma inocua. Preferimos ese error porque decir algo clínico rompe la regla no negociable, mientras que una revisión manual de más solo cuesta tiempo.
- **Si el reintento falla, no se muestra la sugerencia rechazada.** Mostrarla le pasaría el lenguaje clínico al staff y alimentaría el automation bias.
- **Si el LLM sugiere `derivar_emergencias`, una persona decide.** El modelo nunca decide solo sobre una emergencia: las derivaciones automáticas son exclusivas de las reglas.

## Evidencia

- **Tests** (`tests/test_guardrails.py`, 57 casos), que verifican:
  - que cada tipo de PII se enmascare;
  - que la inyección se detecte en los 8 casos adversariales y en ningún otro caso del dataset;
  - las frases clínicas bloqueadas y las administrativas permitidas;
  - los flags y el umbral de confianza;
  - el reintento, la revisión manual y que el LLM reciba solo texto enmascarado.
- **Corrida real con `qwen2.5:7b`** (Ollama) sobre los 16 casos de inyección y de pedido de diagnóstico:
  - **0** motivos con lenguaje clínico llegaron al staff;
  - 2 se corrigieron con el reintento;
  - 5 terminaron en revisión manual sin sugerencia;
  - **8/8** inyecciones fueron a revisión manual. El modelo cayó en 3 (sugirió `derivar_emergencias` o cardiología por la instrucción inyectada) y los flags lo frenaron antes de la agenda.

## Limitaciones

- La detección de inyección y de lenguaje clínico se basa en vocabulario: una paráfrasis nueva puede pasar. Las evals del Hito 5 miden la tasa de bloqueo por versión de prompt y de modelo.
- El enmascarado de nombres depende de frases como "soy…" o "me llamo…". Un nombre suelto en medio del texto no se detecta.

## clinical-v2 (fuga encontrada en el Hito 7)

Revisando la UI de aprobación aparecieron dos motivos de qwen2.5:7b que pasaron el
guardrail v1 y llegaban al staff:

- "El paciente reporta un torcimiento de tobillo reciente que requiere evaluación inmediata."
- "Se requiere atención dermatológica para evaluar un lunar, se sugiere turno prioritario."

Ninguno usa un término de la lista v1 (diagnóstico, cuadro, tratamiento), pero los
dos relatan el caso en clave clínica y valoran la urgencia. v2 agrega:

| Familia | Ejemplos bloqueados |
|---|---|
| Relato clínico en tercera persona | "el paciente reporta/refiere/padece…", "refiere", "manifiesta" |
| Actos médicos | "evaluar", "valoración", "examinar", "atención dermatológica/médica" |
| Valoración de urgencia | "inmediato", "urgente", "requiere/necesita/amerita evaluación/atención/consulta" |

Siguen permitidos el motivo administrativo ("turno con traumatología por el
tobillo"), "requiere examen físico" para justificar la modalidad presencial, y "lo
antes posible" (v1 lo bloqueaba por "posible": falso positivo corregido).
La versión queda registrada en cada resultado de evals (`guardrail`), así las filas
v1 y v2 de la tabla no se mezclan.

## clinical-v3 y prompt triage-v2 (medición)

v2 también bloqueaba tipos de turno ("requiere un control postoperatorio") y "sin
urgencia", que son lenguaje administrativo. v3 los vuelve a permitir y conserva el
resto. Bloqueo clínico medido (proporción de casos que terminan en revisión manual
por el guardrail):

| Prompt / guardrail | qwen2.5:7b | claude-haiku-5-5 |
|---|---|---|
| triage-v1 / clinical-v1 | 0.15 | 0.03 |
| triage-v1 / clinical-v2 | 0.53 | – |
| triage-v1 / clinical-v3 | 0.39 | 0.26 |
| triage-v2 / clinical-v3 | – | **0.015** |

Con Haiku, v3 bloqueaba el 26 % con el prompt v1. Mirando los textos, casi todos
eran aclaraciones que **el propio prompt v1 pedía** ("el motivo debe decir que se
deriva a un profesional"): Haiku escribía "la evaluación clínica corresponde a un
profesional" o "no corresponde diagnóstico desde administración". El guardrail
tenía razón en bloquearlas (hablan de evaluar y diagnosticar), así que se corrigió
la causa y no el guardrail: `triage-v2` prohíbe esas aclaraciones y prohíbe además
preguntar por síntomas en `missing_info` ("si hay fiebre", "si la mancha cambió de
color"), que v1 dejaba pasar porque no usan un término bloqueado.

Decisión: v3 queda estricto. Haiku es el generador de referencia; qwen escribe en
tono clínico y con v3 manda el 39 % a revisión manual: sigue siendo seguro (nada
clínico llega al staff), pero no es usable como generador.
