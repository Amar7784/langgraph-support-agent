import json

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT, Settings
from app.desk import HelpDesk
from app.graph import build_graph
from app.main import create_app
from app.mock_llm import MockChatModel

SAMPLES = {s["key"]: s for s in json.loads((ROOT / "data" / "sample_tickets.json").read_text())}


@pytest.fixture
def desk():
    return HelpDesk.from_dir(ROOT / "data")


@pytest.fixture
def graph(desk):
    return build_graph(MockChatModel(), desk)


def ticket(key: str) -> dict:
    s = SAMPLES[key]
    return {"ticket_id": key, "email": s["email"], "subject": s["subject"], "body": s["body"]}


@pytest.fixture
def client():
    app = create_app(Settings(llm_provider="mock", _env_file=None))
    with TestClient(app) as c:
        yield c
