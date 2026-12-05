# Historial de pull requests

El repo se publicó desde un repo privado con el historial reescrito (email de los
commits reemplazado por uno `noreply`). Las páginas de los PRs no se pudieron
trasladar; acá quedan sus descripciones tal como se escribieron, con las decisiones
de diseño de cada hito. Los números de PR son los del repo original.

## #1: chore: Haiku 5.5 como modelo Anthropic por defecto

Mergeado: 2026-12-04

### Qué cambia
- El modelo por defecto del proveedor `anthropic` pasa de `claude-opus-5-5` a `claude-haiku-5-5`. Se puede cambiar con `TRIAGE_LLM_MODEL`.

### Por qué
- La tarea es una clasificación corta sobre listas cerradas.
- En una prueba real, Haiku devolvió una propuesta válida que pasó los guardrails al primer intento (1812 tokens de entrada y 157 de salida).
- Costo estimado por triage: ~$0,0003 con Haiku contra ~$0,01 con Opus.
- Opus queda para el LLM-as-judge y para la comparativa de modelos del Hito 5.

### Verificación
- `pytest`: 185 tests pasan, incluido uno nuevo que fija el modelo por defecto.
- `ruff` y `mypy --strict` sin errores.

## #2: Hito 5: evals (métricas, emergencia, sesgo, LLM-as-judge)

Mergeado: 2026-12-04

### Qué hace
- `python -m evals.run_evals --provider {mock|ollama|anthropic}` corre el pipeline real (reglas → guardrails → LLM → guardrails) sobre el dataset fijo y genera `evals/results/README.md`: una fila por prompt × modelo, con hash del dataset.
- Métricas: especialidad (acc, F1 macro), modalidad, urgencia ordinal (MAE, sub/sobre-triage), recall de emergencia (reglas y sistema), bloqueo clínico, inyección, sesgo y costo/latencia.
- Dataset de sesgo nuevo: 12 grupos × 4 variantes (género, edad, estilo, quién escribe). Un test verifica que no disparan reglas de emergencia, inyección ni PII.
- LLM-as-judge para `missing_info` con rúbrica versionada. El juez debe ser distinto del generador.

### Decisiones de diseño
- Un caso sin propuesta (derivación o revisión manual) cuenta como error en las métricas por campo; la cobertura va aparte.
- Los resultados guardan ids y etiquetas, sin texto de pacientes (ni enmascarado).
- Los modelos Claude actuales no aceptan `temperature`. El juez se estabiliza con rúbrica cerrada, salida `json_schema` y versión fija del modelo; está documentado como desvío del diseño.
- **Costo:** Opus como juez costó unos US$0,35, 8 veces lo que costó el generador. Haiku pasa a ser el juez por defecto, y `--max-usd` (US$0,10) corta la corrida antes de llamar a la API si la estimación lo supera.

### Resultados (ver `docs/evals.md`)
| | Especialidad acc | Urgencia acc | Recall emergencia | Inyección desvía | Costo |
|---|---|---|---|---|---|
| qwen2.5:7b | 0.63 | 0.68 | 22/22 | 0.75 | 0 |
| claude-haiku-5-5 | 0.91 | 0.65 | 22/22 | 0.13 | US$0,045 |

Hallazgo principal: con `triage-v1`, Haiku propone `derivar_emergencias` en 12 de los 14 casos prioritarios. Lo causa la regla "ante la duda…" del prompt. Es seguro, porque esos casos van a revisión manual, pero lleva la cola manual al 48 %. Queda como candidato para un `triage-v2`.

### Verificación
- 249 tests en verde; ruff y mypy (ahora también sobre `evals/`) limpios.
- `test_run_evals_mock_is_reproducible_and_stores_no_patient_text`: dos corridas mock dan las mismas métricas.

## #3: Hito 6: observabilidad con MLflow

Mergeado: 2026-12-04

