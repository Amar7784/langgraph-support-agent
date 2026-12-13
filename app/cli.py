"""Run one ticket in the terminal and approve or reject it at the prompt.

    python -m app.cli --sample damaged
    python -m app.cli --email maya.chen@example.com --subject "Broken blender" --body "ORD-1042 arrived cracked"
    python -m app.cli --sample damaged --yes     # approve without asking
"""

import argparse
import json
import textwrap

from .config import get_settings
from .desk import HelpDesk
from .graph import build_graph
from .llm import get_chat_model
from .service import TicketService


def _short(obj, width=90) -> str:
    s = json.dumps(obj, ensure_ascii=False)
    return s if len(s) <= width else s[: width - 3] + "..."


def show(t: dict) -> None:
    tr = t["triage"]
    print(f"\nTicket {t['ticket_id']}  from {t['ticket']['email']}")
    print(f"  Subject : {t['ticket']['subject']}")
    print(f"\n[triage]  category={tr['category']}  priority={tr['priority']}")
    print(f"  {tr['summary']}")
    print("  plan:")
    for i, step in enumerate(tr["plan"], 1):
        print(f"    {i}. {step}")
    print("\n[agent]   tool calls")
    for i, s in enumerate(t["steps"], 1):
        print(f"  {i}. {s['tool']}({_short(s['args'], 60)})")
        print(f"     -> {_short(s['result'])}")
    p = t["proposal"]
    extra = {k: p[k] for k in ("order_id", "amount", "team") if p.get(k) is not None}
    print(f"\n[resolve] action={p['action']} {extra if extra else ''}")
    print(f"  rationale: {p['rationale']}")
    for f in p["flags"]:
        print(f"  FLAG: {f}")
    print("  draft reply:")
    print(textwrap.indent(p["reply"], "    | ", lambda line: True))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", help="key from data/sample_tickets.json")
    ap.add_argument("--email")
    ap.add_argument("--subject")
    ap.add_argument("--body")
    ap.add_argument("--yes", action="store_true", help="approve automatically")
    ap.add_argument("--no", action="store_true", help="reject automatically")
    args = ap.parse_args()

    settings = get_settings()
    if args.sample:
        samples = {s["key"]: s for s in json.loads((settings.data_dir / "sample_tickets.json").read_text())}
        s = samples[args.sample]
        email, subject, body = s["email"], s["subject"], s["body"]
    else:
        if not (args.email and args.subject and args.body):
            ap.error("give --sample, or --email, --subject and --body")
        email, subject, body = args.email, args.subject, args.body

    desk = HelpDesk.from_dir(settings.data_dir)
    service = TicketService(build_graph(get_chat_model(settings), desk, max_tool_rounds=settings.max_tool_rounds))
    print(f"LLM provider: {settings.llm_provider}")
    t = service.submit(email, subject, body)
    show(t)

    if t["status"] == "awaiting_review":
        print("\n[human_review] paused for approval:")
        for r in t["proposal"]["review_reasons"]:
            print(f"  - {r}")
        if args.yes or args.no:
            approved = args.yes
            print(f"  Approve? [y/n] {'y' if approved else 'n'}")
        else:
            approved = input("  Approve? [y/n] ").strip().lower().startswith("y")
        t = service.review(t["ticket_id"], approved)

    o = t["outcome"]
    print(f"\n[done]    status={o['status']}")
    if o.get("action_result"):
        print(f"  action result: {_short(o['action_result'])}")
    if o.get("final_reply"):
        print("  reply sent to customer (simulated)")
    elif o["status"] == "rejected":
        print("  nothing sent; handed to a human agent")


if __name__ == "__main__":
    main()
