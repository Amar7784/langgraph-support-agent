"""The LangGraph agent: triage -> plan-driven tool loop -> proposed resolution ->
human approval (only when needed) -> execute -> finalize."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph, add_messages
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt

from . import prompts
from .desk import HelpDesk
from .schemas import Resolution, Triage
from .tools import make_tools

ACTIONS_NEEDING_REVIEW = {
    "refund": "Refunds move money.",
    "replacement": "Replacements ship goods at the store's cost.",
    "escalate": "Escalations hand the ticket to another team.",
}


class TicketState(TypedDict, total=False):
    ticket: dict
    created_at: str
    triage: dict
    messages: Annotated[list[AnyMessage], add_messages]
    tool_rounds: int
    proposal: dict
    review: dict
    outcome: dict


def tool_steps(messages: list[AnyMessage]) -> list[dict]:
    """Pair each tool call with its result, in order. Used for the resolution prompt and the API trace."""
    results = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    steps = []
    for m in messages:
        if isinstance(m, AIMessage):
            for call in m.tool_calls:
                res = results.get(call["id"])
                if res is None:
                    continue
                try:
                    parsed: Any = json.loads(res.content)
                except (TypeError, json.JSONDecodeError):
                    parsed = res.content
                steps.append({"tool": call["name"], "args": call["args"], "result": parsed})
    return steps


def policy_flags(proposal: dict, steps: list[dict], ticket: dict) -> list[str]:
    """Deterministic checks on what the LLM proposed. Shown to the human reviewer."""
    flags = []
    action, oid = proposal["action"], proposal.get("order_id")
    orders = {s["result"]["order_id"]: s["result"] for s in steps
              if s["tool"] == "get_order" and isinstance(s["result"], dict) and "order_id" in s["result"]}
    for s in steps:
        if s["tool"] == "list_orders" and isinstance(s["result"], list):
            orders.update({o["order_id"]: o for o in s["result"]})
    if oid and oid in orders and orders[oid]["email"] != ticket["email"].lower():
        flags.append(f"Order {oid} belongs to a different customer.")
    if action == "refund":
        checks = [s["result"] for s in steps if s["tool"] == "check_refund_eligibility"
                  and isinstance(s["result"], dict) and s["result"].get("order_id") == oid]
        if not checks:
            flags.append("No refund eligibility check was run for this order.")
        else:
            elig = checks[-1]
            if not elig.get("eligible"):
                flags.append("The refund policy says this order is not eligible.")
            elif (proposal.get("amount") or 0) > elig.get("max_refund", 0):
                flags.append(f"Amount is above the policy maximum of ${elig['max_refund']:.2f}.")
        if not proposal.get("amount"):
            flags.append("No refund amount was given.")
    return flags


def build_graph(llm: BaseChatModel, desk: HelpDesk, *, max_tool_rounds: int = 6,
                checkpointer: BaseCheckpointSaver | None = None):
    tools = make_tools(desk)
    agent_llm = llm.bind_tools(tools)

    def triage(state: TicketState) -> dict:
        result: Triage = llm.with_structured_output(Triage).invoke(
            [SystemMessage(prompts.TRIAGE_SYSTEM), HumanMessage(prompts.ticket_text(state["ticket"]))]
        )
        t = result.model_dump()
        return {"triage": t, "tool_rounds": 0,
                "messages": [HumanMessage(prompts.agent_context(state["ticket"], t))]}

    def agent(state: TicketState) -> dict:
        reply = agent_llm.invoke([SystemMessage(prompts.AGENT_SYSTEM), *state["messages"]])
        rounds = state.get("tool_rounds", 0) + (1 if reply.tool_calls else 0)
        return {"messages": [reply], "tool_rounds": rounds}

    def after_agent(state: TicketState) -> Literal["tools", "resolve"]:
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and last.tool_calls and state["tool_rounds"] <= max_tool_rounds:
            return "tools"
        return "resolve"

    def resolve(state: TicketState) -> dict:
        steps = tool_steps(state["messages"])
        payload = {"ticket": state["ticket"], "triage": state["triage"], "findings": steps}
        result: Resolution = llm.with_structured_output(Resolution).invoke([
            SystemMessage(prompts.RESOLVE_SYSTEM),
            HumanMessage("Write the resolution for this ticket.\n```json\n"
                         + json.dumps(payload, indent=1, ensure_ascii=False) + "\n```"),
        ])
        proposal = result.model_dump()
        proposal["flags"] = policy_flags(proposal, steps, state["ticket"])
        reasons = []
        if proposal["action"] in ACTIONS_NEEDING_REVIEW:
            reasons.append(ACTIONS_NEEDING_REVIEW[proposal["action"]])
        if state["triage"]["priority"] == "urgent":
            reasons.append("Ticket is urgent.")
        if proposal["flags"]:
            reasons.append("Policy checks raised flags.")
        proposal["needs_review"] = bool(reasons)
        proposal["review_reasons"] = reasons
        return {"proposal": proposal}

    def after_resolve(state: TicketState) -> Literal["human_review", "finalize"]:
        return "human_review" if state["proposal"]["needs_review"] else "finalize"

    def human_review(state: TicketState) -> dict:
        # Pauses the graph. The run is saved by the checkpointer and resumes with
        # Command(resume={"approved": bool, "reply": str | None, "note": str | None}).
        decision = interrupt({"question": "Approve this resolution?", "proposal": state["proposal"]})
        if not isinstance(decision, dict) or not isinstance(decision.get("approved"), bool):
            raise ValueError("Review decision must be a dict with a boolean 'approved'.")
        return {"review": {"approved": decision["approved"],
                           "reply": decision.get("reply") or None,
                           "note": decision.get("note") or None}}

    def after_review(state: TicketState) -> Literal["execute", "finalize"]:
        approved = state["review"]["approved"]
        return "execute" if approved and state["proposal"]["action"] != "none" else "finalize"

    def execute(state: TicketState) -> dict:
        p = state["proposal"]
        try:
            if p["action"] == "refund":
                result = desk.issue_refund(p["order_id"], p["amount"])
            elif p["action"] == "replacement":
                result = desk.send_replacement(p["order_id"])
            else:
                result = desk.escalate(p.get("team") or "support", state["triage"]["summary"])
        except (ValueError, TypeError) as exc:
            return {"outcome": {"status": "failed", "error": str(exc), "action_result": None, "final_reply": None}}
        return {"outcome": {"action_result": result}}

    def finalize(state: TicketState) -> dict:
        outcome = dict(state.get("outcome") or {})
        if outcome.get("status") == "failed":
            return {}
        review = state.get("review")
        if review and not review["approved"]:
            outcome.update(status="rejected", final_reply=None, action_result=None)
        else:
            outcome.update(status="resolved",
                           final_reply=(review or {}).get("reply") or state["proposal"]["reply"])
            outcome.setdefault("action_result", None)
        return {"outcome": outcome}

    g = StateGraph(TicketState)
    g.add_node("triage", triage)
    g.add_node("agent", agent)
    g.add_node("tools", ToolNode(tools))
    g.add_node("resolve", resolve)
    g.add_node("human_review", human_review)
    g.add_node("execute", execute)
    g.add_node("finalize", finalize)
    g.add_edge(START, "triage")
    g.add_edge("triage", "agent")
    g.add_conditional_edges("agent", after_agent)
    g.add_edge("tools", "agent")
    g.add_conditional_edges("resolve", after_resolve)
    g.add_conditional_edges("human_review", after_review)
    g.add_edge("execute", "finalize")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())
