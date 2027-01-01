"""Where paused tickets are kept between restarts.

CHECKPOINT_DB empty (the default): in memory, gone on restart. Set it to a file path and the
LangGraph SQLite checkpointer keeps every ticket's state there, so a ticket waiting for a human
can still be approved after the service restarts.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from langgraph.checkpoint.base import BaseCheckpointSaver


def make_checkpointer(path: str) -> BaseCheckpointSaver | None:
    if not path:
        return None  # build_graph falls back to InMemorySaver
    try:
        from langgraph.checkpoint.sqlite import SqliteSaver
    except ImportError as exc:  # pragma: no cover - only without the optional package
        raise RuntimeError("CHECKPOINT_DB is set but langgraph-checkpoint-sqlite is not installed") from exc
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    # One connection shared by the API's worker threads; TicketService serializes reviews itself.
    conn = sqlite3.connect(path, check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    return saver
