"""A small in-memory help desk backend: customers, orders, help articles and the actions support can take.

In a real deployment these methods would call your CRM, order system and billing API.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import count
from pathlib import Path

REFUND_WINDOW_DAYS = 30
DAMAGED_WINDOW_DAYS = 60
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {
    "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "is", "it", "my", "i", "me",
    "was", "be", "can", "you", "your", "with", "this", "that", "not", "but", "have", "has", "do",
}


def _tokens(text: str) -> set[str]:
    return {t for t in _WORD.findall(text.lower()) if t not in _STOP and len(t) > 1}


@dataclass
class Article:
    slug: str
    title: str
    body: str


@dataclass
class HelpDesk:
    customers: dict[str, dict]
    orders: dict[str, dict]
    articles: list[Article]
    today: date = field(default_factory=date.today)
    refunds: list[dict] = field(default_factory=list)
    replacements: list[dict] = field(default_factory=list)
    escalations: list[dict] = field(default_factory=list)
    _ids: count = field(default_factory=lambda: count(1))

    # ---------- loading ----------
    @classmethod
    def from_dir(cls, data_dir: Path, today: date | None = None) -> "HelpDesk":
        today = today or date.today()
        customers = {c["email"].lower(): c for c in json.loads((data_dir / "customers.json").read_text())}
        orders = {}
        for raw in json.loads((data_dir / "orders.json").read_text()):
            o = dict(raw)
            o["ordered_on"] = (today - timedelta(days=o.pop("ordered_days_ago"))).isoformat()
            delivered = o.pop("delivered_days_ago")
            o["delivered_on"] = (today - timedelta(days=delivered)).isoformat() if delivered is not None else None
            if o.get("eta_days") is not None:
                o["estimated_delivery"] = (today + timedelta(days=o.pop("eta_days"))).isoformat()
            orders[o["order_id"]] = o
        articles = []
        for path in sorted((data_dir / "kb").glob("*.md")):
            text = path.read_text().strip()
            title, _, body = text.partition("\n")
            articles.append(Article(path.stem, title.lstrip("# ").strip(), body.strip()))
        return cls(customers, orders, articles, today)

    # ---------- reads (exposed to the agent as tools) ----------
    def customer(self, email: str) -> dict | None:
        return self.customers.get(email.strip().lower())

    def order(self, order_id: str) -> dict | None:
        return self.orders.get(order_id.strip().upper())

    def orders_for(self, email: str) -> list[dict]:
        found = [o for o in self.orders.values() if o["email"] == email.strip().lower()]
        return sorted(found, key=lambda o: o["ordered_on"], reverse=True)

    def search_articles(self, query: str, k: int = 2) -> list[dict]:
        q = _tokens(query)
        scored = []
        for a in self.articles:
            title_hits = len(q & _tokens(a.title))
            body_hits = len(q & _tokens(a.body))
            score = 2 * title_hits + body_hits
            if score:
                scored.append((score, a))
        scored.sort(key=lambda s: -s[0])
        return [{"slug": a.slug, "title": a.title, "content": a.body, "score": s} for s, a in scored[:k]]

    def refund_eligibility(self, order_id: str, damaged: bool = False) -> dict:
        o = self.order(order_id)
        if o is None:
            return {"order_id": order_id, "eligible": False, "reason": "Order not found."}
        if o["delivered_on"] is None:
            return {
                "order_id": o["order_id"], "eligible": False, "max_refund": 0.0,
                "reason": f"Order is '{o['status']}', not delivered yet. Check for a duplicate charge or cancel instead.",
            }
        days = (self.today - date.fromisoformat(o["delivered_on"])).days
        window = DAMAGED_WINDOW_DAYS if damaged else REFUND_WINDOW_DAYS
        eligible = days <= window
        reason = (
            f"Delivered {days} days ago, inside the {window}-day "
            f"{'damaged-item' if damaged else 'return'} window."
            if eligible
            else f"Delivered {days} days ago, outside the {window}-day "
            f"{'damaged-item' if damaged else 'return'} window. Warranty repair is still available."
        )
        return {
            "order_id": o["order_id"], "eligible": eligible, "days_since_delivery": days,
            "window_days": window, "max_refund": o["total"] if eligible else 0.0, "reason": reason,
        }

    # ---------- writes (never exposed to the LLM; only run after a human approves) ----------
    def issue_refund(self, order_id: str, amount: float) -> dict:
        o = self.order(order_id)
        if o is None:
            raise ValueError(f"Unknown order {order_id}")
        if amount <= 0 or amount > o["total"]:
            raise ValueError(f"Refund amount {amount} is not between 0 and the order total {o['total']}")
        rec = {"refund_id": f"RF-{next(self._ids):04d}", "order_id": o["order_id"], "amount": round(amount, 2)}
        self.refunds.append(rec)
        return rec

    def send_replacement(self, order_id: str) -> dict:
        o = self.order(order_id)
        if o is None:
            raise ValueError(f"Unknown order {order_id}")
        rec = {"replacement_id": f"RP-{next(self._ids):04d}", "order_id": o["order_id"], "item": o["item"]}
        self.replacements.append(rec)
        return rec

    def escalate(self, team: str, summary: str) -> dict:
        rec = {"escalation_id": f"ES-{next(self._ids):04d}", "team": team, "summary": summary}
        self.escalations.append(rec)
        return rec
