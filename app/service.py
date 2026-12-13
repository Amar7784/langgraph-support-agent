"""Runs tickets through the graph and turns graph state into API responses."""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone

from langgraph.types import Command

from .graph import tool_steps


class ProviderError(RuntimeError):
    """The LLM provider failed (bad key, timeout, rate limit...)."""


class TicketNotFound(KeyError):
    pass


class NotAwaitingReview(RuntimeError):
    pass


class TicketService:
    def __init__(self, graph):
        self.graph = graph
        self._created: dict[str, str] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _config(ticket_id: str) -> dict:
        return {"configurable": {"thread_id": ticket_id}}

    def _run(self, payload, ticket_id: str) -> None:
        try:
            self.graph.invoke(payload, self._config(ticket_id))
        except (ValueError, TypeError):
            raise
        except Exception as exc:  # network / auth / rate-limit errors from the provider SDKs
            raise ProviderError(f"{type(exc).__name__}: {exc}") from exc

    def submit(self, email: str, subject: str, body: str) -> dict:
        ticket_id = "T-" + uuid.uuid4().hex[:6].upper()
        ticket = {"ticket_id": ticket_id, "email": email.strip().lower(), "subject": subject.strip(), "body": body.strip()}
        self._created[ticket_id] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._run({"ticket": ticket}, ticket_id)
        return self.get(ticket_id)

    def review(self, ticket_id: str, approved: bool, reply: str | None = None, note: str | None = None) -> dict:
        with self._lock:
            if self.get(ticket_id)["status"] != "awaiting_review":
                raise NotAwaitingReview(ticket_id)
            self._run(Command(resume={"approved": approved, "reply": reply, "note": note}), ticket_id)
        return self.get(ticket_id)

    def get(self, ticket_id: str) -> dict:
        if ticket_id not in self._created:
            raise TicketNotFound(ticket_id)
        snap = self.graph.get_state(self._config(ticket_id))
        v = snap.values
        if "human_review" in snap.next:
            status = "awaiting_review"
        elif v.get("outcome"):
            status = v["outcome"]["status"]
        else:
            status = "processing"
        return {
            "ticket_id": ticket_id,
            "created_at": self._created[ticket_id],
            "status": status,
            "ticket": v.get("ticket"),
            "triage": v.get("triage"),
            "steps": tool_steps(v.get("messages", [])),
            "proposal": v.get("proposal"),
            "review": v.get("review"),
            "outcome": v.get("outcome"),
        }

    def list(self) -> list[dict]:
        out = []
        for tid in reversed(list(self._created)):
            t = self.get(tid)
            out.append({"ticket_id": tid, "created_at": t["created_at"], "status": t["status"],
                        "subject": t["ticket"]["subject"], "email": t["ticket"]["email"],
                        "category": (t["triage"] or {}).get("category"),
                        "priority": (t["triage"] or {}).get("priority")})
        return out
