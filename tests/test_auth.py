"""Nobody can use the API without a token once it is reachable from a network."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "unit-test-token-0123456789-abcdefghij"
# Valid requests, so a 401 can only come from the missing token.
BODIES = {
    ("post", "/api/tickets"): {"email": "maya.chen@example.com", "subject": "Refund", "body": "ORD-1042 arrived broken"},
    ("post", "/api/tickets/{ticket_id}/review"): {"approved": True},
}


@pytest.mark.parametrize("token", ["", "change-me", "x" * 31])
def test_refuses_to_start_open_or_with_a_weak_token(token):
    with pytest.raises(ValueError, match="API_TOKEN"):
        create_app(Settings(_env_file=None, require_auth=True, api_token=token))


@pytest.mark.parametrize("ok", [{"api_token": TOKEN}, {"demo_mode": True}])
def test_starts_with_a_real_token_or_in_demo_mode(ok):
    create_app(Settings(_env_file=None, require_auth=True, **ok))


def test_every_api_route_except_health_needs_the_token():
    app = create_app(Settings(_env_file=None, api_token=TOKEN))
    with TestClient(app) as c:
        assert c.get("/api/health").json()["auth"] is True  # health stays open for Docker and load balancers
        routes = [(m, path) for path, ops in app.openapi()["paths"].items() for m in ops if path != "/api/health"]
        assert len(routes) == 7
        for method, path in routes:
            url = re.sub(r"{.*?}", "x", path)
            for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer \xe9".encode("latin-1")}):
                assert c.request(method, url, headers=headers, json=BODIES.get((method, path))).status_code == 401, (method, path)
        assert c.get("/api/tickets", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200


def test_docker_is_closed_by_default():
    """The image insists on a token, and Compose (which doesn't) only listens on this computer."""
    assert re.search(r"^ENV REQUIRE_AUTH=true$", (ROOT / "Dockerfile").read_text(encoding="utf-8"), re.MULTILINE)
    ports = re.findall(r'^\s+- "([\d.:]+)"', (ROOT / "docker-compose.yml").read_text(encoding="utf-8"), re.MULTILINE)
    assert len(ports) == 1 and all(p.startswith("127.0.0.1:") for p in ports)
