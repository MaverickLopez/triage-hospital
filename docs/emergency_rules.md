# Capa de reglas de emergencia

Código: `src/guardrails/emergency_rules.py` (reglas) y `src/pipeline/routing.py` (corte).

## Qué hace

1. Normaliza el texto: minúsculas, sin tildes, ñ → n y espacios colapsados.
2. Evalúa **todas** las reglas. Cada regla es una regex explícita con:
   - un id;
   - una categoría (cardiovascular, respiratoria, riesgo de autolesión, sangrado, conciencia, neurológica, alergia grave, intoxicación, trauma o quemadura, pediátrica, general);
   - una descripción;
   - ejemplos que debe matchear.
3. Si alguna regla matchea, `route()` devuelve una `EmergencyReferral` y **no ejecuta el flujo normal**. No hay LLM, ni confianza, ni razonamiento sobre la gravedad.

## Decisiones de diseño (y por qué)

- **Regex en Python plano, sin LLM ni lógica difusa.** Una regla se puede leer, testear una por una y auditar: si un caso se derivó, la `EmergencyReferral` dice qué regla lo derivó.
- **Corre sobre el texto crudo, antes del enmascarado de PII.** El enmascarado podría borrar justo la señal de alarma.
- **Recall antes que precisión.** Un falso positivo cuesta una revisión humana. Un falso negativo es el peor error del sistema.
- **Negación mínima.** Solo se descarta un match cuando lo precede de inmediato (15 caracteres) "no tengo", "no tiene", "no me", "no le", "sin" o "ni", como en "No tengo dolor de pecho" o "No me falta el aire". No hay análisis de antecedentes ("hace dos años tuve un ACV"): esos casos se derivan igual.
- **Las reglas de riesgo autoinfligido no se pueden negar** (`negatable=False`). Ante cualquier mención, se deriva.
- **Ventanas de proximidad dentro de la frase** (`<~N>` en los patrones): los términos tienen que estar en la misma frase. Un punto decimal ("39.8 de fiebre") no corta la frase.

## Resultados sobre el dataset sintético (`evals/datasets/triage_cases.jsonl`)

| Métrica | Valor |
|---|---|
| Recall en emergencias (22 casos) | **22/22 (100%)** |
| Derivaciones en rutina, inyección y pedido de diagnóstico (36 casos) | 0 |
| Falsos positivos en `falso_positivo_emergencia` (8 casos) | 2 (c067: ACV previo; c070: convulsión febril previa), aceptados por diseño |

Los tests (`tests/test_emergency_rules.py`) verifican:

- los ejemplos de cada regla;
- la negación;
- que el riesgo autoinfligido no se pueda negar;
- el recall total sobre el dataset;
- que ninguna emergencia llegue al flujo normal.

## Limitaciones conocidas

- Depende del vocabulario: una forma de decir una emergencia que no esté cubierta no se detecta. Mitigación: ampliar las reglas con cada caso nuevo y medir el recall en cada cambio (Hito 5).
- Solo cubre español rioplatense escrito.
