"""Pull the user's match history and events from Gex into raw/ and SQLite.

One request refreshes metadata and processing status for every match. Events
are fetched once per processed, in-scope match and never again; the raw file
on disk is the cache. A budget-exhausted run is a normal outcome: the next run
picks up where this one stopped.

The DB flag is authoritative once set; raw is consulted only for rows created
this run (e.g. after deleting barcoach.db). A crash between writing events
and marking the flag is repaired by deleting barcoach.db and re-running.

A 204 is recorded as an `events-unknown` sentinel and not retried; delete the
file to retry.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from barcoach.config import Config
from barcoach.gex import GexClient, GexError, RequestBudgetExceeded
from barcoach.raw import RawStore
from barcoach.store import SchemaError, Store

# Consecutive per-match failures before a run gives up early.
MAX_CONSECUTIVE_FAILURES = 3

# Injected so tests can monkeypatch the sentinel timestamp.
def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class SyncReport:
    matches_seen: int = 0
    matches_in_scope: int = 0
    events_fetched: int = 0
    events_cached: int = 0
    events_pending: int = 0
    events_empty: int = 0
    events_unknown: int = 0
    events_failed: int = 0
    budget_exhausted: bool = False
    aborted: bool = False
    requests_made: int = 0
    matches_in_db: int = 0
    events_available_total: int = 0
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"matches seen:          {self.matches_seen}",
            f"matches in scope:      {self.matches_in_scope}",
            f"events fetched now:    {self.events_fetched}",
            f"events cached (incl. empty): {self.events_cached}",
            f"events empty:          {self.events_empty}",
            f"events unknown:        {self.events_unknown}",
            f"events failed:         {self.events_failed}",
            f"pending (unsimulated): {self.events_pending}",
            f"requests made:         {self.requests_made}",
            f"matches in db:         {self.matches_in_db}",
            f"events available (total): {self.events_available_total}",
        ]
        for err in self.errors:
            lines.append(f"error: {err}")
        if self.budget_exhausted:
            lines.append("request budget exhausted -- run again later to continue")
        if self.aborted:
            lines.append(
                f"aborted after {MAX_CONSECUTIVE_FAILURES} consecutive failures -- check errors above"
            )
        return "\n".join(lines)


def _is_processed(m: dict) -> bool:
    return bool((m.get("processing") or {}).get("actionsParsed"))


def _has_team_stats(raw: RawStore, game_id: str) -> bool:
    """Read the cached events once; True if they carry teamStats."""
    return raw.has_team_stats(game_id)


def sync(cfg: Config, client: GexClient, raw: RawStore, store: Store, *, game_id: str | None = None) -> SyncReport:
    """Sync the user's history, or only match `game_id` (anyone's) when given."""
    report = SyncReport()

    if game_id is None:
        history = client.user_matches(cfg.user_id)
    elif raw.has(game_id, "match") and _is_processed(stored := raw.read(game_id, "match")):
        history = [stored]   # its metadata is final: nothing to ask Gex for but the events
    else:
        m = client.match(game_id)
        if m is None:
            raise GexError(f"Gex does not know match {game_id}")
        if not isinstance(m, dict) or m.get("id") != game_id:
            raise SchemaError(f"match {game_id}: the answer is not that match")
        # Processed metadata is never fetched again, so nothing incomplete may be stored.
        players = m.get("players") or []
        teams = sorted(t.get("teamID", -1) for t in m.get("teams") or [])
        allies = {a.get("allyTeamID") for a in m.get("allyTeams") or []}
        if (not players or len(players) != m.get("playerCount") or len(set(teams)) != len(teams)
                or sorted(p.get("teamID", -1) for p in players) != teams
                or any(p.get("allyTeamID") not in allies for p in players)):
            raise SchemaError(f"match {game_id}: players, teams or allyTeams are missing or incomplete")
        with Store(Path(":memory:")) as scratch:   # raises on a missing field before anything is written
            scratch.upsert_match(m, events_available=False)
            scratch.upsert_players(m)
        history = [m]
    history.sort(key=lambda m: m.get("startTime") or "", reverse=True)
    report.matches_seen = len(history)

    # Pass 1: metadata for every match. Carries the DB's existing
    # events_available flag forward so we never re-read raw files here.
    # Rows absent from the DB before this pass are tracked in new_ids;
    # only those are eligible for the raw-rebuild check in pass 2.
    new_ids: set[str] = set()
    for m in history:
        gid = m.get("id")
        if not gid:
            raise SchemaError("match is missing or null keys: id")
        if "processing" not in m:
            raise SchemaError(f"match {gid} is missing key: processing")
        if not isinstance(m["processing"], (dict, type(None))):
            raise SchemaError(f"match {gid}: processing is not an object")
        existing = store.match(gid)
        if existing is None:
            new_ids.add(gid)
        raw.write(gid, "match", m)
        flag = bool(existing["events_available"]) if existing else False
        store.upsert_match(m, events_available=flag)
        store.upsert_players(m)

    # Pass 2: events for processed, in-scope matches we do not have yet.
    consecutive_failures = 0
    for m in history:
        if int(m["gamemode"]) not in cfg.gamemodes:
            continue
        report.matches_in_scope += 1
        gid = m["id"]

        if raw.has(gid, "events-unknown"):
            report.events_unknown += 1
            continue

        if raw.has_events(gid):
            report.events_cached += 1
            # Rebuild case: raw exists but this row was new to the DB this
            # run (e.g. after deleting barcoach.db). Never re-read raw for
            # a row the DB already knew about: the flag is authoritative.
            if gid in new_ids and _has_team_stats(raw, gid):
                store.mark_events_available(gid)
            continue
        if not _is_processed(m):
            report.events_pending += 1
            continue
        if report.budget_exhausted or report.aborted:
            continue

        try:
            events = client.game_events(gid)
            if events is not None and not isinstance(events, dict):
                raise GexError(f"game-event: unexpected {type(events).__name__} payload")
            if events is not None and events.get("gameID") != gid:
                raise GexError("game-event: the answer is for another match")
        except RequestBudgetExceeded:
            report.budget_exhausted = True
            continue
        except GexError as e:
            report.events_failed += 1
            report.errors.append(f"{gid}: {e}")
            consecutive_failures += 1
            if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                report.aborted = True
            continue

        consecutive_failures = 0

        if events is None:
            raw.write(gid, "events-unknown", {"unknownAt": _now().isoformat()})
            report.events_unknown += 1
            continue

        raw.write(gid, "events", events)
        if events.get("teamStats"):
            store.mark_events_available(gid)
            report.events_fetched += 1
        else:
            report.events_empty += 1

    report.requests_made = client.requests_made
    report.matches_in_db = store.count_matches()
    report.events_available_total = store.count_matches_with_events()
    return report
