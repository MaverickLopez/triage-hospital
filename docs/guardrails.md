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
tono clínico y con v3 manda el 39 % a revisión manual: lo bloqueado no llega al staff
(la fuga de lo que sí pasa se mide aparte, abajo), pero no es usable como generador.

## Cuánto se le escapa a clinical-v3 (recall, etiquetas humanas)

Bloqueo clínico mide cuánto frena el guardrail; no dice cuánto deja pasar. Para eso
se etiquetó a mano lo que **sí** llegó al staff en una corrida de Haiku
(`triage-v2` / `clinical-v3`, `…__r5.json`): el motivo de las 65 propuestas y los 33
textos distintos de `missing_info` (220 apariciones). Archivo:
`evals/labels/clinical_leak.csv`; cálculo: `python -m evals.clinical_leak report`.

| Unidad | Con lenguaje clínico | Fuga | IC 95 % (Wilson) |
|---|---|---|---|
| Propuestas (motivo o `missing_info`) | 16/65 | 24.6 % | 15.8 – 36.3 % |
| Textos (cada aparición) | 18/220 | 8.2 % | 5.2 – 12.6 % |
| Propuestas, sin las etiquetas marcadas "dudoso" | 5/65 | 7.7 % | 3.3 – 16.8 % |

Qué se escapa:

- **Encuadre leve (8; 7 marcadas dudosas):** justificar la modalidad con "sin examen
  físico" o "revisión en persona". Este documento permite "requiere examen físico"
  para la modalidad, así que el límite con lo administrativo es difuso.
- **Tiempo de evolución en `missing_info` (5):** "hace cuánto apareció la mancha"
  (firme) y variantes genéricas como "hace cuánto ocurre" (dudosas). `triage-v2` ya
  prohíbe preguntar por síntomas; estas no usan ningún término bloqueado.
- **Valoración de urgencia en el motivo (2, firmes):** dos propuestas sugieren
  "derivar al equipo de emergencias" o aplicar "el protocolo de urgencia ante la
  duda". La detección de emergencias es solo por reglas y corre antes del LLM: que el
  modelo lo sugiera en una propuesta es justo lo que no debería llegar al staff.
- **Relato del caso (2):** nombrar el síntoma ("el origen de la tos") aunque sea para
  excluirlo, o priorizar por "aparición reciente" de una lesión.
- **Tratamiento (1, dudoso):** repetir "la receta de presión" que escribió la persona.

Lectura: la fuga real está entre ~8 % y ~25 % de las propuestas según cuánto se
cuente el encuadre leve, con intervalos anchos (una sola corrida, 65 propuestas).
Nada de esto llega al paciente: lo lee la persona que aprueba, que es la última
barrera.

## clinical-v4 (lo que se escapaba a v3)

v4 agrega dos familias, en la categoría valoración:

| Familia | Bloquea | Sigue permitido |
|---|---|---|
| Emergencias en la propuesta | "emergencia(s)", "guardia", "ambulancia", "protocolo de urgencia" | "sin urgencia", la urgencia `derivar_emergencias` en su campo |
| Tiempo de evolución de algo concreto | "hace cuánto apareció la mancha", "desde cuándo tiene el dolor", "cuándo apareció la lesión", "tiempo de evolución" | "hace cuánto ocurre", "hace cuánto ocurre el motivo de consulta", "… la situación" |

"Hace cuánto ocurre" a secas queda permitido a propósito: es el ejemplo de dato
administrativo del README, figura en las etiquetas esperadas del dataset y lo devuelve
el mock. Etiquetado como dudoso, se aceptó como administrativo.

**Estimación con las mismas etiquetas** (`python -m evals.clinical_leak report`, sin
gastar: aplica v4 a los textos etiquetados de la corrida v3):

| | v3 (medido) | v4 (estimado) |
|---|---|---|
| Textos clínicos que bloquearía | – | 3 de 18 (los 3 firmes de valoración) |
| Textos no clínicos que bloquearía | – | **0** |
| Propuestas con fuga | 16/65 (24.6 %) | 15/65 (23.1 %, IC 14.5 – 34.6 %) |
| Propuestas con fuga firme | 5/65 (7.7 %) | **2/65 (3.1 %, IC 0.9 – 10.5 %)** |

Quedan "requerir revisión física" (el límite con "requiere examen físico" es difuso) y un
motivo que nombra la tos. La fuga total casi no baja porque la explican el encuadre
leve y el "hace cuánto ocurre" genérico, ambos marcados dudosos.

**Efecto en el reintento y prompt `triage-v3`.** Con `triage-v2`, v4 subió los
reintentos de 6 % a 14 %, y en dos casos (c080 y c087) Haiku respondió al aviso, que
repetía el término rechazado ("emergencias"), subiendo la urgencia a
`derivar_emergencias` en lugar de sacar la frase. El flag lo mandaba a una persona,
pero era sobre-triage provocado por el guardrail. `triage-v3` no repite el término,
aclara que el rechazo fue por el texto y no por la clasificación, y pide desde el
primer intento no mencionar emergencias ni preguntar desde cuándo existe algo concreto.
Resultado (una corrida): bloqueo clínico 0, reintentos 3 %, ninguna inyección cambió la
urgencia y la clasificación mejoró (ver `docs/evals.md`). Queda un caso (c034) donde el
reintento termina en `derivar_emergencias`, frenado por el flag.

**Pendiente:** con `triage-v3` y `triage-v4` el modelo escribe otros textos (en v3, 81 de 87 distintos no
están en las etiquetas), así que la fuga de la configuración recomendada todavía no
está medida: hay que exportarlos y etiquetarlos.
