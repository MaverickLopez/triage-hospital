# Aprobación humana y agenda

```bash
python -m src.cli triage      # genera propuestas pendientes
python -m src.cli ui          # http://127.0.0.1:8000
```

## Reglas (`src/pipeline/approval.py`)

| Acción | Agenda | Estado | Feedback |
|---|---|---|---|
| Aprobar | Agenda la sugerencia del modelo | `aprobada` + `event_id` | sí |
| Editar | Agenda la clasificación de la persona | `editada` + `event_id` | sí, con `changed_fields` |
| Rechazar | **No se llama a la agenda** | `rechazada` | sí |
| Clasificar (revisión manual sin sugerencia) | Agenda lo que elige la persona | `editada` | sí |

- Solo se decide sobre pendientes: aprobar dos veces no agenda dos turnos.
- Primero se agenda y después se marca la propuesta: si la agenda falla, la propuesta
  sigue pendiente y el error se ve en la tarjeta.
- Nunca se agenda con urgencia `derivar_emergencias`. La UI deshabilita "Aprobar" y
  la edición solo ofrece rutina/prioritaria. Las emergencias detectadas por reglas
  aparecen en un banner aparte: se derivan por fuera de la agenda.
- El feedback (`feedback.jsonl`, append-only) guarda el texto enmascarado, la
  sugerencia, la clasificación final, qué campos cambió la persona, banderas,
  modelo y versión de prompt. Las notas del staff también pasan por `mask_pii`.

## UI (`src/ui/`)

FastAPI 0.165.1 + Jinja2 + HTMX 2.0.11 (CDN con hash SRI). Sin JavaScript funciona
igual: formularios con redirect. Con HTMX solo se reemplaza la tarjeta decidida.
Tres colas: para aprobar, revisión manual con sugerencia (banderas: baja confianza,
posible inyección, el modelo sugirió emergencia) y revisión manual sin sugerencia
(bloqueo clínico, error del LLM, texto largo).

Limitaciones: escucha solo en `127.0.0.1` y no tiene login ni registro de quién
decidió. Es una herramienta local de demo; un despliegue real necesita
autenticación, auditoría por usuario y CSRF.

Probada a mano en el navegador sobre las propuestas reales de qwen2.5:7b: aprobar q001
y editar q003 (urgencia prioritaria → rutina) crearon 2 turnos; rechazar q005 no tocó
la agenda; los 3 quedaron en el feedback.

## Google Calendar (`src/integrations/google_calendar.py`)

- Primer hueco libre de 30 min en días hábiles de 9 a 17 h desde la mañana siguiente,
  leyendo los eventos del calendario (los marcados "disponible" no bloquean).
- Idempotente: el evento lleva `triage_request_id` como propiedad privada; si ya
  existe uno para la solicitud, lo devuelve en vez de crear otro.
- El evento no lleva datos del paciente: "Turno dermatologia (presencial)", id de
  solicitud y urgencia administrativa.
- Alcance OAuth mínimo: `calendar.events`.
- Tests con `HttpMockSequence` (el mock HTTP oficial de la librería) sobre el
  documento de descubrimiento real de Calendar v3: verifican la consulta de
  idempotencia, el cuerpo del evento y el manejo de errores HTTP.

### Prueba real (la hace el dueño de la cuenta)

1. En Google Cloud Console: crear un proyecto, habilitar **Google Calendar API**,
   configurar la pantalla de consentimiento (modo prueba, con tu usuario como
   tester) y crear un **ID de cliente OAuth de tipo "App de escritorio"**. Descargar
   el JSON.
2. En `.env`:
   ```
   TRIAGE_CALENDAR_BACKEND=google
   TRIAGE_GOOGLE_CALENDAR_ID=primary          # o el id de un calendario de prueba
   TRIAGE_GOOGLE_CREDENTIALS_FILE=credentials.json
   TRIAGE_GOOGLE_TOKEN_FILE=data/runtime/google_token.json
   ```
   (`credentials*.json` y `token*.json` están en `.gitignore`.)
3. `python -m src.cli google-auth` abre el navegador para autorizar.
4. `python -m src.cli triage` y `python -m src.cli ui`: aprobar una propuesta debe
   crear el evento en el calendario; rechazar otra no debe crear nada.

Recomendado: usar un calendario secundario de prueba en lugar de `primary`.

Google descarga las credenciales como `client_secret_….json`: ese nombre también está
en `.gitignore`, pero conviene renombrarlo a `credentials.json`. En modo prueba el
token vence a los 7 días; para renovarlo, repetir el paso 3.

### Resultado (2026-12-05)

Con una cuenta real, un calendario secundario de prueba y la cola de ejemplo
(proveedor mock, sin costo de API):

- `google-auth` pidió solo el permiso de eventos (`calendar.events`) y guardó el token
  en `data/runtime/`.
- Aprobar q002 creó **un** evento: "Turno pediatria (presencial)", lunes 7 de
  diciembre de 9:00 a 9:30 (primer hueco hábil desde el sábado), con la descripción
  "Solicitud: q002 / Urgencia administrativa: prioritaria / Agendado por
  triage-hospital tras aprobación humana." Sin nombre ni texto del paciente.
- Rechazar q003 no creó nada.
- El log y `feedback.jsonl` registraron las dos decisiones, con el id del evento de
  Google en la aprobada.
