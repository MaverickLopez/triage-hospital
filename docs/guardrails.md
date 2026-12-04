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