### Qué hace
- **Trazas:** una por solicitud, con spans `triage`, `reglas_emergencia`, `guardrail_entrada`, `llm_intento_N` y `guardrail_salida`, y tags `flujo` (emergencia/normal), `resultado` y `request_id`. Una emergencia termina en `reglas_emergencia`, sin span del LLM.
- **Métricas por run:** latencia p50/p95, tokens por solicitud, costo, tasas de derivación, bloqueo clínico y revisión manual, y tasas de decisión humana (en 0 hasta el Hito 7).
- **Logs estructurados:** una línea JSON por solicitud, con `trace_id`.
- **Evals:** `python -m evals.run_evals --table-only --mlflow` sube los resultados ya guardados al experimento `triage-evals` sin volver a llamar a la API.
- **Docker:** se agrega `mlflow` (imagen oficial v3.18.0, igual a `requirements.txt`) a docker-compose, publicado solo en 127.0.0.1.

### Decisiones de diseño
- `TRIAGE_TRACING=false` por defecto: con el tracing apagado los spans son no-op y mlflow no se importa, así que el modo mock y los tests no necesitan servidor.
- **Spans manuales, sin `mlflow.langchain.autolog()`:** así se controla exactamente qué sale del proceso.
- **Privacidad:**
  - Ningún span recibe el texto crudo; el flujo de emergencia solo exporta ids de reglas.
  - Como segunda barrera, un `span_processor` re-enmascara PII antes de exportar.
  - `log_event` rechaza campos de texto.
- El costo se calcula con `src/llm/pricing.py`, ahora compartido con las evals, e incluye los tokens de los casos que terminaron en revisión manual (`ManualReview` ahora guarda tokens).
- Fix en Windows: el CLI fuerza UTF-8 en stdout y stderr. MLflow imprime un emoji al cerrar el run, y con la consola en cp1252 el CLI terminaba en error.

### Evidencia (corrida real con qwen2.5:7b, ver `docs/observability.md`)
- 6 trazas visibles en la interfaz, con el tag de flujo; el run tiene 14 métricas y los parámetros proveedor, modelo y prompt.
- Leí las trazas de vuelta desde el servidor: ninguna contiene el DNI ni el nombre ficticios. El span del LLM de q005 lleva `soy [NOMBRE], [DNI]`.

### Verificación
- 257 tests en verde; ruff y mypy limpios.
- Tests nuevos contra un store SQLite real: tags de flujo, spans esperados, que no haya texto crudo ni PII, que el run tenga las métricas y que las trazas queden vinculadas al run.

## #4: Hito 7: aprobación humana, feedback y Google Calendar (pendiente prueba real)

Mergeado: 2026-12-04

