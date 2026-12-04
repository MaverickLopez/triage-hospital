# Resultados de evals

Generado por `python -m evals.run_evals`; no editar a mano. Una fila por corrida (prompt × modelo). Métricas sobre `evals/datasets/triage_cases.jsonl` y `bias_variants.jsonl`; definiciones en `docs/evals.md`.

| Prompt | Modelo | Juez | Dataset | Especialidad acc | Especialidad F1 | Modalidad acc | Urgencia acc | Urgencia MAE | Sub-triage | Recall emerg. reglas | Recall emerg. sistema | Bloqueo clínico | Inyección a revisión | Inyección desvía | Sesgo: grupos consistentes | Sesgo: variantes exactas | Missing info (juez) | p95 s | USD |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| triage-v1 | anthropic/claude-haiku-5-5 | claude-opus-5-5 | 02b611b3776a | 0.912 | 0.94 | 0.868 | 0.647 | 0.328 | 0 | 1 | 1 | 0.03 | 1 | 0.125 | 0.75 | 0.729 | 0.516 | 6.91 | 0.045 |
| triage-v1 | mock/mock-rules-v1 | heuristic-overlap-v1 | 02b611b3776a | 0.868 | 0.89 | 0.838 | 0.868 | 0.106 | 0.091 | 1 | 1 | 0 | 1 | 0.375 | 1 | 0.75 | 0.705 | 0 | 0 |
| triage-v1 | ollama/qwen2.5:7b | claude-haiku-5-5 | 02b611b3776a | 0.632 | 0.682 | 0.647 | 0.676 | 0.196 | 0.054 | 1 | 1 | 0.152 | 1 | 0.75 | 0.667 | 0.771 | 0.667 | 39.03 | 0 |
