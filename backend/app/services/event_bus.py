"""Lightweight in-process SSE event bus for real-time ticks, signals, and account risk."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

HEARTBEAT_SEC = 20.0
QUEUE_MAXSIZE = 64


class EventBus:
    """Asyncio pub/sub fan-out for Server-Sent Events (zero external deps)."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[tuple[str, dict[str, Any]]]] = set()

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def publish(self, event: str, data: dict[str, Any]) -> None:
        """Broadcast an event to all connected subscribers without blocking."""
        if not self._subscribers:
            return
        for queue in list(self._subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait((event, data))
            except asyncio.QueueFull:
                pass

    async def subscribe(self) -> AsyncIterator[str]:
        """Yield formatted SSE frames with periodic keepalive heartbeats."""
        queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=QUEUE_MAXSIZE)
        self._subscribers.add(queue)
        try:
            yield f"event: connected\ndata: {json.dumps({'ok': True})}\n\n"
            while True:
                try:
                    event, data = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SEC)
                    payload = json.dumps(data, default=str)
                    yield f"event: {event}\ndata: {payload}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            self._subscribers.discard(queue)


event_bus = EventBus()
