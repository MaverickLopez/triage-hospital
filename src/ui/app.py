"""UI de aprobación (FastAPI + Jinja2 + HTMX 2.0.11).

`python -m src.cli ui` -> http://127.0.0.1:8000. Funciona sin JavaScript (formularios
con redirect); HTMX solo reemplaza la tarjeta decidida sin recargar la página.

Solo escucha en localhost y no tiene login: es una herramienta local de demo (ver
limitaciones en `docs/approval.md`). Muestra solo texto enmascarado.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from src.config import Settings, get_settings
from src.integrations.base import CalendarConnector, IntegrationError
from src.integrations.factory import build_calendar
from src.models import Modality, Specialty, Urgency
from src.pipeline.approval import ApprovalService, Classification, DecisionError
from src.pipeline.store import ResultStore
from src.pipeline.triage import ManualReview, Proposal, ProposalStatus, ReviewQueue

TEMPLATES = Jinja2Templates(directory=Path(__file__).parent / "templates")
_BOOKABLE_URGENCIES = [u for u in Urgency if u is not Urgency.DERIVAR_EMERGENCIAS]

NoteField = Annotated[str, Form(max_length=300)]
SpecialtyField = Annotated[Specialty, Form()]
UrgencyField = Annotated[Urgency, Form()]
ModalityField = Annotated[Modality, Form()]


def _options() -> dict[str, object]:
    return {"specialties": list(Specialty), "urgencies": _BOOKABLE_URGENCIES,
            "modalities": list(Modality)}


class _ApprovalUI:
    """Handlers de la UI; `create_app` los registra como rutas."""

    def __init__(self, cfg: Settings, calendar: CalendarConnector | None) -> None:
        self._cfg = cfg
        self._store = ResultStore(cfg.triage_runtime_dir)
        self._calendar = calendar
        self._service: ApprovalService | None = None

    def service(self) -> ApprovalService:
        # La agenda se construye recién al decidir: la UI abre aunque Google no esté
        # autorizado, y el error aparece en la tarjeta.
        if self._service is None:
            calendar = self._calendar or build_calendar(self._cfg)
            self._service = ApprovalService(self._store, calendar)
        return self._service

    def _current(self, request_id: str) -> Proposal | ManualReview | None:
        items: list[Proposal | ManualReview] = [*self._store.proposals(),
                                                *self._store.manual_reviews()]
        return next((i for i in items if i.request_id == request_id), None)

    @staticmethod
    def _respond(request: Request, item: Proposal | ManualReview | None, request_id: str,
                 error: str | None) -> Response:
        if request.headers.get("HX-Request") != "true":
            suffix = f"?error={quote(error)}" if error else ""
            return RedirectResponse(f"/{suffix}", status_code=303)
        context = {"item": item, "request_id": request_id, "error": error, **_options()}
        template = "_proposal.html" if isinstance(item, Proposal) else "_manual.html"
        return TEMPLATES.TemplateResponse(request, template, context)

    def _run(self, request: Request, request_id: str,
             action: Callable[[], Proposal | ManualReview]) -> Response:
        try:
            return self._respond(request, action(), request_id, None)
        except (DecisionError, IntegrationError) as exc:
            return self._respond(request, self._current(request_id), request_id, str(exc))

    def index(self, request: Request, error: str | None = None) -> Response:
        proposals = self._store.proposals()
        pending = [p for p in proposals if p.status is ProposalStatus.PENDIENTE]
        decided = [p for p in proposals if p.status is not ProposalStatus.PENDIENTE]
        decided.sort(key=lambda p: p.decided_at or p.created_at, reverse=True)
        context = {
            "approval": [p for p in pending if p.queue is ReviewQueue.APROBACION],
            "flagged": [p for p in pending if p.queue is ReviewQueue.REVISION_MANUAL],
            "manual": [m for m in self._store.manual_reviews()
                       if m.status is ProposalStatus.PENDIENTE],
            "referrals": self._store.referrals(), "decided": decided[:10],
            "error": error, **_options(),
        }
        return TEMPLATES.TemplateResponse(request, "index.html", context)

    def approve(self, request: Request, request_id: str, note: NoteField = "") -> Response:
        return self._run(request, request_id, lambda: self.service().approve(request_id, note))

    def edit(self, request: Request, request_id: str, specialty: SpecialtyField,
             urgency: UrgencyField, modality: ModalityField, note: NoteField = "") -> Response:
        final = Classification(specialty=specialty, urgency=urgency, modality=modality)
        return self._run(request, request_id,
                         lambda: self.service().edit(request_id, final, note))

    def reject(self, request: Request, request_id: str, note: NoteField = "") -> Response:
        return self._run(request, request_id, lambda: self.service().reject(request_id, note))

    def classify(self, request: Request, request_id: str, specialty: SpecialtyField,
                 urgency: UrgencyField, modality: ModalityField,
                 note: NoteField = "") -> Response:
        final = Classification(specialty=specialty, urgency=urgency, modality=modality)
        return self._run(request, request_id,
                         lambda: self.service().classify_manual(request_id, final, note))

    def reject_manual(self, request: Request, request_id: str,
                      note: NoteField = "") -> Response:
        return self._run(request, request_id,
                         lambda: self.service().reject_manual(request_id, note))


def create_app(settings: Settings | None = None,
               calendar: CalendarConnector | None = None) -> FastAPI:
    ui = _ApprovalUI(settings or get_settings(), calendar)
    app = FastAPI(title="Triage administrativo: aprobación")
    app.add_api_route("/", ui.index, methods=["GET"], response_class=HTMLResponse)
    app.add_api_route("/propuestas/{request_id}/aprobar", ui.approve, methods=["POST"])
    app.add_api_route("/propuestas/{request_id}/editar", ui.edit, methods=["POST"])
    app.add_api_route("/propuestas/{request_id}/rechazar", ui.reject, methods=["POST"])
    app.add_api_route("/revision/{request_id}/clasificar", ui.classify, methods=["POST"])
    app.add_api_route("/revision/{request_id}/rechazar", ui.reject_manual, methods=["POST"])
    return app
