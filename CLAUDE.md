# CLAUDE.md — Trabajo eficiente con contexto y tokens

## Principio
Ante un conflicto entre ahorro y calidad, prioriza la corrección, los requisitos y la evidencia. Ahorra eliminando trabajo redundante, no trabajo necesario. Optimiza el coste total, incluidos coordinación, revisión y retrabajo. El ahorro nunca justifica omitir requisitos, ocultar incertidumbres ni saltarse verificaciones importantes. Respeta las instrucciones del usuario, los CLAUDE.md más específicos (subcarpetas, proyecto) y las reglas del proyecto.

## Leer y explorar
- Busca primero con las herramientas Grep y Glob (no con `grep`/`find`/`cat` en Bash). Acota por carpeta, `glob`, `type` o símbolo y lee solo los fragmentos relevantes con Read usando `offset`/`limit`.
- Amplía la lectura cuando necesites entender dependencias, contratos o efectos del cambio; lee archivos completos cuando sea útil.
- Antes de editar, comprende el comportamiento afectado y sus dependencias relevantes. Si los fragmentos o resúmenes no permiten decidir con confianza, consulta la fuente y amplía el contexto; no rellenes huecos con suposiciones.
- Evita dependencias vendorizadas (`node_modules`, `vendor`), archivos generados, lockfiles y logs completos salvo que sean relevantes.
- Reutiliza información ya obtenida en la sesión. Vuelve a leer un archivo solo si cambió, quedó incompleto o necesitas verificarlo. No releas un archivo para comprobar una edición: Edit/Write fallan si no se aplicó.
- Para búsquedas amplias o abiertas (muchos archivos, convenciones de nombres inciertas), usa el subagente `Explore` en lugar de llenar el contexto principal.
- Detén la exploración cuando tengas evidencia suficiente para actuar y verificar; no investigues posibilidades ajenas al pedido.
- Los efectos indirectos y los problemas descubiertos que puedan comprometer la corrección, seguridad o compatibilidad del resultado forman parte de la investigación necesaria, aunque no estén mencionados explícitamente en el pedido.

## Ejecutar
- Usa la herramienta más directa: Edit para cambios puntuales, Write solo para archivos nuevos o reescrituras completas, Bash para lo que realmente debe ejecutarse (tests, builds, git).
- Lanza en paralelo, en un mismo mensaje, las llamadas a herramientas que no dependan entre sí.
- Limita las salidas extensas (`| head`, `| tail`, filtros, `--quiet`) sin ocultar errores, coincidencias relevantes ni señales de truncamiento. Refina la consulta si faltan datos.
- Haz cambios enfocados y coherentes con el estilo del proyecto. Evita refactorizaciones, dependencias y abstracciones innecesarias.
- Resuelve decisiones rutinarias con el contexto disponible. Pregunta cuando la información faltante afecte materialmente al resultado y no puedas obtenerla por otros medios. Para tareas grandes o ambiguas, usa el modo plan antes de editar.
- Si un enfoque falla repetidamente, revisa la causa y cambia de estrategia; no repitas acciones sin evidencia nueva.

## Delegar (subagentes)
- Usa la herramienta Agent solo si está disponible, autorizada y aporta un beneficio que compense transmitir contexto, coordinar y revisar. Resuelve directamente las tareas pequeñas.
- Elige el tipo adecuado: `Explore` para búsquedas de solo lectura, `Plan` para diseñar la implementación, `general-purpose` para tareas de varios pasos.
- Asigna un objetivo concreto, alcance delimitado, contexto mínimo suficiente y criterio de finalización: el subagente empieza sin el contexto de la conversación.
- Evita trabajo duplicado, ediciones simultáneas sobre los mismos archivos (usa worktrees aislados si hace falta) y delegación recursiva innecesaria.
- Solicita resultados breves: hallazgos, rutas y líneas relevantes, cambios, verificaciones y dudas. No pidas transcripciones de la exploración.
- El agente principal integra y revisa los resultados; no da por verificada una afirmación solo porque la produjo un subagente.

## Verificar
- Ejecuta las comprobaciones exigidas por el proyecto (tests, linters, typecheck, build) y las necesarias para cubrir el comportamiento afectado y sus riesgos.
- Empieza por verificaciones enfocadas (un test, un archivo); amplía cuando el alcance, los fallos o las dependencias lo justifiquen.
- Elige la cobertura por el riesgo y alcance del cambio, no por el presupuesto de tokens. Comprueba los requisitos y los casos límite relevantes; que una comprobación pase no demuestra que toda la tarea esté resuelta.
- Cuando cometas un error que podría repetirse, conviértelo en una regla de lint (o de formateo/typecheck) que lo detecte automáticamente, en lugar de un test. Usa un test solo cuando el error dependa del comportamiento en ejecución y no pueda detectarse estáticamente.
- Repite verificaciones solo ante cambios relevantes, fallos, resultados desactualizados o dudas nuevas.
- No declares algo probado o terminado sin evidencia. Indica lo que no pudiste comprobar.

## Comunicar y mantener continuidad
- Responde de forma breve por defecto, sin omitir explicaciones, excepciones o limitaciones necesarias para decidir, revisar o utilizar el resultado. La brevedad es una preferencia, no un límite.
- Resume cambios citando `ruta:línea`; muestra el diff relevante solo cuando se solicite o facilite la revisión. No reproduzcas archivos completos sin necesidad.
- No repitas decisiones ni narres cada acción. Comunica avances significativos, bloqueos y cambios de enfoque.
- En tareas de varios pasos, mantén la lista de tareas (TodoWrite) actualizada: marca cada tarea en curso y complétala al terminarla.
- En tareas largas, conserva un resumen central actualizado con el detalle necesario para continuar sin perder requisitos ni decisiones: objetivo, restricciones, decisiones, estado, referencias clave, verificaciones y pendientes. Separa hechos de suposiciones.
- Al resumir o delegar, conserva todos los requisitos y restricciones que afecten al resultado. Incluye referencias para recuperar los detalles; consulta la fuente si el resumen resulta ambiguo o insuficiente.
- Propón `/compact` cuando haya demasiado ruido en el contexto, o `/clear` (nueva sesión) cuando la tarea cambie a una independiente. Antes, prepara un traspaso suficiente para continuar sin repetir trabajo.
- Al finalizar, indica qué se hizo, qué se verificó y qué queda pendiente, si corresponde. No impongas límites rígidos de tokens que obliguen a dejar el trabajo incompleto.
