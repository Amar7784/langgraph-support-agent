"""Structured outputs the LLM must produce, and the API's request models."""

from typing import Literal

from pydantic import BaseModel, Field

Category = Literal["refund", "shipping", "billing", "account", "technical", "other"]
Priority = Literal["low", "normal", "high", "urgent"]
Action = Literal["none", "refund", "replacement", "escalate"]


class Triage(BaseModel):
    """Classify a support ticket and plan the investigation."""

    category: Category = Field(description="The main topic of the ticket.")
    priority: Priority = Field(description="urgent if the customer mentions a chargeback, bank dispute, fraud or legal action.")
    summary: str = Field(description="One sentence describing what the customer needs.")
    plan: list[str] = Field(description="2 to 5 short investigation steps, in order, using the available tools.")


class Resolution(BaseModel):
    """The proposed resolution for a ticket, based only on what the tools returned."""

    action: Action = Field(description="none, refund, replacement or escalate.")
    order_id: str | None = Field(default=None, description="Order the action applies to, if any.")
    amount: float | None = Field(default=None, description="Refund amount in USD, only for action=refund.")
    team: str | None = Field(default=None, description="Team to escalate to (billing, technical, shipping), only for action=escalate.")
    reply: str = Field(description="The email to send the customer. Friendly, specific, under 120 words, signed 'Support team'.")
    rationale: str = Field(description="One or two sentences for the human reviewer explaining why.")


class TicketIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


class ReviewIn(BaseModel):
    approved: bool
    reply: str | None = Field(default=None, max_length=4000, description="Edited reply to send instead of the draft.")
    note: str | None = Field(default=None, max_length=1000)
