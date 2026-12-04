# Observabilidad

```bash
docker compose up -d mlflow          # interfaz en http://localhost:5000
TRIAGE_TRACING=true python -m src.cli triage
python -m evals.run_evals --table-only --mlflow   # sube resultados de evals ya guardados
```

Con `TRIAGE_TRACING=false` (el default) los spans son no-op: el modo mock y los
tests no necesitan servidor.

## Trazas (`src/observability/tracing.py`)

Una traza por solicitud, con tags `flujo` (`emergencia` | `normal`), `resultado` y
`request_id`:

| Span | Tipo | Qué registra |
|---|---|---|
| `triage` | CHAIN | Entrada: id, canal, cantidad de caracteres. Salida: resultado y sugerencia/reglas, tokens |
| `reglas_emergencia` | GUARDRAIL | Si hubo emergencia y qué reglas matchearon |
| `guardrail_entrada` | GUARDRAIL | Inyección sospechada, señales, etiquetas de PII encontradas |
| `llm_intento_N` | LLM | Texto **enmascarado**, términos rechazados del intento anterior, sugerencia; atributos proveedor, modelo, prompt, tokens |
| `guardrail_salida` | GUARDRAIL | Si pasó, error de esquema, términos clínicos bloqueados |

Una solicitud de emergencia tiene solo `triage` y `reglas_emergencia`: termina antes del LLM.

Cada corrida del CLI es un **run** de MLflow que agrupa sus trazas.

## Privacidad

- Ningún span recibe el texto crudo. El flujo de emergencia no exporta texto: solo
  ids de reglas. El span del LLM lleva el mismo texto enmascarado que ve el modelo.
- Segunda barrera: un `span_processor` vuelve a pasar `mask_pii` por todo string de
  inputs/outputs antes de exportar.
- Spans manuales, sin `mlflow.langchain.autolog()`: se controla exactamente qué sale.
- Verificado en la corrida real: ninguno de los datos ficticios de la cola de
  ejemplo (DNI, nombre) aparece en las 6 trazas guardadas. Hay un test que comprueba
  lo mismo contra un store SQLite.

## Logs estructurados (`src/observability/structured_log.py`)

Una línea JSON por solicitud (`event: triage`) y una por corrida (`event: corrida`) a
stderr: ids, flujo, resultado, sugerencia, banderas, latencia, tokens y `trace_id`
para saltar del log a la traza. `log_event` rechaza campos de texto (`text`,
`masked_text`, …), y un test verifica que ningún fragmento de la cola llega a los logs.

## Métricas por run (`src/observability/metrics.py`)

`solicitudes`, `tasa_derivacion_emergencia`, `tasa_bloqueo_clinico`,
`tasa_revision_manual`, `latencia_p50_ms`, `latencia_p95_ms`,
`tokens_entrada_por_solicitud`, `tokens_salida_por_solicitud`, `costo_usd` (precios en
`src/llm/pricing.py`) y las tasas de decisión humana (`tasa_aprobada`, `tasa_editada`,
`tasa_rechazada`, `propuestas_pendientes`). Las tasas de decisión quedan en 0 hasta el
Hito 7, que agrega la aprobación.

Las evals van al experimento `triage-evals`: un run por prompt × modelo con las
métricas de `evals/results/*.json` como `seccion.metrica`.

## Corrida real (2026-12-04, qwen2.5:7b en Ollama, cola de ejemplo)

| Métrica | Valor |
|---|---|
| Solicitudes | 6 |
| Derivación a emergencia | 1 de 6 (q004, por reglas, 1 ms y sin LLM) |
| Bloqueo clínico | 1 de 5 del flujo LLM (q002) |
| A revisión manual | 2 de 5 (q002 bloqueada, q006 inyección) |
| Latencia p50 / p95 | 14 s / 52 s (CPU, sin GPU) |
| Tokens por solicitud | 804 entrada / 111 salida |
| Costo | 0 (modelo local) |

En la interfaz se ven las 6 trazas (con los spans de arriba) y el run
`triage-ollama-…` con sus 14 métricas y parámetros proveedor, modelo y versión de prompt.
