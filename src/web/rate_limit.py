from __future__ import annotations

import asyncio
from ipaddress import ip_address, ip_network
from dataclasses import dataclass
from time import monotonic

from fastapi import Request


@dataclass(frozen=True)
class Limit:
    requests: int
    seconds: int


def limit_for_path(path: str) -> Limit | None:
    """Return the coarse, pre-authentication limit for a client IP.

    This layer protects the API from request floods, but it must be generous
    enough for universities and mobile networks where many users share one
    public IP. Fine-grained limits are applied to a verified user separately.
    """
    if path == "/api/v1/auth/telegram":
        # 500 simultaneous logins plus one retry each and reconnect headroom.
        return Limit(1500, 60)
    if path == "/api/v1/telemetry/boot":
        # A single launch emits several tiny fire-and-forget events. Keep this
        # bucket separate from authenticated API traffic and large enough for
        # a classroom behind one NAT, while bounding unauthenticated log spam.
        return Limit(6000, 60)
    if path == "/api/v1/analytics/events":
        return Limit(6000, 60)
    if path.startswith("/api/v1/cms/"):
        return Limit(3000, 60)
    if path.startswith("/api/v1/public/"):
        return Limit(6000, 60)
    if path.startswith("/api/v1/"):
        # 500 users x 12 data requests x two waves in one shared campus IP.
        return Limit(12_000, 60)
    return None


def rate_bucket_for_path(path: str) -> str | None:
    if path == "/api/v1/auth/telegram":
        return "auth.telegram"
    if path == "/api/v1/telemetry/boot":
        return "telemetry.boot"
    if path == "/api/v1/analytics/events":
        return "analytics.events"
    if path == "/api/v1/attendance/check-in":
        return "attendance.check-in"
    if path == "/api/v1/me/feedback":
        return "feedback"
    if path.startswith("/api/v1/admin/"):
        return "admin"
    if path.startswith("/api/v1/cms/"):
        return "cms"
    if path.startswith("/api/v1/public/"):
        return "public"
    if path.startswith("/api/v1/"):
        return "api"
    return None


def authenticated_limit_for_path(path: str) -> Limit | None:
    """Return a limit applied only after a session or CMS actor is verified."""
    if path == "/api/v1/analytics/events":
        return Limit(1200, 60)
    if path == "/api/v1/attendance/check-in":
        return Limit(20, 60)
    if path == "/api/v1/me/feedback":
        return Limit(10, 60)
    if path.startswith("/api/v1/admin/"):
        return Limit(180, 60)
    if path.startswith("/api/v1/"):
        return Limit(300, 60)
    return None


def authenticated_rate_bucket_for_path(path: str) -> str | None:
    if path == "/api/v1/analytics/events":
        return "analytics.events"
    if path == "/api/v1/attendance/check-in":
        return "attendance.check-in"
    if path == "/api/v1/me/feedback":
        return "feedback"
    if path.startswith("/api/v1/admin/"):
        return "admin"
    if path.startswith("/api/v1/"):
        return "api"
    return None


def authenticated_rate_key(path: str, user_id: int, limit: Limit) -> str:
    bucket = authenticated_rate_bucket_for_path(path) or "api"
    return f"web-user-rate:{bucket}:user:{user_id}:{limit.seconds}"


def request_identity(
    request: Request,
    trusted_proxy_networks: list[str] | None = None,
) -> str:
    # This limiter runs before authentication. Never let an unverified
    # credential choose the bucket: an attacker could rotate arbitrary Bearer
    # or CMS token strings and receive a fresh allowance for every request.
    # Authenticated-user limits, when needed, must be applied after the
    # credential has been resolved by the authentication service.
    peer = request.client.host if request.client else "unknown"
    try:
        peer_ip = ip_address(peer)
        trusted_proxy = any(
            peer_ip in ip_network(network, strict=False)
            for network in (trusted_proxy_networks or [])
        )
    except ValueError:
        trusted_proxy = False
    host = peer
    if trusted_proxy:
        forwarded_chain: list[str] = []
        for raw_address in request.headers.get("x-forwarded-for", "").split(","):
            try:
                forwarded_chain.append(str(ip_address(raw_address.strip())))
            except ValueError:
                continue
        trusted_networks = [
            ip_network(network, strict=False)
            for network in (trusted_proxy_networks or [])
        ]
        # Walk from the closest proxy towards the visitor. A client-controlled
        # prefix is never trusted merely because it is the first XFF value.
        for candidate in reversed(forwarded_chain):
            candidate_ip = ip_address(candidate)
            if any(candidate_ip in network for network in trusted_networks):
                continue
            host = candidate
            break
    return f"ip:{host}"


class LocalRateLimiter:
    """Bounded process-local fallback used when Redis is unavailable."""

    def __init__(self, *, max_keys: int = 10_000) -> None:
        self.max_keys = max_keys
        self._windows: dict[str, tuple[int, float]] = {}
        self._lock = asyncio.Lock()

    async def increment(self, key: str, seconds: int) -> int:
        now = monotonic()
        async with self._lock:
            current = self._windows.get(key)
            if current is None or current[1] <= now:
                self._windows[key] = (1, now + seconds)
                return 1
            count = current[0] + 1
            self._windows[key] = (count, current[1])
            if len(self._windows) > self.max_keys:
                expired = [
                    existing_key
                    for existing_key, (_, reset_at) in self._windows.items()
                    if reset_at <= now
                ]
                for existing_key in expired:
                    self._windows.pop(existing_key, None)
                if len(self._windows) > self.max_keys:
                    oldest = min(
                        self._windows,
                        key=lambda existing_key: self._windows[existing_key][1],
                    )
                    self._windows.pop(oldest, None)
            return count


async def increment(redis_client: object, key: str, seconds: int) -> int:
    result = await redis_client.eval(  # type: ignore[attr-defined]
        """
        local count = redis.call('INCR', KEYS[1])
        if count == 1 then
            redis.call('EXPIRE', KEYS[1], ARGV[1])
        end
        return count
        """,
        1,
        key,
        seconds,
    )
    return int(result)
