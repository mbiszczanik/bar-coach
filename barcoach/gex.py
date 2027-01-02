"""HTTP client for the public Gex API.

Politeness is enforced here and nowhere else: User-Agent with contact info, a minimum
interval between requests, exponential backoff on 429/5xx, and a hard budget of
requests per client instance.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable
from urllib.parse import quote

import httpx

# Include flags for /api/game-event. Every flag defaults to false server-side;
# without them the response is a well-formed but empty structure.
EVENT_INCLUDES: tuple[str, ...] = (
    "includeTeamStats",
    "includeUnitsCreated",
    "includeUnitDefs",
    "includeUnitsKilled",
    "includeFactoryUnitCreate",
    "includeTeamDiedEvents",
    "includeCommanderPositionUpdates",
    "includeExtraStats",
)


class GexError(RuntimeError):
    """The API returned an unrecoverable response."""


class RequestBudgetExceeded(RuntimeError):
    """This client has used up its per-run request budget."""


# A server asking us to wait longer than this is not being polite, it is
# telling us to go away; honour that by giving up rather than sleeping.
MAX_RETRY_AFTER_S = 300.0


def _retry_after_seconds(response: httpx.Response) -> float:
    """Retry-After as seconds (number or HTTP date), or 0.0 if absent or unparseable."""
    raw = response.headers.get("Retry-After")
    if raw is None:
        return 0.0
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return 0.0
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


class GexClient:
    def __init__(
        self,
        base_url: str,
        user_agent: str,
        *,
        min_interval_s: float = 1.0,
        request_budget: int = 60,
        max_retries: int = 5,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url,
            headers={"User-Agent": user_agent},
            timeout=httpx.Timeout(120.0, connect=10.0),
            transport=transport,
        )
        self._min_interval = min_interval_s
        self._budget = request_budget
        self._max_retries = max_retries
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None
        self.requests_made = 0

    # -- public API ---------------------------------------------------------

    def search_user(self, name: str) -> list[dict]:
        return self._get(f"/api/user/search/{quote(name, safe='')}") or []

    def user_matches(self, user_id: int) -> list[dict]:
        return self._get(f"/api/match/user/{user_id}") or []

    def match(self, game_id: str) -> dict | None:
        """One match in the shape of a `user_matches` entry, or None if Gex does not know it (204)."""
        params = {flag: "true" for flag in ("includeTeams", "includeAllyTeams", "includePlayers")}
        return self._get(f"/api/match/{game_id}", params=params)

    def game_events(self, game_id: str) -> dict | None:
        """Full event payload, or None if Gex does not know the match (204)."""
        params = {flag: "true" for flag in EVENT_INCLUDES}
        return self._get(f"/api/game-event/{game_id}", params=params)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "GexClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- internals ----------------------------------------------------------

    def _get(self, path: str, params: dict[str, str] | None = None) -> Any:
        """GET `path`, retrying 429/5xx with exponential backoff. Every attempt
        counts against the budget. Returns parsed JSON, or None on 204. Raises
        GexError on any other failure and RequestBudgetExceeded when the
        budget is spent.
        """
        for attempt in range(self._max_retries + 1):
            if self.requests_made >= self._budget:
                raise RequestBudgetExceeded(
                    f"request budget of {self._budget} exhausted"
                )
            self._throttle()
            self.requests_made += 1
            try:
                response = self._http.get(path, params=params)
            except httpx.HTTPError as e:
                raise GexError(f"{path}: {type(e).__name__}: {e}") from e

            if response.status_code == 429 or response.status_code >= 500:
                if attempt == self._max_retries:
                    raise GexError(
                        f"{path}: HTTP {response.status_code} after {attempt + 1} attempts"
                    )
                retry_after = _retry_after_seconds(response)
                if retry_after > MAX_RETRY_AFTER_S:
                    raise GexError(
                        f"{path}: server asked to wait {retry_after:.0f}s "
                        f"(> {MAX_RETRY_AFTER_S:.0f}s); giving up"
                    )
                self._sleep(max(2.0 ** (attempt + 1), retry_after))
                continue

            if response.status_code == 204:
                return None
            if response.status_code != 200:
                raise GexError(f"{path}: HTTP {response.status_code}")
            try:
                return response.json()
            except ValueError as e:
                raise GexError(f"{path}: HTTP 200 with non-JSON body") from e

        raise AssertionError("unreachable")

    def _throttle(self) -> None:
        now = self._clock()
        if self._last_request_at is not None:
            wait = self._min_interval - (now - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._clock()
