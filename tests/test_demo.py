"""Public demo mode: a private help desk per visitor, limits, and nothing shared between visitors."""
import json

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT, Settings
from app.demo import SESSION_HEADER, RateLimiter
from app.main import create_app

SAMPLES = {s["key"]: s for s in json.loads((ROOT / "data" / "sample_tickets.json").read_text())}
A = {SESSION_HEADER: "a" * 32}
B = {SESSION_HEADER: "b" * 32}


@pytest.fixture
def demo():
    settings = Settings(llm_provider="mock", demo_mode=True, demo_max_tickets=3, demo_tickets_per_minute=5,
                        project_url="https://github.com/example/ticketpilot", author_name="Test Author", _env_file=None)
    with TestClient(create_app(settings)) as c:
        yield c


def body(key):
    s = SAMPLES[key]
    return {"email": s["email"], "subject": s["subject"], "body": s["body"]}


def awaiting_key():
    """A sample ticket the agent sends for human approval."""
    for key in SAMPLES:
        c = TestClient(create_app(Settings(llm_provider="mock", _env_file=None)))
        if c.post("/api/tickets", json=body(key)).json()["status"] == "awaiting_review":
            return key
    raise AssertionError("no sample needs approval")


def test_health_reports_demo(demo):
    h = demo.get("/api/health").json()
    assert h["demo_mode"] and h["demo_session_minutes"] == 60 and h["demo_max_tickets"] == 3
    assert h["project_url"] == "https://github.com/example/ticketpilot" and h["author_name"] == "Test Author"


def test_tickets_and_actions_are_private(demo):
    key = awaiting_key()
    t = demo.post("/api/tickets", json=body(key), headers=A).json()
    assert t["status"] == "awaiting_review"
    assert [x["ticket_id"] for x in demo.get("/api/tickets", headers=A).json()] == [t["ticket_id"]]
    for other in (B, {}):
        assert demo.get("/api/tickets", headers=other).json() == []
        assert demo.get(f"/api/tickets/{t['ticket_id']}", headers=other).status_code == 404
        assert demo.post(f"/api/tickets/{t['ticket_id']}/review", headers=other,
                         json={"approved": True}).status_code == 404
    done = demo.post(f"/api/tickets/{t['ticket_id']}/review", headers=A, json={"approved": True}).json()
    assert done["status"] == "resolved"
    mine = demo.get("/api/desk/actions", headers=A).json()
    assert sum(len(v) for v in mine.values()) == 1
    assert demo.get("/api/desk/actions", headers=B).json() == {"refunds": [], "replacements": [], "escalations": []}


def test_limits_and_session_required(demo):
    first = next(iter(SAMPLES))
    assert demo.post("/api/tickets", json=body(first)).status_code == 400
    for _ in range(3):
        assert demo.post("/api/tickets", json=body(first), headers=A).status_code == 201
    assert demo.post("/api/tickets", json=body(first), headers=A).status_code == 409
    # 5 per minute per address: the 400, the 3 tickets and the 409 used them up
    assert demo.post("/api/tickets", json=body(first), headers=B).status_code == 429


def test_rate_limiter_window():
    rl = RateLimiter(2, 60)
    assert rl.allow("ip", 0) and rl.allow("ip", 1) and not rl.allow("ip", 2) and rl.allow("ip", 61)
