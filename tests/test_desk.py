import json

from app.tools import make_tools


def test_refund_window_and_damaged_override(desk):
    recent = desk.refund_eligibility("ORD-1042")
    assert recent["eligible"] and recent["max_refund"] == 89.0
    old = desk.refund_eligibility("ORD-0977")
    assert not old["eligible"] and old["max_refund"] == 0.0
    # 57 days after delivery: outside the 30-day return window, inside the 60-day damaged window
    assert not desk.refund_eligibility("ORD-1018")["eligible"]
    assert desk.refund_eligibility("ORD-1018", damaged=True)["eligible"]


def test_undelivered_and_unknown_orders_are_not_refundable(desk):
    assert not desk.refund_eligibility("ORD-1051")["eligible"]
    assert desk.refund_eligibility("ORD-9999")["reason"] == "Order not found."


def test_help_center_search_ranks_the_right_article(desk):
    assert desk.search_articles("password reset email")[0]["slug"] == "password-reset"
    assert desk.search_articles("charged twice")[0]["slug"] == "billing-and-charges"


def test_tools_are_read_only_and_return_json(desk):
    tools = {t.name: t for t in make_tools(desk)}
    assert set(tools) == {"lookup_customer", "list_orders", "get_order", "check_refund_eligibility", "search_help_center"}
    assert json.loads(tools["lookup_customer"].invoke({"email": "MAYA.CHEN@example.com"}))["name"] == "Maya Chen"
    assert "error" in json.loads(tools["get_order"].invoke({"order_id": "ORD-0000"}))
    assert not any(name.startswith(("issue", "send", "escalate")) for name in tools)


def test_refund_amount_is_validated(desk):
    import pytest

    with pytest.raises(ValueError):
        desk.issue_refund("ORD-1042", 500)
    assert desk.issue_refund("ORD-1042", 89)["amount"] == 89
