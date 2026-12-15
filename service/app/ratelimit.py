"""Per-IP rate limits for the public chat routes (Part M2), in memory.

In memory is correct only because the api runs at most one replica (infra/modules/apps.bicep,
maxReplicas: 1; tests/test_ratelimit.py fails if that changes). With two replicas each would count
separately and a visitor would get twice the limit; that would need a shared store (Postgres or
Redis). A restart or a scale to zero resets every counter, which can only let a little more through.
The real ceiling on the bill is the daily cost cap (app/cost.py); this limit keeps one client from
using it all up.

Sliding windows: each key keeps the times of its recent hits, and a hit is allowed when every rule
(limit, window) counts fewer than `limit` hits in its window. At most MAX_KEYS keys are kept, least
recently used dropped first, so a flood of addresses can't grow memory without bound.
"""

import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from fastapi import Request

MINUTE, HOUR, DAY = 60.0, 3600.0, 86400.0
MAX_KEYS = 10_000

# bucket -> [(limit, window in seconds)]. 35 questions in a live test, 6.5 s apart, stay inside /chat's.
RULES: dict[str, list[tuple[int, float]]] = {
    "chat": [(10, MINUTE), (60, DAY)],
    "chat_email": [(5, HOUR)],
    "chat_warm": [(6, MINUTE)],
}


class RateLimiter:
    def __init__(
        self,
        rules: dict[str, list[tuple[int, float]]] = RULES,
        max_keys: int = MAX_KEYS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._rules = rules
        self._max_keys = max_keys
        self._clock = clock
        self._hits: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
        self._lock = threading.Lock()  # sync routes run in a thread pool

    def allow(self, bucket: str, key: str) -> bool:
        """Records a hit and returns True, or returns False (and records nothing) when over a limit."""
        rules = self._rules[bucket]
        longest = max(window for _, window in rules)
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault((bucket, key), deque())
            self._hits.move_to_end((bucket, key))
            while hits and hits[0] <= now - longest:
                hits.popleft()
            if any(sum(1 for t in hits if t > now - window) >= limit for limit, window in rules):
                return False
            hits.append(now)
            while len(self._hits) > self._max_keys:
                self._hits.popitem(last=False)
            return True

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


def client_ip(request: Request) -> str:
    """The visitor's address. Container Apps' ingress (Envoy) appends the address it saw to
    X-Forwarded-For, so the *last* entry is the one a client can't forge; anything before it may
    have been sent by the client. Without the header (tests, local runs): the socket's peer."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"
