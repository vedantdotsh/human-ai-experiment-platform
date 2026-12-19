import secrets
import time

from fastapi import HTTPException, Request
from fastapi.security.utils import get_authorization_scheme_param

from app.ratelimit import Limiter

TOKEN_SECONDS = 12 * 60 * 60
FAILURE_WINDOW_SECONDS = 60
MAX_FAILURES = 5
# Across all callers, so guessing stays slow even from many addresses.
MAX_FAILURES_OVERALL = 300


class AdminAuth:
    def __init__(self, password: str) -> None:
        self._password = password.encode("utf-8", "surrogatepass")
        # Per caller: a stranger's wrong guesses must not lock the owner out.
        self._failures = Limiter(MAX_FAILURES, FAILURE_WINDOW_SECONDS)
        self._all_failures = Limiter(MAX_FAILURES_OVERALL, FAILURE_WINDOW_SECONDS)
        self._tokens: dict[str, float] = {}

    def login(self, password: str, client: str = "local") -> dict:
        if not self._password:
            raise HTTPException(status_code=503, detail="admin_disabled")

        now = time.monotonic()
        if self._failures.full(client) or self._all_failures.full("all"):
            raise HTTPException(status_code=429, detail="too_many_attempts")

        if not secrets.compare_digest(
            self._password, password.encode("utf-8", "surrogatepass")
        ):
            self._failures.add(client)
            self._all_failures.add("all")
            raise HTTPException(status_code=401, detail="wrong_password")

        self._tokens = {
            token: expiry for token, expiry in self._tokens.items() if expiry > now
        }
        token = secrets.token_urlsafe(32)
        self._tokens[token] = now + TOKEN_SECONDS
        return {
            "token": token,
            "expires_at": time.time_ns() // 1_000_000 + TOKEN_SECONDS * 1000,
        }

    def accepts(self, token: str) -> bool:
        expiry = self._tokens.get(token)
        if expiry is None:
            return False
        if expiry <= time.monotonic():
            del self._tokens[token]
            return False
        return True


async def require_admin(request: Request) -> None:
    scheme, token = get_authorization_scheme_param(request.headers.get("Authorization"))
    if scheme.lower() != "bearer" or not request.app.state.admin_auth.accepts(token.strip()):
        raise HTTPException(status_code=401, detail="unauthorized")
