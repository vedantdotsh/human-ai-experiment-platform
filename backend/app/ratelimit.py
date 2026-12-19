import time
from collections import deque
from collections.abc import Mapping


class Limiter:
    """At most `limit` events per key in a sliding window of `window` seconds.

    The number of tracked keys is bounded, so made-up keys cannot fill memory.
    """

    def __init__(self, limit: int, window: float, max_keys: int = 5000) -> None:
        self._limit = limit
        self._window = window
        self._max_keys = max_keys
        self._events: dict[str, deque[float]] = {}

    def _recent(self, key: str, now: float) -> deque[float]:
        events = self._events.get(key)
        if events is None:
            if len(self._events) >= self._max_keys:
                stale = [k for k, v in self._events.items() if not v or v[-1] <= now - self._window]
                for k in stale or list(self._events)[: max(1, self._max_keys // 10)]:
                    del self._events[k]
            events = self._events[key] = deque()
        while events and events[0] <= now - self._window:
            events.popleft()
        return events

    def full(self, key: str) -> bool:
        return len(self._recent(key, time.monotonic())) >= self._limit

    def add(self, key: str) -> None:
        now = time.monotonic()
        self._recent(key, now).append(now)

    def allow(self, key: str) -> bool:
        """Count one event. False when the key is already at its limit."""
        now = time.monotonic()
        events = self._recent(key, now)
        if len(events) >= self._limit:
            return False
        events.append(now)
        return True


def client_key(headers: Mapping[str, str]) -> str:
    """The caller's address as Cloudflare reports it. Cloudflare overwrites this header,
    so a visitor cannot choose it. Without Cloudflare (local use) all callers share one key."""
    return headers.get("cf-connecting-ip") or "local"
