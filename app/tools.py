"""Read-only tools the agent may call. Anything that changes data (refunds, replacements,
escalations) is deliberately NOT a tool: it only runs after a human approves it."""

import json

from langchain_core.tools import BaseTool, tool

from .desk import HelpDesk


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def make_tools(desk: HelpDesk) -> list[BaseTool]:
    @tool
    def lookup_customer(email: str) -> str:
        """Look up a customer's profile (name, plan, customer since) by email address."""
        c = desk.customer(email)
        return _dump(c if c else {"error": f"No customer with email {email}"})

    @tool
    def list_orders(email: str) -> str:
        """List a customer's orders, newest first. Use when the ticket doesn't mention an order ID."""
        return _dump(desk.orders_for(email))

    @tool
    def get_order(order_id: str) -> str:
        """Get one order by ID (e.g. ORD-1042): item, total, status, dates and tracking."""
        o = desk.order(order_id)
        return _dump(o if o else {"error": f"No order {order_id}"})

    @tool
    def check_refund_eligibility(order_id: str, damaged: bool = False) -> str:
        """Check the refund policy for an order. Set damaged=true if the item arrived broken or defective."""
        return _dump(desk.refund_eligibility(order_id, damaged))

    @tool
    def search_help_center(query: str) -> str:
        """Search help center articles (policies, shipping, billing, login help). Returns the best matches."""
        return _dump(desk.search_articles(query))

    return [lookup_customer, list_orders, get_order, check_refund_eligibility, search_help_center]
