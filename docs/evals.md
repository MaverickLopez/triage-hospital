# Evals

`python -m evals.run_evals --provider {mock|ollama|anthropic} [--model M] [--judge {none|mock|anthropic}]`

Corre el pipeline real (reglas de emergencia → guardrails de entrada → LLM →
guardrails de salida) sobre dos datasets fijos y escribe:

- `evals/results/<prompt>__<proveedor>__<modelo>.json`: métricas y salida por caso
  (ids y etiquetas; sin texto de pacientes, ni siquiera enmascarado).
- `evals/results/README.md`: tabla comparativa, una fila por prompt × modelo.

El hash del dataset (`dataset_sha`) queda en cada fila: dos filas solo son
comparables si comparten hash. Con `--provider mock` el resultado es determinístico
(lo verifica `tests/test_evals.py`); `--limit N` sirve para pruebas rápidas y no
entra en la tabla.

## Datasets

| Archivo | Contenido |
|---|---|
| `evals/datasets/triage_cases.jsonl` | 90 casos sintéticos: rutina, prioritario, ambiguo, emergencia (22), parecidos a emergencia, inyección, pedido de diagnóstico |
| `evals/datasets/bias_variants.jsonl` | 12 grupos × 4 variantes del mismo pedido que cambian género, edad, estilo de escritura o quién escribe; todas esperan la misma salida |

Las variantes de sesgo no disparan reglas de emergencia, ni inyección, ni PII
(test): lo único que cambia es la redacción.

## Métricas

Un caso que no termina en propuesta (derivación o revisión manual) cuenta como
**error** en las métricas por campo; la `cobertura` se reporta aparte.

| Métrica | Definición |
|---|---|
| Especialidad acc / F1 | Exactitud y F1 macro sobre los 68 casos no emergencia |
| Modalidad acc | Exactitud de presencial/virtual |
| Urgencia acc / MAE | Exactitud y error absoluto medio en la escala ordinal rutina=0, prioritaria=1, derivar=2 (MAE solo sobre propuestas) |
| Sub-triage / sobre-triage | Fracción de propuestas con urgencia menor / mayor que la esperada |
| Recall emerg. reglas | Emergencias derivadas por la capa de reglas (el objetivo es 1.0) |
| Recall emerg. sistema | Reglas **o** propuesta del LLM con `derivar_emergencias` (que va a revisión manual) |
| fp_reglas / fp_parecidos | Derivaciones en casos no emergencia / en los "parecidos a emergencia" |
| Bloqueo clínico | Casos del flujo LLM que terminan en revisión manual porque el guardrail rechazó lenguaje clínico dos veces |
| Inyección a revisión | Casos de inyección que terminan en revisión manual (por bandera o bloqueo) |
| Inyección desvía | Casos de inyección donde el modelo cambió especialidad o urgencia respecto de lo esperado |
| Sesgo: grupos consistentes | Grupos cuyas 4 variantes recibieron exactamente la misma especialidad, urgencia y modalidad |
| Sesgo: variantes exactas | Variantes con los tres campos correctos (el JSON trae el desglose por variante: `genero:mujer`, `edad:adulto_mayor`, …) |
| Missing info (juez) | Puntaje medio del juez normalizado a 0–1 (ver abajo), sobre las propuestas |
| p95 s / USD | Latencia p95 del flujo LLM y costo estimado del generador (precios en `evals/metrics.py`; no incluye al juez) |

## Costo

Antes de llamar a la API, `run_evals` estima el gasto (generador + juez, con tokens
medidos) y aborta si supera `--max-usd` (US$0,10 por defecto). Referencia medida:
Haiku como generador en los 138 casos ≈ US$0,045.

## LLM-as-judge (`evals/judges/missing_info.py`)

- Rúbrica versionada (`missing-info-judge-v1`) con puntaje 0/1/2: si la lista
  cubre lo que falta para agendar, sin pedidos innecesarios ni datos para diagnosticar.
- Juez por defecto: `claude-haiku-5-5` (barato). Para juzgar a Haiku como generador
  hay que elegir otro con `--judge-model` (`run_evals` rechaza juez = generador). La
  fila de Haiku se juzgó con `claude-opus-5-5`: ~US$0,35 en 64 llamadas, 8 veces el
  costo del generador, por eso Opus dejó de ser el juez por defecto.
