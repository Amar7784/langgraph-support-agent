"""A deterministic, offline stand-in for a real LLM.

It plays the same three roles a real model plays in the graph (triage with structured output,
tool calling, resolution with structured output) using simple rules, so the whole agent, the API,
the UI and the tests run with no API key and no network. Swap LLM_PROVIDER to use a real model.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from .schemas import Resolution, Triage

ORDER_ID = re.compile(r"\bORD-\d{3,}\b", re.I)
DAMAGE_WORDS = ("broken", "damaged", "defective", "cracked", "smashed")

KEYWORDS = [
    ("billing", ("charged twice", "double charged", "duplicate charge", "chargeback", "invoice", "billing")),
    ("refund", ("refund", "money back", "return", *DAMAGE_WORDS)),
    ("account", ("password", "log in", "login", "sign in", "locked", "reset")),
    ("shipping", ("where is", "tracking", "delivery", "arrive", "shipped", "late", "haven't got")),
    ("technical", ("error", "bug", "crash", "not working")),
]
PLANS = {
    "refund": ["Look up the customer", "Find the order", "Check refund eligibility under the policy", "Read the refund policy"],
    "shipping": ["Look up the customer", "Find the order and its tracking status", "Read the shipping policy"],
    "billing": ["Look up the customer", "Find the order and its charges", "Read the billing policy"],
    "account": ["Look up the customer", "Find the help article for the login problem"],
    "technical": ["Look up the customer", "Search the help center for the error"],
    "other": ["Look up the customer", "Search the help center"],
}
KB_QUERIES = {
    "refund": "refund policy damaged return window",
    "shipping": "shipping tracking package late",
    "billing": "charged twice duplicate charge dispute",
    "account": "password reset login email",
}


def classify(text: str) -> tuple[str, str]:
    t = text.lower()
    category = next((cat for cat, words in KEYWORDS if any(w in t for w in words)), "other")
    if any(w in t for w in ("chargeback", "dispute", "fraud", "lawyer", "legal")):
        priority = "urgent"
    elif category in ("refund", "billing") or any(w in t for w in ("asap", "unacceptable", "disappointing")):
        priority = "high"
    elif t.startswith(("how do", "question")):
        priority = "low"
    else:
        priority = "normal"
    return category, priority


def _field(text: str, name: str) -> str:
    m = re.search(rf"^{name}:\s*(.+)$", text, re.M)
    return m.group(1).strip() if m else ""


def _money(x: float) -> str:
    return f"${x:,.2f}"


def _day(iso: str | None) -> str:
    if not iso:
        return "soon"
    d = date.fromisoformat(iso)
    return f"{d:%B} {d.day}, {d.year}"


class MockChatModel(BaseChatModel):
    """Rule-based chat model. Supports bind_tools() and with_structured_output()."""

    bound_tools: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "mock"

    def bind_tools(self, tools, **kwargs: Any):
        names = [getattr(t, "name", None) or t.__name__ for t in tools]
        return self.model_copy(update={"bound_tools": names})

    def with_structured_output(self, schema, **kwargs: Any):
        def run(inp) -> BaseModel:
            messages = self._convert_input(inp).to_messages()
            if schema is Triage:
                return self._triage(messages)
            if schema is Resolution:
                return self._resolve(messages)
            raise NotImplementedError(f"Mock model has no rule for {schema}")

        return RunnableLambda(run)

    # ---------- role 1: triage ----------
    def _triage(self, messages: list[BaseMessage]) -> Triage:
        text = messages[-1].content
        subject = _field(text, "Subject")
        category, priority = classify(text)
        return Triage(
            category=category,
            priority=priority,
            summary=f"{category.capitalize()} request: {subject}",
            plan=PLANS[category],
        )

    # ---------- role 2: tool calling ----------
    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        context = next(m.content for m in messages if isinstance(m, HumanMessage))
        email = _field(context, "From")
        category = _field(context, "category") or "other"
        ticket_part = context.split("TRIAGE")[0]
        mentioned = ORDER_ID.findall(ticket_part)
        damaged = any(w in ticket_part.lower() for w in DAMAGE_WORDS)
        done = {m.name: m.content for m in messages if isinstance(m, ToolMessage)}

        def order_from_list() -> str | None:
            orders = json.loads(done.get("list_orders", "[]"))
            return orders[0]["order_id"] if orders else None

        plan: list[tuple[str, dict]] = [("lookup_customer", {"email": email})]
        if mentioned:
            plan.append(("get_order", {"order_id": mentioned[0].upper()}))
        elif category in ("refund", "shipping", "billing"):
            plan.append(("list_orders", {"email": email}))
        if category == "refund":
            oid = mentioned[0].upper() if mentioned else order_from_list()
            if oid:
                plan.append(("check_refund_eligibility", {"order_id": oid, "damaged": damaged}))
        subject = _field(context, "Subject")
        plan.append(("search_help_center", {"query": KB_QUERIES.get(category, subject)}))

        for name, args in plan:
            if name not in done and (not self.bound_tools or name in self.bound_tools):
                call = {"name": name, "args": args, "id": f"call_{len(done) + 1}_{name}", "type": "tool_call"}
                return ChatResult(generations=[ChatGeneration(message=AIMessage(content="", tool_calls=[call]))])
        summary = f"Investigation complete: ran {len(done)} tools for this {category} ticket."
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=summary))])

    # ---------- role 3: resolution ----------
    def _resolve(self, messages: list[BaseMessage]) -> Resolution:
        block = re.search(r"```json\n(.*?)\n```", messages[-1].content, re.S)
        data = json.loads(block.group(1))
        ticket, triage = data["ticket"], data["triage"]
        found: dict[str, Any] = {}
        for f in data["findings"]:
            found.setdefault(f["tool"], f["result"])
        customer = found.get("lookup_customer") or {}
        first = (customer.get("name") or "there").split()[0]
        order = found.get("get_order") or (found.get("list_orders") or [None])[0] or {}
        sign = "\n\nBest,\nSupport team"
        hello = f"Hi {first},\n\n"
        category = triage["category"]

        if category == "refund" and order:
            elig = found.get("check_refund_eligibility") or {}
            if elig.get("eligible"):
                damaged = elig.get("window_days", 30) > 30
                sorry = f"I'm sorry your {order['item']} arrived damaged. " if damaged else ""
                keep = " You don't need to send it back." if damaged else ""
                return Resolution(
                    action="refund", order_id=order["order_id"], amount=elig["max_refund"],
                    reply=f"{hello}{sorry}I've refunded {_money(elig['max_refund'])} for order {order['order_id']} "
                          f"to your original payment method. It should show within 5 to 7 business days.{keep}{sign}",
                    rationale=f"Policy check passed: {elig.get('reason')} Full refund of the order total.",
                )
            return Resolution(
                action="none", order_id=order["order_id"],
                reply=f"{hello}Thanks for reaching out. Order {order['order_id']} ({order['item']}) was delivered on "
                      f"{_day(order['delivered_on'])}, which is outside our 30-day return window, so I can't refund it. "
                      f"It's still covered by the 1-year warranty: if anything goes wrong with it, we'll repair it free, "
                      f"shipping included.{sign}",
                rationale=f"Not refundable: {elig.get('reason', 'no eligibility result')}",
            )

        if category == "billing":
            dup = order.get("charges", 1) > 1 or "twice" in ticket["body"].lower()
            what = f"order {order['order_id']} ({order['item']})" if order else "your recent order"
            return Resolution(
                action="escalate", team="billing", order_id=order.get("order_id"),
                reply=f"{hello}I'm sorry about the duplicate charge for {what}. I've passed this to our billing team "
                      f"as a priority, and they'll reverse the extra charge within 2 business days. You don't need "
                      f"to contact your bank; we'll confirm by email once it's done.{sign}",
                rationale=("Order shows 2 charges; " if dup else "")
                + "billing policy says duplicate charges and dispute mentions go to the billing team the same day.",
            )

        if category == "shipping" and order:
            if order["status"] == "in_transit":
                body = (f"Good news: order {order['order_id']} ({order['item']}) is on its way. The tracking number "
                        f"is {order['tracking']} and it's expected on {_day(order.get('estimated_delivery'))}.")
            else:
                body = (f"Our records show order {order['order_id']} ({order['item']}) was delivered on "
                        f"{_day(order['delivered_on'])}. If you can't find it, reply and I'll open a carrier trace.")
            return Resolution(action="none", order_id=order["order_id"], reply=f"{hello}{body}{sign}",
                              rationale=f"Order status is {order['status']}; tracking info answers the question.")

        articles = found.get("search_help_center") or []
        if articles:
            steps = " ".join(articles[0]["content"].split("\n")[:3])
            return Resolution(action="none", reply=f"{hello}Sorry for the trouble. {steps}{sign}",
                              rationale=f"Answered from help article '{articles[0]['title']}'.")
        return Resolution(action="escalate", team="technical",
                          reply=f"{hello}Thanks for the details. I've passed your request to our specialist team and "
                                f"they'll get back to you within one business day.{sign}",
                          rationale="No help article matched; needs a specialist.")
