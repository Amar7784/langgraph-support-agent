"""With CHECKPOINT_DB set, a ticket waiting for review survives a restart and can still be approved."""

import pytest

from app.config import ROOT
from app.desk import HelpDesk
from app.graph import build_graph
from app.mock_llm import MockChatModel
from app.persistence import make_checkpointer
from app.service import TicketService
from conftest import SAMPLES

pytest.importorskip("langgraph.checkpoint.sqlite")


def service(db, desk):
    return TicketService(build_graph(MockChatModel(), desk, checkpointer=make_checkpointer(str(db))))


def test_paused_ticket_survives_restart(tmp_path):
    db = tmp_path / "state" / "tickets.db"
    s = SAMPLES["damaged"]
    first = service(db, HelpDesk.from_dir(ROOT / "data"))
    t = first.submit(s["email"], s["subject"], s["body"])
    assert t["status"] == "awaiting_review"

    desk = HelpDesk.from_dir(ROOT / "data")  # a fresh process: new desk, new graph, same file
    second = service(db, desk)
    listed = second.list()
    assert [x["ticket_id"] for x in listed] == [t["ticket_id"]]
    assert listed[0]["status"] == "awaiting_review"
    assert second.get(t["ticket_id"])["created_at"] == t["created_at"]

    done = second.review(t["ticket_id"], approved=True)
    assert done["status"] == "resolved"
    assert len(desk.refunds) == 1


def test_empty_setting_keeps_memory_only():
    assert make_checkpointer("") is None