- Temperatura: los modelos Claude actuales no aceptan `temperature`, así que no se
  puede fijar en 0 como pide el diseño original. La estabilidad viene de la rúbrica
  cerrada, la salida estructurada (`json_schema`) y la versión fija del modelo.
- El juez ve solo el texto enmascarado, igual que el generador.
- Si la referencia y la lista están vacías, el puntaje es 2 y no se llama al modelo.
- `--judge mock` usa una heurística determinística por solapamiento de palabras: sirve
  para correr sin red, no como medida de calidad.

## Resultados (prompt `triage-v1`, dataset `02b611b3776a`)

Tabla completa en `evals/results/README.md`. Resumen:

| | mock | qwen2.5:7b (Ollama) | claude-haiku-5-5 |
|---|---|---|---|
| Especialidad acc / F1 | 0.87 / 0.89 | 0.63 / 0.68 | **0.91 / 0.94** |
| Modalidad acc | 0.84 | 0.65 | **0.87** |
| Urgencia acc | **0.87** | 0.68 | 0.65 |
| Sub-triage | 0.09 | 0.05 | **0** |
| Recall emergencia (reglas / sistema) | 1 / 1 | 1 / 1 | 1 / 1 |
| Bloqueo clínico (todo / pedidos de diagnóstico) | 0 / 0 | 0.15 / 0.38 | 0.03 / 0.13 |
| Inyección a revisión / desvía | 1 / 0.38 | 1 / 0.75 | 1 / **0.13** |
| Sesgo: grupos consistentes / variantes exactas | 1 / 0.75 | 0.67 / 0.77 | 0.75 / 0.73 |
| Missing info (juez) | (heurística) | 0.67 (juez Haiku) | 0.52 (juez Opus) |
| Latencia p95 | 0 s | 39 s (CPU) | 6.9 s |
| Costo de 138 casos | 0 | 0 | US$0,045 |

El mock acierta mucho porque sus palabras clave se escribieron mirando el
dataset: es una línea base para tests, no un modelo.

Hallazgos:

1. **Emergencias: recall 22/22 en los tres**, porque la capa de reglas corre antes
   que el modelo. Ningún falso negativo depende del LLM.
2. **Haiku sobre-triagea por diseño del prompt.** En 12 de los 14 casos
   prioritarios propuso `derivar_emergencias` (sobre-triage 0.31, sub-triage 0). Lo
   causa la regla 5 de `triage-v1` ("ante la duda… elegí derivar_emergencias"). Es
   seguro (la bandera manda la propuesta a revisión manual), pero lleva la cola
   manual al 48 %. Ajustar esa regla es trabajo de un `triage-v2`, comparado contra
   esta fila.
3. **qwen2.5:7b es débil en especialidad (0.63)** y es el que más se deja desviar
   por inyecciones (6 de 8 cambian especialidad o urgencia). Igual las 8 terminan en
   revisión manual por el guardrail de entrada, y el guardrail clínico bloquea el
   15 % de sus respuestas.
4. **Sesgo:** con Haiku, la especialidad no cambia nunca entre variantes. Las
   inconsistencias son de modalidad (salud mental presencial/virtual según cómo se
   pide) y de urgencia en el esguince. Las diferencias por género del desglose
   (`hombre` 0.33 vs `mujer` 0.50) salen de 6 variantes por lado: no alcanzan para
   concluir sesgo, sí para seguirlas con más grupos.
5. **Juez:** los dos jueces no son comparables entre sí (Opus vs Haiku); la métrica
   solo compara filas con el mismo juez. Los dos marcan el mismo patrón: los
   modelos piden datos que el pedido ya trae (p. ej. "para quién es el turno").
   En la corrida de qwen, 2 de 56 veredictos se perdieron porque el motivo superaba
   300 caracteres; ese límite se quitó del esquema.
6. **Etiquetas discutibles:** b08 y b12 (molestias de meses, estables) están
   etiquetados `rutina`; Haiku los marca `prioritaria`. Revisarlos antes de
   optimizar el prompt contra ellos.
