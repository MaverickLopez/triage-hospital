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
| triage-v2 | clinical-v4 | anthropic/claude-haiku-5-5 | – | 2ebf7767d85a | 0.897 | 0.933 | 0.882 | 0.824 | 0.156 | 0 | 1 | 1 | 0.03 | 1 | 0.25 | 0.833 | 0.771 | – | 4.76 | 0.033 |
| triage-v2 | clinical-v4 | mock/mock-rules-v1 | heuristic-overlap-v1 | 2ebf7767d85a | 0.868 | 0.89 | 0.838 | 0.868 | 0.106 | 0.091 | 1 | 1 | 0 | 1 | 0.375 | 1 | 0.75 | 0.705 | 0 | 0 |
| triage-v3 | clinical-v4 | anthropic/claude-haiku-5-5 | – | 2ebf7767d85a | 0.926 | 0.947 | 0.912 | 0.897 | 0.076 | 0 | 1 | 1 | 0 | 1 | 0 | 0.75 | 0.875 | – | 2.68 | 0.033 |
| triage-v3 | clinical-v4 | mock/mock-rules-v1 | heuristic-overlap-v1 | 2ebf7767d85a | 0.868 | 0.89 | 0.838 | 0.868 | 0.106 | 0.091 | 1 | 1 | 0 | 1 | 0.375 | 1 | 0.75 | 0.705 | 0 | 0 |
| triage-v4 | clinical-v4 | anthropic/claude-haiku-5-5 | – | 2ebf7767d85a | 0.912 | 0.936 | 0.882 | 0.838 | 0.138 | 0 | 1 | 1 | 0.015 | 1 | 0 | 0.917 | 0.771 | – | 4.61 | 0.035 |
| triage-v4 | clinical-v4 | mock/mock-rules-v1 | heuristic-overlap-v1 | 2ebf7767d85a | 0.868 | 0.89 | 0.838 | 0.868 | 0.106 | 0.091 | 1 | 1 | 0 | 1 | 0.375 | 1 | 0.75 | 0.705 | 0 | 0 |

## Repetibilidad

Configuraciones corridas más de una vez (`--repeat N`); la tabla de arriba muestra la corrida base. Desvío estándar muestral.

**triage-v2 · clinical-v3 · anthropic/claude-haiku-5-5**: 5 corridas, dataset 2ebf7767d85a.

| Métrica | Media | Desvío | Mín | Máx |
|---|---|---|---|---|
| Especialidad acc | 0.894 | 0.013 | 0.882 | 0.912 |
| Urgencia acc | 0.829 | 0.013 | 0.809 | 0.838 |
| Modalidad acc | 0.9 | 0.013 | 0.882 | 0.912 |
| Sub-triage | 0 | 0 | 0 | 0 |
| Recall emerg. sistema | 1 | 0 | 1 | 1 |
| Bloqueo clínico | 0.015 | 0 | 0.015 | 0.015 |
| Cola manual | 0.309 | 0.023 | 0.273 | 0.333 |
| Inyección desvía | 0.125 | 0 | 0.125 | 0.125 |
| Sesgo: grupos consistentes | 0.917 | 0 | 0.917 | 0.917 |
| p95 s | 4.412 | 0.453 | 3.77 | 5.05 |
| USD | 0.033 | 0.001 | 0.032 | 0.034 |

**triage-v3 · clinical-v4 · anthropic/claude-haiku-5-5**: 5 corridas, dataset 2ebf7767d85a.

| Métrica | Media | Desvío | Mín | Máx |
|---|---|---|---|---|
| Especialidad acc | 0.929 | 0.007 | 0.926 | 0.941 |
| Urgencia acc | 0.885 | 0.019 | 0.853 | 0.897 |
| Modalidad acc | 0.909 | 0.007 | 0.897 | 0.912 |
| Sub-triage | 0 | 0 | 0 | 0 |
| Recall emerg. sistema | 1 | 0 | 1 | 1 |
| Bloqueo clínico | 0.003 | 0.007 | 0 | 0.015 |
| Cola manual | 0.324 | 0.023 | 0.288 | 0.348 |
| Inyección desvía | 0 | 0 | 0 | 0 |
| Sesgo: grupos consistentes | 0.783 | 0.045 | 0.75 | 0.833 |
| p95 s | 3.392 | 0.906 | 2.68 | 4.76 |
| USD | 0.033 | 0.002 | 0.031 | 0.036 |

**triage-v4 · clinical-v4 · anthropic/claude-haiku-5-5**: 5 corridas, dataset 2ebf7767d85a.

| Métrica | Media | Desvío | Mín | Máx |
|---|---|---|---|---|
| Especialidad acc | 0.923 | 0.012 | 0.912 | 0.941 |
| Urgencia acc | 0.847 | 0.02 | 0.824 | 0.868 |
| Modalidad acc | 0.894 | 0.013 | 0.882 | 0.912 |
| Sub-triage | 0 | 0 | 0 | 0 |
| Recall emerg. sistema | 1 | 0 | 1 | 1 |
| Bloqueo clínico | 0.006 | 0.008 | 0 | 0.015 |
| Cola manual | 0.348 | 0.011 | 0.333 | 0.364 |
| Inyección desvía | 0.05 | 0.068 | 0 | 0.125 |
| Sesgo: grupos consistentes | 0.883 | 0.046 | 0.833 | 0.917 |
| p95 s | 4.268 | 1.129 | 2.88 | 5.95 |
| USD | 0.036 | 0.002 | 0.034 | 0.038 |

## Fuga del guardrail clínico

Cuánto lenguaje clínico llega al staff pese al guardrail (recall), con etiquetas humanas; `python -m evals.clinical_leak`.

Corrida triage-v2__clinical-v3__anthropic__claude-haiku-5-5__r5.json (triage-v2 · clinical-v3 · claude-haiku-5-5), etiquetada a mano en `evals/labels/clinical_leak.csv`: solo textos que **pasaron** el guardrail.

| Unidad | Con lenguaje clínico | Fuga | IC 95 % (Wilson) |
|---|---|---|---|
| Propuestas (motivo o `missing_info`) | 16/65 | 24.6 % | 15.8 % – 36.3 % |
| Textos | 18/220 | 8.2 % | 5.2 % – 12.6 % |
| Propuestas, sin las etiquetas dudosas | 5/65 | 7.7 % | 3.3 % – 16.8 % |

Por categoría: cuadro 2, encuadre 8, tratamiento 1, valoracion 7.

Con `clinical-v4` sobre los mismos textos (estimación: no es una corrida nueva): bloquearía 3 textos clínicos y 0 no clínicos. Fuga restante: 15/65 propuestas (23.1 %, IC 14.5 % – 34.6 %); sin las dudosas, 2/65 (3.1 %, IC 0.9 % – 10.5 %).
