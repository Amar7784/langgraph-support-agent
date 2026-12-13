import pytest
from langchain_core.messages import AIMessage
from langgraph.types import Command

from app.graph import build_graph, policy_flags
from app.mock_llm import MockChatModel, classify
from conftest import SAMPLES, ticket


def cfg(tid):
    return {"configurable": {"thread_id": tid}}


@pytest.mark.parametrize("key,category,priority", [
    ("damaged", "refund", "high"),
    ("tracking", "shipping", "normal"),
    ("double-charge", "billing", "urgent"),
    ("late-refund", "refund", "high"),
    ("password", "account", "normal"),
])
def test_triage(key, category, priority):
    s = SAMPLES[key]
    assert classify(f"{s['subject']} {s['body']}") == (category, priority)


def test_damaged_item_pauses_for_approval_then_refunds(graph, desk):
    out = graph.invoke({"ticket": ticket("damaged")}, cfg("a"))
    assert "__interrupt__" in out
    tools = [c["name"] for m in out["messages"] if isinstance(m, AIMessage) for c in m.tool_calls]
    assert tools == ["lookup_customer", "get_order", "check_refund_eligibility", "search_help_center"]
    p = out["proposal"]
    assert (p["action"], p["order_id"], p["amount"], p["flags"]) == ("refund", "ORD-1042", 89.0, [])
    assert desk.refunds == []  # nothing happens before a human says yes

    final = graph.invoke(Command(resume={"approved": True}), cfg("a"))
    assert final["outcome"]["status"] == "resolved"
    assert final["outcome"]["action_result"]["amount"] == 89.0
    assert len(desk.refunds) == 1


def test_rejection_changes_nothing(graph, desk):
    graph.invoke({"ticket": ticket("damaged")}, cfg("b"))
    final = graph.invoke(Command(resume={"approved": False, "note": "check photos first"}), cfg("b"))
    assert final["outcome"] == {"status": "rejected", "final_reply": None, "action_result": None}
    assert desk.refunds == []


def test_reviewer_can_edit_the_reply(graph):
    graph.invoke({"ticket": ticket("damaged")}, cfg("c"))
    final = graph.invoke(Command(resume={"approved": True, "reply": "Edited reply"}), cfg("c"))
    assert final["outcome"]["final_reply"] == "Edited reply"


def test_tracking_question_resolves_without_approval(graph):
    out = graph.invoke({"ticket": ticket("tracking")}, cfg("d"))
    assert "__interrupt__" not in out
    assert out["outcome"]["status"] == "resolved"
    assert "1Z-5590-PL" in out["outcome"]["final_reply"]


def test_refund_outside_window_is_declined_politely(graph, desk):
    out = graph.invoke({"ticket": ticket("late-refund")}, cfg("e"))
    assert out["proposal"]["action"] == "none"
    assert "warranty" in out["outcome"]["final_reply"]
    assert desk.refunds == []


def test_urgent_billing_dispute_is_escalated_after_approval(graph, desk):
    out = graph.invoke({"ticket": ticket("double-charge")}, cfg("f"))
    assert out["proposal"]["action"] == "escalate" and out["proposal"]["team"] == "billing"
    assert "Ticket is urgent." in out["proposal"]["review_reasons"]
    graph.invoke(Command(resume={"approved": True}), cfg("f"))
    assert desk.escalations[0]["team"] == "billing"


def test_tool_loop_is_capped(desk):
    looping = AIMessage(content="", tool_calls=[{"name": "lookup_customer", "args": {"email": "x@example.com"}, "id": "1"}])

    class Looper(MockChatModel):
        def _generate(self, messages, stop=None, run_manager=None, **kw):
            from langchain_core.outputs import ChatGeneration, ChatResult
            return ChatResult(generations=[ChatGeneration(message=looping.model_copy(update={"id": None}))])

    g = build_graph(Looper(), desk, max_tool_rounds=3)
    out = g.invoke({"ticket": ticket("password")}, cfg("g"))
    assert out["tool_rounds"] == 4 and "proposal" in out  # stopped looping and still produced a resolution


def test_policy_flags_catch_a_bad_refund(desk):
    steps = [{"tool": "get_order", "args": {}, "result": desk.order("ORD-1042")},
             {"tool": "check_refund_eligibility", "args": {}, "result": desk.refund_eligibility("ORD-1042")}]
    too_much = {"action": "refund", "order_id": "ORD-1042", "amount": 500.0}
    assert any("above the policy maximum" in f for f in policy_flags(too_much, steps, {"email": "maya.chen@example.com"}))
    wrong_customer = {"action": "refund", "order_id": "ORD-1042", "amount": 89.0}
    assert any("different customer" in f for f in policy_flags(wrong_customer, steps, {"email": "liam.ortiz@example.com"}))
    no_check = {"action": "refund", "order_id": "ORD-1063", "amount": 59.0}
    assert "No refund eligibility check was run for this order." in policy_flags(no_check, steps, {"email": "x"})
