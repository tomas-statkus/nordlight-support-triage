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

import ipaddress
import logging
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from fastapi import Request

log = logging.getLogger(__name__)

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


# Where proxies live: Container Apps' own hops (100.64.0.0/10, seen in the api's access log), private
# and link-local ranges, loopback.
INTERNAL_NETWORKS = [
    ipaddress.ip_network(n)
    for n in ("100.64.0.0/10", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8",
              "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10")
]


def _internal(address: str) -> bool:
    """A proxy's address, or not an address at all."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return True
    return any(ip in network for network in INTERNAL_NETWORKS if network.version == ip.version)


def client_ip(request: Request) -> str:
    """The visitor's address: the rightmost X-Forwarded-For entry that isn't internal.

    Each proxy appends the address it saw, so entries to the right of the visitor's are proxies and
    anything to the left may have been forged by the client. Container Apps appends the visitor's
    address when the api is warm, but a cold start passes requests through more internal hops: with
    "last entry wins", 7 simultaneous /chat/warm from cold all passed a limit of 6 (15 Dec 2026),
    each counted under a different internal address. Without a public entry (tests, local runs):
    the socket's peer."""
    entries = [e.strip() for e in request.headers.get("x-forwarded-for", "").split(",") if e.strip()]
    peer = request.client.host if request.client else "unknown"
    _log_shape(entries, peer)
    for entry in reversed(entries):
        if not _internal(entry):
            return entry
    return peer


# The header's shape (never an address) for the first requests after start, to confirm in the Azure
# logs which hop added what. Remove once confirmed.
SHAPE_LOGS = 30
_shapes_logged = 0


def _log_shape(entries: list[str], peer: str) -> None:
    global _shapes_logged  # Python: rebinding a module-level name needs `global`
    if _shapes_logged >= SHAPE_LOGS:
        return
    _shapes_logged += 1
    kinds = ["internal" if _internal(e) else "public" for e in entries]
    log.info("x-forwarded-for shape: %s; peer %s", kinds or "absent", "internal" if _internal(peer) else "public")
