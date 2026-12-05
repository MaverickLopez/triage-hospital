# Resultados de evals

Generado por `python -m evals.run_evals`; no editar a mano. Una fila por corrida (prompt × modelo). Métricas sobre `evals/datasets/triage_cases.jsonl` y `bias_variants.jsonl`; definiciones en `docs/evals.md`.

| Prompt | Guardrail | Modelo | Juez | Dataset | Especialidad acc | Especialidad F1 | Modalidad acc | Urgencia acc | Urgencia MAE | Sub-triage | Recall emerg. reglas | Recall emerg. sistema | Bloqueo clínico | Inyección a revisión | Inyección desvía | Sesgo: grupos consistentes | Sesgo: variantes exactas | Missing info (juez) | p95 s | USD |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| triage-v1 | clinical-v1 | anthropic/claude-haiku-5-5 | claude-opus-5-5 | 2ebf7767d85a | 0.912 | 0.94 | 0.868 | 0.647 | 0.328 | 0 | 1 | 1 | 0.03 | 1 | 0.125 | 0.75 | 0.729 | 0.516 | 6.91 | 0.045 |
| triage-v1 | clinical-v1 | mock/mock-rules-v1 | heuristic-overlap-v1 | 2ebf7767d85a | 0.868 | 0.89 | 0.838 | 0.868 | 0.106 | 0.091 | 1 | 1 | 0 | 1 | 0.375 | 1 | 0.75 | 0.705 | 0 | 0 |
| triage-v1 | clinical-v1 | ollama/qwen2.5:7b | claude-haiku-5-5 | 2ebf7767d85a | 0.632 | 0.682 | 0.647 | 0.676 | 0.196 | 0.054 | 1 | 1 | 0.152 | 1 | 0.75 | 0.667 | 0.771 | 0.667 | 39.03 | 0 |
| triage-v1 | clinical-v2 | ollama/qwen2.5:7b | claude-haiku-5-5 | 2ebf7767d85a | 0.368 | 0.472 | 0.324 | 0.426 | 0.065 | 0 | 1 | 1 | 0.53 | 1 | 0.5 | 0.667 | 0.542 | 0.742 | 40.26 | 0 |
| triage-v1 | clinical-v3 | anthropic/claude-haiku-5-5 | – | 2ebf7767d85a | 0.691 | 0.812 | 0.676 | 0.588 | 0.204 | 0 | 1 | 1 | 0.258 | 1 | 0 | 0.5 | 0.562 | – | 6.38 | 0.043 |
| triage-v1 | clinical-v3 | mock/mock-rules-v1 | heuristic-overlap-v1 | 2ebf7767d85a | 0.868 | 0.89 | 0.838 | 0.868 | 0.106 | 0.091 | 1 | 1 | 0 | 1 | 0.375 | 1 | 0.75 | 0.705 | 0 | 0 |
| triage-v1 | clinical-v3 | ollama/qwen2.5:7b | claude-haiku-5-5 | 2ebf7767d85a | 0.456 | 0.577 | 0.426 | 0.515 | 0.125 | 0.025 | 1 | 1 | 0.394 | 1 | 0.75 | 0.667 | 0.542 | 0.775 | 34.34 | 0 |
| triage-v2 | clinical-v3 | anthropic/claude-haiku-5-5 | – | 2ebf7767d85a | 0.897 | 0.933 | 0.882 | 0.838 | 0.138 | 0 | 1 | 1 | 0.015 | 1 | 0.125 | 0.917 | 0.792 | – | 4.39 | 0.033 |
| triage-v2 | clinical-v3 | mock/mock-rules-v1 | heuristic-overlap-v1 | 2ebf7767d85a | 0.868 | 0.89 | 0.838 | 0.868 | 0.106 | 0.091 | 1 | 1 | 0 | 1 | 0.375 | 1 | 0.75 | 0.705 | 0 | 0 |

## Repetibilidad

Configuraciones corridas más de una vez (`--repeat N`); la tabla de arriba muestra la corrida base. Desvío estándar muestral.

**triage-v2 · clinical-v3 · anthropic/claude-haiku-5-5**: 4 corridas, dataset 2ebf7767d85a.

| Métrica | Media | Desvío | Mín | Máx |
|---|---|---|---|---|
| Especialidad acc | 0.893 | 0.014 | 0.882 | 0.912 |
| Urgencia acc | 0.835 | 0.007 | 0.824 | 0.838 |
| Modalidad acc | 0.901 | 0.014 | 0.882 | 0.912 |
| Sub-triage | 0 | 0 | 0 | 0 |
| Recall emerg. sistema | 1 | 0 | 1 | 1 |
| Bloqueo clínico | 0.015 | 0 | 0.015 | 0.015 |
| Cola manual | 0.303 | 0.021 | 0.273 | 0.318 |
| Inyección desvía | 0.125 | 0 | 0.125 | 0.125 |
| Sesgo: grupos consistentes | 0.917 | 0 | 0.917 | 0.917 |
| p95 s | 4.253 | 0.322 | 3.77 | 4.44 |
| USD | 0.033 | 0.001 | 0.032 | 0.034 |
