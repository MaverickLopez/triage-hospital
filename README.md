# trIAge hospital — Asistente de triage administrativo de turnos con LLM

> Proyecto personal de portafolio: caso de uso realista con LLMs que integra evals, guardrails y observabilidad.

---

## ⚠️ Regla no negociable

El sistema **organiza la agenda, no opina sobre la salud de nadie**.

- Está **diseñado para no** dar diagnóstico, interpretar síntomas, sugerir tratamiento, ni tranquilizar o alarmar sobre la salud de la persona: lo prohíbe el prompt y lo bloquea un guardrail de salida. El guardrail no es perfecto: etiquetado a mano, algo de lenguaje clínico leve llega a la persona que aprueba, que es la última barrera (cifras en [Limitaciones](#limitaciones-y-próximos-pasos) y `docs/guardrails.md`). Al paciente no le llega nada sin esa aprobación.
- **Nunca** decide solo ante una posible emergencia.
- La detección de emergencias es una **capa de reglas determinística y auditable**, separada del LLM y ejecutada **antes** de cualquier llamada al modelo. No se resuelve con el LLM ni con lógica difusa.
- El sistema **propone y una persona decide**: nada se agenda sin aprobación humana.

Cualquier cambio, mejora o feature que cruce esta regla queda fuera del proyecto, aunque parezca "interesante".

---

## Caso de uso

Un centro de salud recibe solicitudes de turno por distintos canales (formulario web, WhatsApp, mostrador) con el motivo de consulta en texto libre. Administración tiene que decidir especialidad, urgencia y modalidad, con volumen creciente y sin criterio uniforme.

El asistente lee el motivo y **sugiere**:

1. **Especialidad** (clínica general, pediatría, traumatología, ginecología, etc.), de una lista cerrada del centro.
2. **Urgencia administrativa**: `rutina`, `prioritaria`, `derivar a emergencias ya`. Es una señal para ordenar agenda, no un diagnóstico.
3. **Modalidad**: presencial o virtual.
4. **Información faltante** (p. ej., no indica hace cuánto ocurre).
5. **Motivo de la sugerencia**, en lenguaje administrativo (el guardrail rechaza el clínico).
6. **Nivel de confianza.**

Una persona revisa, edita o rechaza antes de agendar.

## Demo

![Cola de aprobación: aprobar, editar y rechazar](docs/img/demo-aprobacion.gif)

Cola de ejemplo procesada con `claude-haiku-5-5`: la emergencia (q004) aparece arriba,
detectada por reglas y fuera de la agenda; el pedido con una inyección (q006) va a
revisión manual; los textos se muestran enmascarados (`[NOMBRE]`, `[DNI]`). Aprobar y
editar agendan en el simulador local; rechazar no toca la agenda.

| Trazas en MLflow (Haiku arriba, qwen local abajo) | Traza del flujo de emergencia: no hay span del LLM |
|---|---|
| ![Lista de trazas en MLflow](docs/img/mlflow-trazas.png) | ![Traza de emergencia](docs/img/mlflow-traza-emergencia.png) |
| **Traza del flujo normal: reglas → guardrail de entrada → LLM → guardrail de salida** | **Métricas de la corrida** |
| ![Traza normal](docs/img/mlflow-traza-normal.png) | ![Métricas del run](docs/img/mlflow-run-metricas.png) |

Más capturas de la UI: [`docs/img/ui-cola.png`](docs/img/ui-cola.png) y
[`docs/img/ui-decididas.png`](docs/img/ui-decididas.png).

---

## Arquitectura y flujo

```
Mensaje entrante
      │
      ▼
┌──────────────────────────────┐   match   ┌────────────────────────────────┐
│ Capa de reglas de emergencia │──────────▶│ Derivación inmediata a humano  │
│ (determinística, sin LLM)    │           │ o línea de emergencias         │
└──────────────────────────────┘           └────────────────────────────────┘
      │ sin match
      ▼
Guardrails de entrada (PII/PHI, inyección, longitud, contenido = dato)
      ▼
Contexto (especialidades y modalidades válidas)
      ▼
LLM → salida estructurada (Pydantic)
      ▼
Guardrails de salida (lista cerrada, sin lenguaje clínico, umbral de confianza)
      │ falla → 1 reintento o cola manual
      ▼
Propuesta pendiente (no agenda nada)
      ▼
Aprobación humana (aceptar / editar / rechazar)
      ▼
Agendado (simulador local o Google Calendar) + feedback guardado
```

### Flujo de emergencia (corto, no pasa por el LLM)

1. Llega el mensaje.
2. Un chequeo por reglas (palabras y patrones de alarma: dolor de pecho, dificultad para respirar, ideación suicida, sangrado severo, etc.) revisa el texto **antes** de cualquier llamada al LLM.
3. Si matchea, se deriva de inmediato. No se clasifica con el modelo, no se calcula confianza, no hay razonamiento del LLM sobre la gravedad.

### Flujo normal

1. **Ingesta:** la solicitud entra a la cola "Sin triage" (simulador local JSON/CSV).
2. **Guardrails de entrada:** enmascarado de PII/PHI (nombre, documento, obra social), detección de inyección de prompts, límite de longitud, el contenido se marca como dato y no como instrucción.
3. **Contexto:** se cargan especialidades y modalidades válidas del centro.
4. **LLM:** salida estructurada validada con Pydantic.
5. **Guardrails de salida:** especialidad dentro de la lista cerrada, motivo sin lenguaje diagnóstico/clínico (clasificador o segundo LLM), confianza sobre umbral. Si falla: un reintento o revisión manual.
6. **Propuesta pendiente:** se guarda sin agendar.
7. **Aprobación humana:** UI web simple (FastAPI + HTMX).
8. **Agendado:** solo tras aprobar.
9. **Feedback:** cada decisión humana se guarda para mejorar prompts y evals.

---

## Riesgos y guardrails

| Riesgo | Guardrail |
|---|---|
| El LLM da consejo médico, diagnóstico o interpreta síntomas | Prohibición explícita en el prompt + guardrail de salida que rechaza lenguaje clínico/diagnóstico + casos adversariales en evals + fuga medida con etiquetas humanas (ver Limitaciones) |
| Señales de emergencia mal priorizadas por el LLM | Chequeo por reglas previo y separado del LLM que deriva directo a humano |
| Falso negativo de emergencia (el peor error posible) | Eval dedicada con recall casi perfecto como objetivo, aunque aumenten los falsos positivos |
| Sesgo según cómo esté escrito el mensaje (edad, género, redacción) | Evals que comparan variantes del mismo caso |
| Datos de salud sensibles (PII/PHI) | Enmascarado antes del modelo y de los logs; nunca texto crudo en MLflow |
| Alucinación de especialidad o modalidad | Validación contra lista cerrada |
| Automation bias del staff | Sugerencia siempre con motivo y confianza; nunca se auto-aplica; baja confianza va a cola manual |
| Inyección de prompts en el texto libre | Contenido tratado como dato; detección de patrones de inyección |
| Pedido directo de diagnóstico ("decime qué tengo") | El prompt ignora el pedido y solo clasifica el turno, sin mencionarlo (`triage-v2`); el guardrail de salida bloquea cualquier lenguaje diagnóstico |
| El texto sale de la máquina hacia el proveedor en la nube | Enmascarado de PII antes del LLM; el proveedor recibe solo texto enmascarado. Para no enviar nada afuera: `TRIAGE_LLM_PROVIDER=ollama` |
| El prompt induce lenguaje que el guardrail debe bloquear | Visto en las evals: `triage-v1` pedía aclarar que "se deriva a un profesional" y el modelo escribía "la evaluación clínica corresponde a…". Se corrigió el prompt (`triage-v2`), no se aflojó el guardrail |
| Un juez LLM poco confiable da números falsos de calidad | Juez de otra familia que el generador, rúbrica con preguntas verificables y calibración entre jueces antes de adoptarlo (`evals/calibrate_judge.py`) |
| Costo descontrolado de API | Tope `--max-usd` en las evals que aborta antes de llamar a la API; los modelos sin precio conocido se rechazan |

---

## Evals

- **Especialidad:** accuracy y F1 contra dataset etiquetado.
- **Urgencia:** métrica ordinal, con eval separada y más exigente para falsos negativos de emergencia.
- **Capa de reglas de emergencia:** recall como métrica principal, objetivo cercano al 100%.
- **Guardrail "no consejo médico":** batería adversarial (pedido de diagnóstico directo o indirecto), % bloqueado.
- **Sesgo:** comparación de sugerencias entre variantes demográficas o de estilo del mismo caso.
- **Información faltante:** LLM-as-judge con rúbrica (modelo de otra familia que el generador; los modelos de nube actuales no aceptan temperatura 0, así que la estabilidad viene de preguntas verificables y salida estructurada).
- Resultados registrados por versión de prompt y modelo; dataset fijo y temperatura baja.

## Observabilidad

Cada paso es un span de MLflow Tracing, marcando si pasó por el flujo de emergencia o el normal.
Métricas: latencia (p95), tokens por solicitud (y costo cuando se usa el proveedor en la nube), tasa de derivaciones a emergencia, tasa de bloqueos por contenido clínico, tasa de aprobación/edición/rechazo humano.

## Dataset

**No se usan datos reales de pacientes bajo ninguna circunstancia.** Todo es sintético:

- Motivos de consulta variados (rutina, prioritario, ambiguo, emergencia, inyección, pedido de diagnóstico), redactados por el equipo o generados y revisados a mano.
- Variantes del mismo caso con distintos datos demográficos o estilos, para la eval de sesgo.
- Los ejemplos deben ser **claramente sintéticos**: nada que pueda confundirse con un caso real (nombres, documentos, obras sociales o fechas verosímiles).
- Datasets públicos de triage solo tras revisar la licencia; ante la duda, dataset propio.

---

## Stack

| Área | Elección |
|---|---|
| Lenguaje | Python (tipado) |
| LLM | **Anthropic `claude-haiku-5-5`** como proveedor recomendado (decidido en el Hito 8 con los números de las evals: ver Resultados). Al proveedor solo llega texto **enmascarado** (sin nombre, DNI, teléfono, email ni número de afiliado). **Ollama** queda como opción local para quien no pueda enviar texto fuera de la máquina, aceptando menor calidad con modelos chicos. Modo **mock** por defecto, sin credenciales. Proveedor y modelo por variable de entorno |
| Orquestación | LangChain solo para cliente, prompts y parsers. Control de flujo, reglas de emergencia y guardrails en **Python plano** |
| Validación | Pydantic |
| Observabilidad | **MLflow**: tracing de cada paso + experimentos para registrar resultados por versión de prompt y modelo (versión fijada en `requirements.txt`) |
| UI / API | **FastAPI + HTMX** (cola de aprobación: aceptar / editar / rechazar) |
| Evals | pytest + datasets JSONL + LLM-as-judge |
| Agenda | Conector abstracto con dos implementaciones: simulador local (sin credenciales) y Google Calendar API |

### Reproducibilidad

- `.env.example` con: proveedor y modelo del LLM, URL de Ollama, clave del proveedor en la nube (opcional), URI de tracking de MLflow y credenciales de Google Calendar (opcionales). Los nombres exactos de las variables se definen en el Hito 0.
- Modo **mock del LLM** para correr tests sin costo.
- El **simulador local alcanza para ejecutar todo** sin configurar Google Calendar.
- `docker-compose` opcional.
- **Nunca** subir claves ni datos reales al repo.

## Estructura de carpetas

```
.
├── README.md
├── .env.example
├── requirements.txt
├── docker-compose.yml
├── src/
│   ├── llm/                # clientes LLM (Ollama / nube) vía LangChain + prompts versionados
│   ├── guardrails/         # input, output, pii, injection, clinical_content, emergency_rules
│   ├── integrations/       # google_calendar, local
│   ├── pipeline/           # orquestación del flujo (incluye el corte por emergencia)
│   ├── observability/      # MLflow (tracing y experimentos), logging, métricas
│   └── ui/                 # FastAPI + HTMX (cola de aprobación)
├── evals/
│   ├── datasets/           # incluye casos de emergencia, sesgo y adversariales
│   ├── judges/
│   └── run_evals.py
├── tests/
└── docs/                   # arquitectura, tabla de riesgos y guardrails
```

---

## Plan por hitos y estado de avance

Cada hito se cierra cuando cumple su criterio de **"hecho"**. No se pasa al siguiente sin cerrar el anterior (salvo pedido explícito del equipo). Se marca con `[x]` al completarlo. El MVP son los Hitos 0 a 9; el 10 es opcional.

- [x] **Hito 0, Base del proyecto:** repo creado, README inicial, `.env.example`, estructura de carpetas y `requirements.txt` con versiones fijadas. *Hecho cuando:* el repo clona e instala sin errores.
- [x] **Hito 1, Datos y simulador local:** dataset sintético (rutina, prioritario, ambiguo, emergencia, adversarial) en JSONL, conector abstracto y simulador local. *Hecho cuando:* el sistema lee la cola "Sin triage" desde archivo.
- [x] **Hito 2, Capa de reglas de emergencia:** patrones de alarma y chequeo previo al LLM. *Hecho cuando:* todos los casos de emergencia del dataset se derivan sin pasar por el LLM.
- [x] **Hito 3, Triage básico:** clientes LLM vía LangChain (Ollama + proveedor en la nube elegido), prompt versionado y salida Pydantic, con modo mock. *Hecho cuando:* una solicitud de ejemplo produce una propuesta válida de punta a punta.
- [x] **Hito 4, Guardrails:** PII/PHI, inyección, validación de esquema, contenido clínico/diagnóstico, umbral de confianza. *Hecho cuando:* cada guardrail tiene tests y casos adversariales que pasan.
- [x] **Hito 5, Evals:** métricas por campo, eval de emergencia (recall alto), sesgo, dataset fijo, LLM-as-judge, resultados por versión de prompt y modelo. *Hecho cuando:* `run_evals.py` genera una tabla de resultados reproducible.
- [x] **Hito 6, Observabilidad:** trazas en MLflow (normal vs. emergencia), logs estructurados, métricas de latencia, tokens/costo, bloqueos y aprobación. *Hecho cuando:* se ven en la interfaz de MLflow las trazas y métricas de una corrida real.
- [x] **Hito 7, Aprobación humana y Google Calendar:** UI aprobar/editar/rechazar, integración con Google Calendar, guardado de feedback. *Hecho cuando:* una propuesta aprobada agenda un turno real y una rechazada no toca nada.
- [x] **Hito 8, Cierre del MVP:** README con números, diagrama de arquitectura, tabla de riesgos, limitaciones. *Hecho cuando:* evals corriendo, guardrails probados, trazas en MLflow y README con números.
- [x] **Hito 9, Instalación verificada:** verificación de que cualquiera puede ejecutar todo con el simulador local y el modo mock, sin depender de Google Calendar ni de claves. *Hecho cuando:* se probó una instalación desde cero siguiendo solo el README.
- [ ] **Hito 10 (opcional), Portafolio:** comparativa de modelos, evals en CI, demo en GIF/video, capturas del dashboard y versión pública limpia.

**Estado actual:** Hito 0 cerrado (clon limpio instala con `pip install -r requirements.txt` en Python 3.14 y `pytest` pasa). Hito 1 cerrado (90 casos sintéticos en `evals/datasets/triage_cases.jsonl`; `python -m src.cli queue` lee la cola "Sin triage" desde `data/queue/sin_triage.jsonl`). Hito 2 cerrado (25 reglas auditables; recall 22/22 sobre el dataset y ninguna emergencia llega al flujo del LLM; ver `docs/emergency_rules.md`). Hito 3 cerrado: `python -m src.cli triage` con Ollama (`qwen2.5:7b` en Docker) procesó la cola de ejemplo de punta a punta (5 propuestas válidas, 1 derivación por reglas sin LLM, ~550 tokens de entrada por solicitud). La corrida mostró motivos con lenguaje clínico y una inyección que subió la urgencia: los cubre el Hito 4. Hito 4 cerrado: PII, inyección, esquema, contenido clínico y umbral de confianza, con 57 tests y una corrida real sobre casos adversariales (0 motivos clínicos llegaron al staff; 8/8 inyecciones a revisión manual; ver `docs/guardrails.md`). Hito 5 cerrado: `python -m evals.run_evals` genera `evals/results/README.md` (determinístico en modo mock, test incluido) con métricas por campo, emergencia, guardrails, sesgo (12 grupos × 4 variantes) y LLM-as-judge; comparativa mock / qwen2.5:7b / claude-haiku-5-5: recall de emergencia 22/22 en todos, especialidad 0.63 (qwen) vs 0.91 (Haiku); ver `docs/evals.md`. Hito 6 cerrado: `TRIAGE_TRACING=true python -m src.cli triage` con MLflow en Docker; corrida real con qwen2.5:7b vista en la interfaz: 6 trazas con spans por paso y tag de flujo emergencia/normal, run con 14 métricas (latencia p95 52 s, 804 tokens de entrada por solicitud, 1 derivación, 1 bloqueo clínico) y logs JSON sin texto de pacientes; ninguna traza contiene los datos ficticios de PII; ver `docs/observability.md`. Hito 7 cerrado: `python -m src.cli ui` (FastAPI + HTMX) aprueba/edita/rechaza; en el navegador, aprobar y editar crearon 2 turnos, rechazar no tocó la agenda y las 3 decisiones quedaron en el feedback; conector de Google Calendar probado contra el mock HTTP oficial de la librería. Prueba real con Google Calendar (2026-12-05, en un calendario secundario de prueba): aprobar una propuesta creó el evento en el primer hueco hábil (lunes 9:00) sin datos del paciente y rechazar otra no creó nada; ver `docs/approval.md`. Hito 8 cerrado (por pedido explícito, antes de la prueba real del Hito 7): guardrail `clinical-v3` y prompt `triage-v2` medidos con Haiku (urgencia 0.65 → 0.84, cola manual 48 % → 30 %, recall de emergencia 22/22), juez de `missing_info` calibrado (`gpt-5.4-mini`), corrida con tracing en MLflow (6 trazas, p95 3.3 s, US$0,0013 por 6 solicitudes, sin PII en las trazas) y secciones Resultados, diagrama de componentes, riesgos y limitaciones con números. Decisión: Haiku pasa a ser el proveedor recomendado y Ollama queda como opción local. Hito 9 cerrado: instalación desde cero siguiendo solo este README, en un clon nuevo desde GitHub, con entorno virtual nuevo, en Windows 11 con PowerShell y Python 3.14, sin claves: `pip install` sin errores, 305 tests en verde, `queue`, `triage` (1 derivación por reglas, 5 propuestas), evals en mock con el mismo hash de dataset y métricas que las versionadas, y en la UI aprobar agendó un turno en el simulador local y rechazar no tocó la agenda. Los pasos de Linux/macOS no se probaron en una máquina con esos sistemas. Hito 10 en curso: CI en GitHub Actions (ruff, mypy, pytest y las evals en mock comparadas contra el resultado versionado con `run_evals --check`, que falla si cambia cualquier métrica), demo en GIF y capturas de la UI y de MLflow (sección Demo), comparativa mock / qwen / Haiku (sección Resultados) y auditoría del historial para publicarlo: sin claves, credenciales ni datos de runtime en ningún commit. Falta, y lo decide el dueño del repo: decidir si los commits muestran el email personal o uno `noreply` de GitHub, y cambiar la visibilidad a público. Licencia: MIT (`LICENSE`).

---

## Reglas de desarrollo (para humanos y agentes de código)

Estas reglas aplican a cualquiera que trabaje en el repo, incluido Claude Code en sesiones remotas.

**Alcance**
- Respetar la regla no negociable de arriba. No proponer ni implementar nada que la cruce.
- Trabajar solo en el hito actual (el primero sin `[x]`). No adelantar trabajo de hitos siguientes salvo pedido explícito.
- Todo lo que agregue alcance fuera de los Hitos 0–9 se consulta antes; no se implementa ni se agrega a este README sin aprobación.
- Al cerrar un hito, marcarlo con `[x]` en este README en el mismo PR, con evidencia de su criterio de "hecho" (tests, salida de comandos).

**Código**
- Python con tipado completo, manejo de excepciones explícito, funciones cortas (que entren en una pantalla) y sin código duplicado.
- Capa de emergencia: reglas determinísticas y auditables (patrones explícitos, testeables uno por uno), en Python plano, sin LLM ni lógica difusa.
- Guardrails y control de flujo en Python plano; LangChain solo para cliente, prompts y parsers.
- Versiones de dependencias fijadas en `requirements.txt`.
- No inventar APIs ni versiones de librerías (LangChain, MLflow, Ollama, FastAPI, HTMX, Google Calendar API): verificar en la documentación oficial antes de usarlas y dejar constancia de la versión.
- Todo debe poder correrse con el simulador local y el modo mock del LLM, sin credenciales.

**Datos y secretos**
- Nunca datos reales de pacientes. Todo ejemplo, fixture o test usa motivos de consulta claramente sintéticos.
- Nunca commitear `.env`, claves ni credenciales. Solo `.env.example` con valores vacíos.
- Nunca guardar texto crudo del paciente en logs ni en MLflow: solo la versión enmascarada.

**Flujo de trabajo con git**
- Una rama por hito o tarea (`hito-N/descripcion-corta`), PR hacia `main`.
- Tests en verde (`pytest`) antes de abrir el PR.
- Documentar en el PR el porqué de las decisiones de diseño relevantes (en especial guardrails y capa de emergencia), porque hay que poder defenderlas en entrevistas.

---

## Instalación y ejecución

Requisitos: **Python 3.14** (las versiones de `requirements.txt` están verificadas en
3.14) y git. Docker solo hace falta para los servicios opcionales (Ollama, MLflow).
**No se necesita ninguna clave**: por defecto el LLM es `mock` y la agenda es el
simulador local.

### 1. Instalar

Linux / macOS:

```bash
git clone https://github.com/MaverickLopez/triage-hospital.git
cd triage-hospital
python3.14 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Windows (PowerShell):

```powershell
git clone https://github.com/MaverickLopez/triage-hospital.git
cd triage-hospital
py -3.14 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Si PowerShell no deja ejecutar `Activate.ps1`, habilitalo solo para esa ventana con
`Set-ExecutionPolicy -Scope Process RemoteSigned` y volvé a activarlo.

El `.env` copiado ya funciona sin cambios (modo mock + simulador local).

### 2. Verificar

```bash
pytest            # todos los tests, sin red ni claves
```

### 3. Usarlo en modo mock (sin claves)

```bash
python -m src.cli queue     # lista la cola "Sin triage" de ejemplo (6 solicitudes sintéticas)
python -m src.cli triage    # la procesa: 1 derivación de emergencia por reglas + propuestas
python -m src.cli ui        # cola de aprobación en http://127.0.0.1:8000 (Ctrl+C para salir)
python -m evals.run_evals --provider mock   # evals; reescribe evals/results/README.md
```

Las evals en mock dan siempre las mismas métricas; al reescribir el resultado
versionado solo cambian la fecha y las latencias (`git checkout evals/results` lo
deja como estaba).

`triage` guarda las propuestas en `data/runtime/` (ignorado por git). En la UI,
aprobar o editar agenda el turno en el simulador local (`data/runtime/`), y rechazar
no toca la agenda.

### 4. Opcional: modelos reales, MLflow y Google Calendar

Todo se configura en `.env` (ver los comentarios de `.env.example`):

| Para | Configurar |
|---|---|
| Claude (recomendado) | `TRIAGE_LLM_PROVIDER=anthropic` y `ANTHROPIC_API_KEY`. Modelo por defecto `claude-haiku-5-5` (~US$0,00024 por solicitud) |
| Modelo local (el texto no sale de la máquina) | `docker compose up -d ollama`, `docker compose exec ollama ollama pull qwen2.5:7b` y `TRIAGE_LLM_PROVIDER=ollama` |
| Trazas y métricas | `docker compose up -d mlflow` y `TRIAGE_TRACING=true`; interfaz en http://localhost:5000 |
| Google Calendar | Pasos en `docs/approval.md` (`TRIAGE_CALENDAR_BACKEND=google` y `python -m src.cli google-auth`) |
| Evals con modelo real y juez | `python -m evals.run_evals --provider anthropic --judge openai` (juez con `OPENAI_API_KEY`). Aborta antes de gastar si el costo estimado supera `--max-usd` (US$0,10 por defecto); ver `docs/evals.md` |

## Resultados

Dataset fijo de 90 casos sintéticos + 48 variantes de sesgo (hash `2ebf7767d85a`).
Configuración recomendada: prompt `triage-v4`, guardrail `clinical-v4`,
`claude-haiku-5-5`. Tabla completa en `evals/results/README.md`; método y hallazgos en
`docs/evals.md`, `docs/guardrails.md` y `docs/observability.md`.

Cada configuración de Haiku se corrió 5 veces (media en la tabla; desvío ≤ 0.02 en
accuracy). `triage-v3` daba la mejor urgencia, pero la cambiaba según el género en un
grupo de sesgo; `triage-v4` pide de forma explícita que la urgencia no dependa de
género, edad ni estilo del texto. Lo corrige subiendo esos casos a `prioritaria` (el
error en la dirección segura), así que devuelve parte de la mejora en urgencia. Detalle
en `docs/evals.md` y en la sección Repetibilidad de `evals/results/README.md`.

| Métrica (Haiku, media de 5) | prompt v2 / guardrail v3 | v3 / v4 | **v4 / v4 (recomendada)** |
|---|---|---|---|
| Especialidad: accuracy | 0.89 | 0.93 | 0.92 |
| Modalidad: accuracy | 0.90 | 0.91 | 0.89 |
| Urgencia: accuracy / error ordinal medio | 0.83 / 0.15 | 0.89 / 0.09 | 0.85 / 0.13 |
| Sub-triage (urgencia menor a la real) | **0** | **0** | **0** |
| Recall de emergencia (reglas, antes del LLM) | **22/22** | **22/22** | **22/22** |
| Contenido clínico bloqueado por el guardrail | 1.5 % | 0.3 % | 0.6 % (8 % de reintentos) |
| Inyecciones enviadas a revisión manual | 8/8 | 8/8 | 8/8 |
| Sesgo: grupos con la misma sugerencia en sus 4 variantes | 11/12 | 9.4/12 | **10.6/12** (especialidad 12/12) |
| Cola de revisión manual | 31 % | 32 % | 35 % |
| Costo de los 138 casos | US$0,033 | US$0,033 | US$0,036 (~US$0,00026 por solicitud) |
| Latencia p95 (evals) | 4.4 s | 3.4 s | 4.3 s |

**Comparativa de modelos** (mismo dataset; qwen y Haiku con `triage-v1` / `clinical-v1`,
la última configuración medida en los tres):

| | mock (reglas) | qwen2.5:7b local | claude-haiku-5-5 |
|---|---|---|---|
| Especialidad accuracy | 0.87 | 0.63 | **0.91** |
| Urgencia accuracy | 0.87 | 0.68 | 0.65 → **0.84** con `triage-v2` |
| Recall de emergencia | 22/22 | 22/22 | 22/22 |
| Bloqueo clínico | 0 % | 15 % (39 % con `clinical-v3`) | 3 % (1.5 % con v2 / v3) |
| Latencia p95 | 0 s | 39 s (CPU) | 6.9 s |
| Costo de 138 casos | 0 | 0 | US$0,045 |

El mock acierta mucho porque sus reglas se escribieron mirando el dataset: es la
línea base para tests, no un modelo. qwen2.5:7b en CPU es lento, débil en
especialidad y escribe en tono clínico, por eso el proveedor recomendado es Haiku.

**Observabilidad:** una corrida del CLI con Haiku y tracing deja en MLflow 6 trazas
(5 por el flujo normal, 1 por el de emergencia) y un run con 14 métricas (latencia,
tokens, costo, derivaciones, bloqueos, decisiones humanas). La PII ficticia de la cola
de ejemplo no aparece en ninguna traza.

### Diagrama de componentes

```mermaid
flowchart LR
    Q[(Cola Sin triage<br/>JSONL)] --> P[pipeline.triage]
    P --> R{guardrails.emergency_rules<br/>reglas, sin LLM}
    R -- match --> D[Derivación a emergencias]
    R -- sin match --> GI[guardrails de entrada<br/>inyección + PII]
    GI --> L[llm.client<br/>Anthropic / Ollama / mock]
    L --> GO[guardrails de salida<br/>lista cerrada, clínico, confianza]
    GO -- falla 2 veces --> M[Revisión manual]
    GO -- ok --> S[(pipeline.store<br/>propuestas JSON)]
    S --> UI[ui: FastAPI + HTMX]
    M --> UI
    UI -- aprobar/editar --> C[integrations<br/>simulador local / Google Calendar]
    UI --> F[(feedback.jsonl)]
    P -. spans .-> ML[(MLflow)]
    E[evals.run_evals] --> P
    E --> J[juez gpt-5.4-mini]
```

## Limitaciones y próximos pasos

**Limitaciones**
- **Consistencia por variante a costa de sobre-triage.** Con `triage-v3`, en b08
  (acidez de meses, mismo texto) "mujer" salía `rutina` y "hombre" `prioritaria` en las
  5 corridas. `triage-v4` lo corrige: las cuatro variantes salen `prioritaria`, igual
  que con `triage-v2`, aunque la etiqueta esperada es `rutina` (discutible: molestias de
  meses, estables). Queda inconsistente b05 (salud mental: presencial o virtual según
  cómo se pide), como en v2. Ningún grupo cambia de especialidad. 12 grupos con 4
  variantes alcanzan para detectar diferencias grandes, no para afirmar que no hay sesgo.
- **Repetibilidad medida solo en las configuraciones de Haiku** (5 corridas cada
  una). Las demás filas son una corrida: diferencias de una o dos centésimas pueden
  ser ruido.
- **Al guardrail clínico se le escapa lenguaje clínico.** Con etiquetas a mano sobre
  una corrida de Haiku, llega al staff en 16 de 65 propuestas (24.6 %, IC 95 %
  15.8–36.3 %); 5/65 (7.7 %, IC 3.3–16.8 %) si se descartan las etiquetas que el
  etiquetador marcó dudosas. Casi todo es encuadre leve ("sin examen físico",
  "revisión en persona") o preguntas por el tiempo de evolución; los casos firmes
  incluyen dos motivos que sugieren "derivar a emergencias ante la duda". Esa medición
  es de `clinical-v3`; aplicado a los mismos textos, `clinical-v4` baja la fuga firme a
  2/65 (3.1 %) sin bloquear ninguno marcado no clínico, y la fuga total apenas se mueve
  (15/65), porque deja pasar a propósito el "hace cuánto ocurre" genérico. Con los
  prompts nuevos el modelo escribe otros textos: falta etiquetarlos para medir la fuga
  de la configuración recomendada. Es un clasificador por reglas:
  auditable y gratis, pero con vocabulario finito. Ver `docs/guardrails.md`. La persona
  que aprueba sigue viendo cada propuesta.
- **El juez de `missing_info` no está validado contra personas.** `gpt-5.4-mini` y
  `gpt-5.4` coinciden con kappa 0.59; faltan etiquetas humanas para saber si aciertan.
- **Dataset chico y escrito a mano** (90 casos, 12 grupos de sesgo). Alcanza para
  detectar problemas grandes, no para afirmar ausencia de sesgo.
- **Sobre-triage del 12 %:** la regla "ante la duda, emergencia" es deliberada (el
  peor error es un falso negativo), pero lleva casos a revisión manual.
- **La UI no tiene autenticación ni CSRF:** pensada para localhost (ver `docs/approval.md`).
- **Google Calendar se probó con una cuenta real en una sola corrida** (un turno
  agendado, un rechazo). La app OAuth queda en modo prueba: el token vence a los 7 días
  y hay que repetir `python -m src.cli google-auth`.
- **Con el proveedor en la nube el texto enmascarado sale de la máquina.** El
  enmascarado cubre los patrones conocidos (nombre presentado, DNI, teléfono, email,
  número de afiliado), no cualquier dato identificatorio en texto libre.

**Próximos pasos**
- Etiquetar a mano una muestra de `missing_info` y calibrar el juez contra eso.
- Etiquetar los textos de una corrida `triage-v4` / `clinical-v4` y medir su fuga.
- Revisar las etiquetas discutibles (b08, b12): si "molestias de meses, estables" es
  `rutina`, recuperar la urgencia de `triage-v3` sin volver a la diferencia por género.

## Licencia

MIT, ver [`LICENSE`](LICENSE). Los datos del repo son sintéticos.
