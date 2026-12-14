import pytest

from app.config import Settings
from app.llm import ConfigError, get_chat_model
from app.main import create_app
from conftest import SAMPLES


def post_sample(client, key):
    s = SAMPLES[key]
    r = client.post("/api/tickets", json={"email": s["email"], "subject": s["subject"], "body": s["body"]})
    assert r.status_code == 201
    return r.json()


def test_health_samples_and_graph(client):
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and health["llm_provider"] == "mock" and health["demo_mode"] is False
    assert len(client.get("/api/samples").json()) == 5
    assert "human_review" in client.get("/api/graph").text
    assert client.get("/").status_code == 200


def test_full_approval_flow(client):
    t = post_sample(client, "damaged")
    assert t["status"] == "awaiting_review" and len(t["steps"]) == 4
    assert client.get("/api/desk/actions").json()["refunds"] == []
    done = client.post(f"/api/tickets/{t['ticket_id']}/review", json={"approved": True}).json()
    assert done["status"] == "resolved" and done["outcome"]["action_result"]["refund_id"].startswith("RF-")
    assert len(client.get("/api/desk/actions").json()["refunds"]) == 1
    assert client.get("/api/tickets").json()[0]["status"] == "resolved"


def test_review_twice_is_a_conflict_and_unknown_is_404(client):
    t = post_sample(client, "tracking")
    assert t["status"] == "resolved"
    assert client.post(f"/api/tickets/{t['ticket_id']}/review", json={"approved": True}).status_code == 409
    assert client.get("/api/tickets/T-NOPE").status_code == 404
    assert client.post("/api/tickets/T-NOPE/review", json={"approved": True}).status_code == 404


def test_input_validation(client):
    assert client.post("/api/tickets", json={"email": "not-an-email", "subject": "x", "body": "y"}).status_code == 422
    assert client.post("/api/tickets", json={"email": "a@b.co", "subject": "", "body": "y"}).status_code == 422


def test_provider_errors_become_502():
    class Broken(Exception):
        pass

    from app.mock_llm import MockChatModel

    class Failing(MockChatModel):
        def _generate(self, *a, **k):
            raise Broken("upstream timed out")

    from fastapi.testclient import TestClient

    app = create_app(Settings(llm_provider="mock", _env_file=None), llm=Failing())
    with TestClient(app) as c:
        r = c.post("/api/tickets", json={"email": "maya.chen@example.com", "subject": "Refund ORD-1042", "body": "broken"})
    assert r.status_code == 502 and "upstream timed out" in r.json()["detail"]


def test_real_providers_need_keys():
    with pytest.raises(ConfigError):
        get_chat_model(Settings(llm_provider="openai", openai_api_key="", _env_file=None))
    with pytest.raises(ConfigError):
        get_chat_model(Settings(llm_provider="anthropic", anthropic_api_key="", _env_file=None))


@pytest.mark.parametrize("settings", [
    Settings(llm_provider="openai", openai_api_key="sk-test", _env_file=None),
    Settings(llm_provider="anthropic", anthropic_api_key="sk-ant-test", _env_file=None),
    Settings(llm_provider="ollama", _env_file=None),
])
def test_real_providers_plug_into_the_graph(settings, desk):
    """Builds the agent with each real provider (no network call): tool binding must work for all of them."""
    pytest.importorskip({"openai": "langchain_openai", "anthropic": "langchain_anthropic",
                         "ollama": "langchain_ollama"}[settings.llm_provider])
    from app.graph import build_graph

    g = build_graph(get_chat_model(settings), desk)
    assert {"triage", "agent", "tools", "resolve", "human_review", "execute", "finalize"} <= set(g.get_graph().nodes)
