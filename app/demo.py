"""Helpers for running TicketPilot as a public demo (DEMO_MODE=true).

Each visitor gets a private help desk: their own copy of the sample customers and orders, their own agent run
history and their own refunds, replacements and escalations, tied to their browser tab by an unguessable id the
page sends in a header. Nobody else can see their tickets, and everything is deleted after a set time.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

SESSION_HEADER = "X-TicketPilot-Session"
SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{22,64}$")


@dataclass
class Workspace:
    sid: str
    created: float
    desk: Any
    service: Any


class SessionStore:
    """Private per-visitor help desks with a fixed lifetime and a cap on how many exist."""

    def __init__(self, factory: Callable[[], tuple[Any, Any]], ttl_seconds: int, max_sessions: int) -> None:
        self.factory = factory
        self.ttl = ttl_seconds
        self.max_sessions = max_sessions
        self._items: dict[str, Workspace] = {}
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._items)

    def purge_expired(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            for sid in [s for s, ws in self._items.items() if now - ws.created > self.ttl]:
                del self._items[sid]

    def get(self, sid: str | None) -> Workspace | None:
        if not sid or not SESSION_ID.match(sid):
            return None
        self.purge_expired()
        return self._items.get(sid)

    def get_or_create(self, sid: str | None) -> Workspace | None:
        if not sid or not SESSION_ID.match(sid):
            return None
        self.purge_expired()
        with self._lock:
            if sid not in self._items:
                while len(self._items) >= self.max_sessions:  # evict the oldest
                    oldest = min(self._items.values(), key=lambda w: w.created)
                    del self._items[oldest.sid]
                desk, service = self.factory()
                self._items[sid] = Workspace(sid, time.time(), desk, service)
            return self._items[sid]

    def expires_in(self, ws: Workspace) -> int:
        return max(0, int(ws.created + self.ttl - time.time()))


class RateLimiter:
    """Sliding-window limiter: at most `limit` events per `window` seconds for each key."""

    def __init__(self, limit: int, window: float) -> None:
        self.limit = limit
        self.window = window
        self._events: dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> bool:
        if self.limit <= 0:
            return True
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._events.setdefault(key, deque())
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            if len(self._events) > 10_000:  # keep memory bounded
                for k in [k for k, v in self._events.items() if not v]:
                    del self._events[k]
            return True
