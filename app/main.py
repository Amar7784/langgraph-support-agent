"""FastAPI app: submit tickets, watch the agent's steps, approve or reject its proposals."""

from __future__ import annotations

import json
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .auth import check_auth
from .config import Settings, get_settings
from .demo import SESSION_HEADER, RateLimiter, SessionStore, client_ip
from .desk import HelpDesk
from .graph import build_graph
from .llm import get_chat_model
from .persistence import make_checkpointer
from .schemas import ReviewIn, TicketIn
from .service import NotAwaitingReview, ProviderError, TicketNotFound, TicketService

STATIC = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None, llm=None) -> FastAPI:
    settings = settings or get_settings()
    check_auth(settings)
    demo = settings.demo_mode
    model = llm or get_chat_model(settings)

    def make_desk(checkpointer=None) -> tuple[HelpDesk, TicketService]:
        d = HelpDesk.from_dir(settings.data_dir)
        graph = build_graph(model, d, max_tool_rounds=settings.max_tool_rounds, checkpointer=checkpointer)
        return d, TicketService(graph)

    # Demo visitors get throwaway in-memory desks; the shared desk can keep its tickets on disk.
    desk, service = make_desk(None if demo else make_checkpointer(settings.checkpoint_db))
    samples = json.loads((settings.data_dir / "sample_tickets.json").read_text())

    app = FastAPI(title="TicketPilot", version="1.1.0",
                  description="A LangGraph support agent with tool calling and human approval.")
    app.state.desk, app.state.service = desk, service
    sessions = SessionStore(make_desk, settings.demo_session_minutes * 60, settings.demo_max_sessions)
    app.state.sessions = sessions if demo else None
    submit_limit = RateLimiter(settings.demo_tickets_per_minute, 60)
    submit_limit_all = RateLimiter(settings.demo_tickets_per_minute * 15, 60)

    def auth(request: Request) -> None:
        if settings.api_token:
            given = request.headers.get("authorization", "").encode()
            if not secrets.compare_digest(given, f"Bearer {settings.api_token}".encode()):
                raise HTTPException(401, "Missing or wrong API token.")

    api = [Depends(auth)]

    def desk_for(request: Request, create: bool = False) -> tuple[HelpDesk | None, TicketService | None]:
        """Outside the demo: the one shared desk. In the demo: the visitor's private desk, or (None, None)."""
        if not demo:
            return desk, service
        sid = request.headers.get(SESSION_HEADER)
        ws = sessions.get_or_create(sid, client_ip(request, settings)) if create else sessions.get(sid)
        if ws is None:
            if create:
                raise HTTPException(400, "The demo needs a browser session. Please reload the page.")
            return None, None
        return ws.desk, ws.service

    def _get(request: Request, ticket_id: str) -> tuple[TicketService, dict]:
        _, svc = desk_for(request)
        try:
            if svc is None:
                raise TicketNotFound(ticket_id)
            return svc, svc.get(ticket_id)
        except TicketNotFound:
            raise HTTPException(404, f"No ticket {ticket_id}")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "llm_provider": settings.llm_provider,
                "auth": bool(settings.api_token), "demo_mode": demo,
                "demo_session_minutes": settings.demo_session_minutes if demo else None,
                "demo_max_tickets": settings.demo_max_tickets if demo else None,
                "project_url": settings.project_url, "author_name": settings.author_name,
                "author_url": settings.author_url}

    @app.get("/api/samples", dependencies=api)
    def list_samples():
        return samples

    @app.get("/api/graph", response_class=PlainTextResponse, dependencies=api)
    def graph_mermaid():
        return service.graph.get_graph().draw_mermaid()

    @app.post("/api/tickets", status_code=201, dependencies=api)
    def submit(ticket: TicketIn, request: Request):
        if demo and not (submit_limit.allow(client_ip(request, settings)) and submit_limit_all.allow("*")):
            raise HTTPException(429, "Too many tickets in a short time. Please wait a minute and try again.")
        _, svc = desk_for(request, create=True)
        if demo and len(svc.list()) >= settings.demo_max_tickets:
            raise HTTPException(409, f"The demo keeps up to {settings.demo_max_tickets} tickets per visit. "
                                     "Reload the page in a new tab to start over.")
        try:
            return svc.submit(ticket.email, ticket.subject, ticket.body)
        except ProviderError as exc:
            raise HTTPException(502, f"LLM provider error: {exc}")

    @app.get("/api/tickets", dependencies=api)
    def list_tickets(request: Request):
        _, svc = desk_for(request)
        return svc.list() if svc else []

    @app.get("/api/tickets/{ticket_id}", dependencies=api)
    def get_ticket(ticket_id: str, request: Request):
        return _get(request, ticket_id)[1]

    @app.post("/api/tickets/{ticket_id}/review", dependencies=api)
    def review(ticket_id: str, decision: ReviewIn, request: Request):
        svc, _ = _get(request, ticket_id)
        try:
            return svc.review(ticket_id, decision.approved, decision.reply, decision.note)
        except NotAwaitingReview:
            raise HTTPException(409, "This ticket is not waiting for review.")
        except ProviderError as exc:
            raise HTTPException(502, f"LLM provider error: {exc}")

    @app.get("/api/desk/actions", dependencies=api)
    def desk_actions(request: Request):
        """What the agent has actually done to the backend (only after approval)."""
        d, _ = desk_for(request)
        if d is None:
            return {"refunds": [], "replacements": [], "escalations": []}
        return {"refunds": d.refunds, "replacements": d.replacements, "escalations": d.escalations}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    return app


app = create_app()