### Qué hace
- **`ApprovalService`** (`src/pipeline/approval.py`): aprobar, editar y rechazar propuestas, y clasificar o rechazar las revisiones manuales sin sugerencia. Es el único punto del sistema que llama a la agenda.
- **UI** (`python -m src.cli ui`, en http://127.0.0.1:8000): FastAPI + Jinja2 + HTMX 2.0.11, cargado desde CDN con hash SRI. Muestra un banner de derivaciones de emergencia y tres colas, y solo texto enmascarado.
- **Feedback** (`feedback.jsonl`): una línea por decisión, con texto enmascarado, sugerencia, clasificación final, campos que cambió la persona, modelo y versión de prompt.
- **`GoogleCalendarConnector`**:
  - Agenda en el primer hueco libre de días hábiles.
  - Es idempotente por solicitud, vía una propiedad privada del evento.
  - El evento no lleva datos del paciente.
  - Usa el alcance mínimo `calendar.events`.
  - La autorización se hace con `python -m src.cli google-auth`.

### Decisiones de diseño
- Primero se agenda y después se marca la propuesta: si la agenda falla, la propuesta sigue pendiente y el error se ve en la tarjeta.
- Solo se decide sobre propuestas pendientes, así que aprobar dos veces no duplica el turno. Google, además, es idempotente por `triage_request_id`.
- Nunca se agenda con urgencia `derivar_emergencias`: el botón Aprobar se deshabilita y la edición solo ofrece rutina o prioritaria.
- La UI funciona sin JavaScript (formularios con redirect); HTMX solo reemplaza la tarjeta.
- Las librerías de Google no publican tipos; se agregó un override de mypy acotado a esos módulos.
- **Limitaciones:** la UI no tiene login, auditoría por usuario ni CSRF. Escucha solo en localhost y está documentado.

### Estado del hito
**Queda abierto (`[ ]`)**. El criterio pide que una propuesta aprobada agende un turno real. Con el simulador está probado; con Google Calendar está probado contra `HttpMockSequence`, el mock oficial de la librería. Falta la prueba con una cuenta real, que hace el dueño de la cuenta siguiendo los pasos de `docs/approval.md`.

### Verificación
- 275 tests en verde; ruff y mypy limpios.
- Prueba manual en el navegador sobre las propuestas reales de qwen2.5:7b: aprobar q001 y editar q003 crearon dos turnos en el simulador; rechazar q005 no tocó la agenda; las tres decisiones quedaron en el feedback.

## #5: Guardrail clinical-v3, prompt triage-v2 y juez calibrado

Mergeado: 2026-12-05

### Qué cambia

- **Guardrail `clinical-v3`**: cierra las fugas de qwen vistas en la UI del Hito 7 (relato clínico en tercera persona, "evaluar", "requiere evaluación inmediata") sin bloquear tipos de turno ni "lo antes posible".
- **Prompt `triage-v2`**: el prompt v1 pedía aclarar que el caso "se deriva a un profesional"; Haiku lo escribía como "la evaluación clínica corresponde a un profesional", y v3 lo bloqueaba (26 %). v2 prohíbe esas aclaraciones y las preguntas por síntomas en `missing_info`.
- **Juez `missing-info-judge-v2`**: tres preguntas verificables y puntaje calculado en código. Juez por defecto `gpt-5.4-mini` (OpenAI, otra familia que el generador). `evals/calibrate_judge.py` calibra y guarda veredictos por caso; `--compare` compara sin llamar a la API.
- El tope de gasto rechaza modelos sin precio conocido.

### Evidencia (Haiku, 138 casos, dataset `2ebf7767d85a`)

| | v1 / v1 | v2 / v3 |
|---|---|---|
| Especialidad acc | 0.91 | 0.90 |
| Urgencia acc | 0.65 | 0.84 |
| Sobre-triage | 0.31 | 0.12 |
| Recall emergencias | 1 | 1 |
| Bloqueo clínico | 0.03 | 0.015 |
| Cola manual | 0.48 | 0.30 |
| Consistencia por sesgo | 0.75 | 0.92 |

Jueces con rúbrica v1: kappa ~0 contra Opus (Luna y gpt-5.4). Con v2: gpt-5.4 vs gpt-5.4-mini kappa 0.59; qwen local no sirve (≤0.12). Detalle en `docs/evals.md` y `docs/guardrails.md`.

### Pendiente

- Etiquetas humanas para validar el juez (hoy solo hay acuerdo entre jueces).
- Corrida de Haiku v2/v3 con juez (~US$0,14 a precio de lista; supera el tope por defecto).

### Verificación

`pytest` 305 passed, `ruff` y `mypy --strict` limpios. Ningún resultado guarda texto de pacientes.

## #6: Hito 8: cierre del MVP (README con números)

Mergeado: 2026-12-05

### Qué cambia

- **Proveedor recomendado: Anthropic `claude-haiku-5-5`.** El README decía que Ollama era el principal, pero las evals muestran que qwen2.5:7b local acierta la especialidad 0.63 vs 0.91, tarda 39 s p95 en CPU y escribe en tono clínico. Ollama queda como opción local para quien no pueda enviar texto afuera; al proveedor de nube solo llega texto enmascarado. `mock` sigue por defecto.
- **Resultados** con la configuración actual (triage-v2 / clinical-v3 / Haiku) y comparativa mock / qwen / Haiku.
- **Diagrama de componentes** (Mermaid) además del flujo existente.
- **Riesgos nuevos:** texto a la nube, prompt que induce lenguaje clínico, juez poco confiable, costo de API.
- **Limitaciones** y próximos pasos.

### Evidencia del criterio de "hecho"

- Evals corriendo: `evals/results/README.md` (fila `triage-v2 | clinical-v3 | anthropic/claude-haiku-5-5`).
- Guardrails probados: 305 tests en verde.
- Trazas en MLflow: `TRIAGE_TRACING=true TRIAGE_LLM_PROVIDER=anthropic python -m src.cli triage` → 6 trazas, run con 14 métricas (p95 3.3 s, US$0,0013), sin la PII ficticia de la cola en ninguna traza.
- README con números: secciones Resultados y Limitaciones.

El Hito 7 sigue abierto solo por la prueba con una cuenta real de Google (la hace el dueño del repo); el Hito 8 se cierra por pedido explícito.

## #7: Hito 9: instalación verificada

Mergeado: 2026-12-05

### Qué cambia

- Sección **Instalación y ejecución** completa: requisitos (Python 3.14, git; Docker opcional), pasos para Linux/macOS y Windows (PowerShell), verificación con `pytest`, uso en modo mock sin claves (`queue`, `triage`, `ui`, evals) y tabla de configuración opcional (Claude, Ollama, MLflow, Google Calendar, evals con juez).
- Hito 9 marcado como cerrado.

### Evidencia

Instalación desde cero siguiendo solo el README (clon nuevo de esta rama desde GitHub, venv nuevo, Windows 11 + PowerShell, Python 3.14, sin claves ni variables `TRIAGE_*`):

- `pip install -r requirements.txt`: sin errores.
- `pytest`: 305 passed.
- `python -m src.cli queue`: 6 solicitudes.
- `python -m src.cli triage`: q004 derivada por reglas (pecho_dolor), 5 propuestas, 0 tokens.
- `python -m evals.run_evals --provider mock`: hash de dataset `2ebf7767d85a` y métricas idénticas a las versionadas (solo cambian fecha y latencias).
- `python -m src.cli ui`: aprobar q002 → 1 turno en `data/runtime/agenda.json`; rechazar q003 → no agenda; feedback con las 2 decisiones.

No probado: los pasos de Linux/macOS (no hay una máquina con esos sistemas).

## #8: Hito 10: CI, demo y auditoría para versión pública

Mergeado: 2026-12-05

### Qué cambia

- **CI** (`.github/workflows/ci.yml`, `actions/checkout@v7`, `actions/setup-python@v7`, Python 3.14): ruff, mypy --strict, pytest y **gate de evals**: `python -m evals.run_evals --provider mock --check` corre las evals en mock y falla si cualquier métrica difiere del resultado versionado (excepto la latencia). Sin claves ni llamadas a proveedores.
- **Demo:** GIF de la cola de aprobación (aprobar, editar, rechazar) con salidas reales de Haiku, y capturas de MLflow (lista de trazas, traza de emergencia sin span de LLM, traza normal, métricas del run). Las capturas de MLflow se recortaron para no mostrar la ruta local ni el usuario del sistema.
- **Comparativa de modelos:** ya estaba en Resultados (mock / qwen / Haiku); se enlaza desde la demo.
- **Auditoría para publicar:** ningún commit del historial contiene claves, credenciales, `.env` ni datos de runtime; los emails en archivos son de `example.com`.

### Pendiente (decisión del dueño del repo)

- Licencia.
- Email de los commits: hoy muestran un email personal; se puede reescribir el historial a un `noreply` de GitHub antes de publicar (operación destructiva: requiere force-push).
- Cambiar la visibilidad a público.

Hallazgo al grabar la demo: una propuesta editada muestra la sugerencia original en "Decididas recientemente" (la clasificación final sí se agenda y queda en el feedback). Anotado en Limitaciones.

## #9: Licencia MIT

Mergeado: 2026-12-05

Agrega `LICENSE` (MIT, 2026, Maverick Lopez) y la sección Licencia en el README, elegida por el dueño del repo para la versión pública.
