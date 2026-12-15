"""The public demo's limits hold even when a visitor fakes their address or opens many sessions."""
from itertools import count

from fastapi.testclient import TestClient
from starlette.requests import Request

from app.config import Settings
from app.demo import SESSION_HEADER, RateLimiter, SessionStore, client_ip
from app.main import create_app


def address(headers, peer="10.0.0.1", **settings):
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    request = Request({"type": "http", "headers": raw, "client": (peer, 1234)})
    return client_ip(request, Settings(_env_file=None, **{"render": False, **settings}))


def test_addresses_a_visitor_can_fake_are_ignored():
    fake = {"X-Forwarded-For": "1.2.3.4", "CF-Connecting-IP": "1.2.3.4"}
    assert address(fake) == "10.0.0.1"  # no proxy configured: only the connection itself counts
    assert address({**fake, "CF-Connecting-IP": "203.0.113.7"}, render=True) == "203.0.113.7"  # set by Cloudflare


def test_a_configured_proxy_header_uses_the_entry_the_proxy_added():
    trusted = {"client_ip_header": "X-Forwarded-For"}
    assert address({"X-Forwarded-For": "1.2.3.4, 203.0.113.7"}, **trusted) == "203.0.113.7"
    assert address({"X-Forwarded-For": "not an address"}, **trusted) == "10.0.0.1"
    assert address({}, **trusted) == "10.0.0.1"


def test_one_ipv6_connection_is_one_visitor():
    a, b = (address({"CF-Connecting-IP": f"2001:db8:1:2::{n}"}, render=True) for n in (1, 2))
    assert a == b != address({"CF-Connecting-IP": "2001:db8:1:3::1"}, render=True)
    assert address({"CF-Connecting-IP": "::ffff:203.0.113.7"}, render=True) == "203.0.113.7"


def test_rate_limiter_forgets_quiet_visitors():
    rl = RateLimiter(2, 60)
    for n in range(500):
        rl.allow(f"ip{n}", 0)
    assert rl.allow("late", 61) and len(rl._events) == 1


def test_one_visitor_cannot_push_the_others_out():
    store, ids = SessionStore(lambda: (None, None), ttl_seconds=60, max_sessions=4), count()

    def new(owner):
        return store.get_or_create(f"{next(ids):032d}", owner)

    others = [new("alice"), new("bob")]
    for _ in range(10):
        latest = new("mallory")
    assert len(store) == 4 and all(store.get(ws.sid) for ws in [*others, latest])
    newcomer = new("carol")  # a full demo still has room for someone new
    assert all(store.get(ws.sid) for ws in [*others, newcomer])


def test_faked_addresses_do_not_reset_the_limits():
    ticket = {"email": "maya.chen@example.com", "subject": "Where is my order?", "body": "Where is ORD-1042?"}
    with TestClient(create_app(Settings(_env_file=None, demo_mode=True, demo_tickets_per_minute=2, render=False))) as c:
        codes = [c.post("/api/tickets", json=ticket, headers={
            "X-Forwarded-For": f"9.9.9.{n}", SESSION_HEADER: f"{n:032d}"}).status_code for n in range(3)]
    assert codes == [201, 201, 429]
