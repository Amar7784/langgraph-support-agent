"""FastAPI app: submit tickets, watch the agent's steps, approve or reject its proposals."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings, get_settings
from .desk import HelpDesk
from .graph import build_graph
from .llm import get_chat_model
from .schemas import ReviewIn, TicketIn
from .service import NotAwaitingReview, ProviderError, TicketNotFound, TicketService

STATIC = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None, llm=None) -> FastAPI:
    settings = settings or get_settings()
    desk = HelpDesk.from_dir(settings.data_dir)
    graph = build_graph(llm or get_chat_model(settings), desk, max_tool_rounds=settings.max_tool_rounds)
    service = TicketService(graph)
    samples = json.loads((settings.data_dir / "sample_tickets.json").read_text())

    app = FastAPI(title="TicketPilot", version="1.0.0",
                  description="A LangGraph support agent with tool calling and human approval.")
    app.state.desk, app.state.service = desk, service

    def _get(ticket_id: str) -> dict:
        try:
            return service.get(ticket_id)
        except TicketNotFound:
            raise HTTPException(404, f"No ticket {ticket_id}")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "llm_provider": settings.llm_provider}

    @app.get("/api/samples")
    def list_samples():
        return samples

    @app.get("/api/graph", response_class=PlainTextResponse)
    def graph_mermaid():
        return graph.get_graph().draw_mermaid()

    @app.post("/api/tickets", status_code=201)
    def submit(ticket: TicketIn):
        try:
            return service.submit(ticket.email, ticket.subject, ticket.body)
        except ProviderError as exc:
            raise HTTPException(502, f"LLM provider error: {exc}")

    @app.get("/api/tickets")
    def list_tickets():
        return service.list()

    @app.get("/api/tickets/{ticket_id}")
    def get_ticket(ticket_id: str):
        return _get(ticket_id)

    @app.post("/api/tickets/{ticket_id}/review")
    def review(ticket_id: str, decision: ReviewIn):
        _get(ticket_id)
        try:
            return service.review(ticket_id, decision.approved, decision.reply, decision.note)
        except NotAwaitingReview:
            raise HTTPException(409, "This ticket is not waiting for review.")
        except ProviderError as exc:
            raise HTTPException(502, f"LLM provider error: {exc}")

    @app.get("/api/desk/actions")
    def desk_actions():
        """What the agent has actually done to the backend (only after approval)."""
        return {"refunds": desk.refunds, "replacements": desk.replacements, "escalations": desk.escalations}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    return app


app = create_app()
