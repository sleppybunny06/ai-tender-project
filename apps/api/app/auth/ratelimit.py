"""In-memory login rate limiter: failed attempts per email and per client IP within a sliding window.

One process serves the app (free hosting, single instance), so memory is enough. Counts reset on restart.
"""

import math
import time
from collections import defaultdict, deque


class LoginLimiter:
    def __init__(self, per_email: int = 5, per_ip: int = 20, window_seconds: float = 60.0):
        self.limits = {"email": per_email, "ip": per_ip}
        self.window = window_seconds
        self._failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def _recent(self, key: tuple[str, str], now: float) -> deque[float]:
        hits = self._failures[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        return hits

    @staticmethod
    def _keys(email: str, ip: str) -> list[tuple[str, str]]:
        # An empty email (not known yet, e.g. before a Google token is verified) is not a key: one
        # bucket shared by every caller would let anyone lock everyone out. Only the IP counts then.
        keys = [("ip", ip)]
        if email:
            keys.append(("email", email))
        return keys

    def retry_after(self, email: str, ip: str) -> int | None:
        """Seconds to wait if either key is over its limit, else None."""
        now = time.monotonic()
        waits = []
        for kind, value in self._keys(email, ip):
            hits = self._recent((kind, value), now)
            if len(hits) >= self.limits[kind]:
                waits.append(self.window - (now - hits[0]))
        return max(1, math.ceil(max(waits))) if waits else None

    def record_failure(self, email: str, ip: str) -> None:
        now = time.monotonic()
        for kind, value in self._keys(email, ip):
            self._recent((kind, value), now).append(now)

    def reset(self) -> None:
        self._failures.clear()


login_limiter = LoginLimiter()
