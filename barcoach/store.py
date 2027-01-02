"""SQLite store for normalised match and player metadata, plus computed metrics and roles.

Everything here is derived from data/raw/ and can be rebuilt. The parser
validates the API payload and fails loudly on a missing key rather than
silently writing a zero; see the spec's "null, never zero" rule.
"""

from __future__ import annotations

import math
import sqlite3
import statistics
from pathlib import Path
from typing import Callable, NamedTuple

SCHEMA = """
CREATE TABLE IF NOT EXISTS match (
    game_id          TEXT PRIMARY KEY,
    map               TEXT NOT NULL,
    gamemode          INTEGER NOT NULL,
    start_time        TEXT NOT NULL,
    duration_ms       INTEGER NOT NULL,
    duration_frames   INTEGER,
    engine            TEXT NOT NULL,
    game_version      TEXT NOT NULL,
    avg_os            REAL,
    events_available  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS player (
    game_id           TEXT NOT NULL REFERENCES match(game_id),
    team_id           INTEGER NOT NULL,
    user_id           INTEGER NOT NULL,
    name              TEXT NOT NULL,
    skill             REAL,
    skill_uncertainty REAL,
    ally_team_id      INTEGER NOT NULL,
    won               INTEGER,
    start_spot        TEXT,
    spot              TEXT,
    PRIMARY KEY (game_id, team_id)
);

CREATE INDEX IF NOT EXISTS player_user_id ON player(user_id);

CREATE TABLE IF NOT EXISTS metric (
    game_id      TEXT NOT NULL REFERENCES match(game_id),
    team_id      INTEGER NOT NULL,
    checkpoint_s INTEGER NOT NULL,
    name         TEXT NOT NULL,
    value        REAL,
    PRIMARY KEY (game_id, team_id, checkpoint_s, name)
);

CREATE TABLE IF NOT EXISTS role (
    game_id        TEXT NOT NULL REFERENCES match(game_id),
    team_id        INTEGER NOT NULL,
    role           TEXT,
    military_share REAL,
    PRIMARY KEY (game_id, team_id)
);

CREATE TABLE IF NOT EXISTS match_metrics (
    game_id     TEXT PRIMARY KEY REFERENCES match(game_id),
    version     INTEGER NOT NULL,
    computed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS milestone (
    game_id      TEXT NOT NULL REFERENCES match(game_id),
    team_id      INTEGER NOT NULL,
    milestone_id TEXT NOT NULL,
    at_s         REAL NOT NULL,
    PRIMARY KEY (game_id, team_id, milestone_id)
);

CREATE TABLE IF NOT EXISTS metric_signal (
    map_name        TEXT    NOT NULL,
    spot            TEXT    NOT NULL,
    checkpoint_s    INTEGER NOT NULL,
    metric          TEXT    NOT NULL,
    n_pairs         INTEGER NOT NULL,
    concordance     REAL,
    ci_lo           REAL,
    ci_hi           REAL,
    p               REAL,
    q               REAL,
    win_n           INTEGER NOT NULL,
    win_concordance REAL,
    win_p           REAL,
    direction       INTEGER NOT NULL,
    verdict         TEXT    NOT NULL,
    metrics_version INTEGER NOT NULL,
    computed_at     TEXT    NOT NULL,
    PRIMARY KEY (map_name, spot, checkpoint_s, metric)
);
"""

REQUIRED_MATCH_KEYS = (
    "id",
    "map",
    "gamemode",
    "startTime",
    "durationMs",
    "engine",
    "gameVersion",
)

REQUIRED_PLAYER_KEYS = ("teamID", "userID", "name", "allyTeamID")

# Columns added after the first release. Store.__init__ adds any that an
# existing database lacks -- the DB is a rebuildable cache, so no versioned
# migrations: CREATE IF NOT EXISTS for new files, ALTER TABLE for old ones.
PLAYER_COLUMNS_ADDED: tuple[tuple[str, str], ...] = (("start_spot", "TEXT"), ("spot", "TEXT"))
MATCH_COLUMNS_ADDED: tuple[tuple[str, str], ...] = (("duration_frames", "INTEGER"),)


def normalize_spot(label: str | None) -> str | None:
    """Gex's startSpotLabel, lower-cased and whitespace-collapsed ("Second front" -> "second front").

    Labels are map-specific and only the case of "Front"/"front" varies across
    maps in practice. None (or blank) stays None -- a position is optional data.
    """
    if label is None:
        return None
    s = " ".join(label.split()).lower()
    return s or None


class SchemaError(ValueError):
    """The API payload does not have the shape we expect."""


def duration_frames(m: dict) -> int | None:
    """In-game length in frames (30 per second). Absent or null -> None (null,
    never zero); present but not an integer -> SchemaError."""
    v = m.get("durationFrameCount")
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int):
        raise SchemaError(f"match durationFrameCount is not an integer: {v!r}")
    return v


class MilestoneStat(NamedTuple):
    """History target for one milestone on one (map, spot): the median time of
    the top-skill teams that reached it, how many did (n_hit), and the size of
    that top cohort (n_cohort) -- n_hit / n_cohort is the hit rate."""

    median_s: float | None
    n_hit: int
    n_cohort: int


def _require(obj: dict, keys: tuple[str, ...], what: str) -> None:
    """Raise SchemaError if any of `keys` is absent from or null in `obj`.

    A key present but explicitly null is treated the same as an absent
    key: a required field must have a real value, not just exist. This
    applies uniformly to match and player validation alike.
    """
    if not isinstance(obj, dict):
        raise SchemaError(f"{what} is not an object")
    missing = [k for k in keys if obj.get(k) is None]
    if missing:
        raise SchemaError(f"{what} is missing or null keys: {', '.join(missing)}")


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        # rebuildable cache: trade durability for ~50x faster per-call commits
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = NORMAL")
        self._db.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        # Each ALTER autocommits on its own (DDL in SQLite is not part of a
        # `with self._db:` transaction), and the per-column check makes a run
        # interrupted partway through self-healing on the next start.
        for table, added in (("match", MATCH_COLUMNS_ADDED), ("player", PLAYER_COLUMNS_ADDED)):
            have = {r["name"] for r in self._db.execute(f"PRAGMA table_info({table})")}
            for col, typ in added:
                if col not in have:
                    self._db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # -- match --------------------------------------------------------------

    def upsert_match(self, m: dict, *, events_available: bool) -> None:
        _require(m, REQUIRED_MATCH_KEYS, "match")
        frames = duration_frames(m)
        with self._db:
            self._db.execute(
                """
                INSERT INTO match (game_id, map, gamemode, start_time, duration_ms, duration_frames,
                                   engine, game_version, avg_os, events_available)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_id) DO UPDATE SET
                    map = excluded.map,
                    gamemode = excluded.gamemode,
                    start_time = excluded.start_time,
                    duration_ms = excluded.duration_ms,
                    duration_frames = excluded.duration_frames,
                    engine = excluded.engine,
                    game_version = excluded.game_version,
                    avg_os = excluded.avg_os,
                    events_available = excluded.events_available
                """,
                (
                    m["id"],
                    m["map"],
                    int(m["gamemode"]),
                    m["startTime"],
                    int(m["durationMs"]),
                    frames,
                    m["engine"],
                    m["gameVersion"],
                    m.get("averageOS"),
                    1 if events_available else 0,
                ),
            )

    def mark_events_available(self, game_id: str) -> None:
        with self._db:
            self._db.execute(
                "UPDATE match SET events_available = 1 WHERE game_id = ?", (game_id,)
            )

    def match(self, game_id: str) -> sqlite3.Row | None:
        return self._db.execute(
            "SELECT * FROM match WHERE game_id = ?", (game_id,)
        ).fetchone()

    def count_matches(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM match").fetchone()[0]

    def count_matches_with_events(self) -> int:
        return self._db.execute(
            "SELECT COUNT(*) FROM match WHERE events_available = 1"
        ).fetchone()[0]

    # -- player -------------------------------------------------------------

    def upsert_players(self, m: dict) -> None:
        """Insert every player of match `m`, resolving `won` via allyTeams.

        `won` is NULL when the ally team outcome is unknown, never 0.

        `start_spot`/`spot` come from the match's `teams[]` (Gex's start-spot
        label, normalised); NULL when the payload has no `teams` entry for
        that team, or the entry has no label.

        Requires `upsert_match(m)` first: enforced by the FK. Players that
        vanish from a payload are not deleted; the player list is fixed at
        replay upload, and the DB is a rebuildable cache.
        """
        _require(m, ("id", "players"), "match")
        won_by_ally = {
            a["allyTeamID"]: a.get("won") for a in (m.get("allyTeams") or [])
        }
        spot_by_team = {t["teamID"]: t for t in (m.get("teams") or []) if t.get("teamID") is not None}
        rows = []
        for p in m["players"]:
            _require(p, REQUIRED_PLAYER_KEYS, f"player in match {m['id']}")
            won = won_by_ally.get(p["allyTeamID"])
            t = spot_by_team.get(p["teamID"], {})
            rows.append(
                (
                    m["id"],
                    int(p["teamID"]),
                    int(p["userID"]),
                    p["name"],
                    p.get("skill"),
                    p.get("skillUncertainty"),
                    int(p["allyTeamID"]),
                    None if won is None else (1 if won else 0),
                    t.get("startSpot") or None,
                    normalize_spot(t.get("startSpotLabel")),
                )
            )
        with self._db:
            self._db.executemany(
                """
                INSERT INTO player (game_id, team_id, user_id, name, skill,
                                    skill_uncertainty, ally_team_id, won, start_spot, spot)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_id, team_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    name = excluded.name,
                    skill = excluded.skill,
                    skill_uncertainty = excluded.skill_uncertainty,
                    ally_team_id = excluded.ally_team_id,
                    won = excluded.won,
                    start_spot = excluded.start_spot,
                    spot = excluded.spot
                """,
                rows,
            )

    def players(self, game_id: str) -> list[sqlite3.Row]:
        return self._db.execute(
            "SELECT * FROM player WHERE game_id = ? ORDER BY team_id", (game_id,)
        ).fetchall()

    # -- metrics ------------------------------------------------------------

    def replace_match_metrics(
        self,
        game_id: str,
        rows: list,
        *,
        roles: dict[int, str | None],
        shares: dict[int, float | None],
        version: int,
        computed_at: str,
        milestones: list | None = None,
    ) -> None:
        """Atomically replace every metric, role and milestone row for one match.

        `rows` are MetricRow-like objects (team_id, checkpoint_s, name, value).
        `milestones` are MilestoneRow-like (team_id, milestone_id, at_s); the
        match's milestone rows are replaced by them (none when omitted).
        Either everything lands or nothing does.
        """
        with self._db:
            self._db.execute("DELETE FROM metric WHERE game_id = ?", (game_id,))
            self._db.execute("DELETE FROM role WHERE game_id = ?", (game_id,))
            self._db.executemany(
                "INSERT INTO metric (game_id, team_id, checkpoint_s, name, value) VALUES (?, ?, ?, ?, ?)",
                [(game_id, r.team_id, r.checkpoint_s, r.name, r.value) for r in rows],
            )
            self._db.executemany(
                "INSERT INTO role (game_id, team_id, role, military_share) VALUES (?, ?, ?, ?)",
                [(game_id, team, roles.get(team), shares.get(team)) for team in sorted(set(roles) | set(shares))],
            )
            self._db.execute(
                """
                INSERT INTO match_metrics (game_id, version, computed_at) VALUES (?, ?, ?)
                ON CONFLICT(game_id) DO UPDATE SET version = excluded.version, computed_at = excluded.computed_at
                """,
                (game_id, version, computed_at),
            )
            self._db.execute("DELETE FROM milestone WHERE game_id = ?", (game_id,))
            self._db.executemany(
                "INSERT INTO milestone (game_id, team_id, milestone_id, at_s) VALUES (?, ?, ?, ?)",
                [(game_id, r.team_id, r.milestone_id, r.at_s) for r in (milestones or [])],
            )

    def metrics(self, game_id: str, team_id: int | None = None) -> list[sqlite3.Row]:
        if team_id is None:
            return self._db.execute(
                "SELECT * FROM metric WHERE game_id = ? ORDER BY team_id, checkpoint_s, name", (game_id,)
            ).fetchall()
        return self._db.execute(
            "SELECT * FROM metric WHERE game_id = ? AND team_id = ? ORDER BY checkpoint_s, name",
            (game_id, team_id),
        ).fetchall()

    def roles(self, game_id: str) -> list[sqlite3.Row]:
        return self._db.execute(
            "SELECT * FROM role WHERE game_id = ? ORDER BY team_id", (game_id,)
        ).fetchall()

    def metrics_version(self, game_id: str) -> int | None:
        row = self._db.execute(
            "SELECT version FROM match_metrics WHERE game_id = ?", (game_id,)
        ).fetchone()
        return None if row is None else row["version"]

    def games_with_events(self) -> list[str]:
        return [
            r["game_id"]
            for r in self._db.execute(
                "SELECT game_id FROM match WHERE events_available = 1 ORDER BY start_time DESC, game_id"
            )
        ]

    def games_needing_metrics(self, version: int) -> list[str]:
        """Matches with events whose metrics are missing or computed by an older version."""
        return [
            r["game_id"]
            for r in self._db.execute(
                """
                SELECT m.game_id FROM match m
                LEFT JOIN match_metrics mm ON mm.game_id = m.game_id
                WHERE m.events_available = 1 AND (mm.version IS NULL OR mm.version != ?)
                ORDER BY m.start_time DESC, m.game_id
                """,
                (version,),
            )
        ]

    # -- benchmark queries ----------------------------------------------------

    def my_matches(self, user_id: int, limit: int = 20) -> list[sqlite3.Row]:
        """Matches this user played, newest first, with their team, result, spot and role."""
        return self._db.execute(
            """
            SELECT m.game_id, m.start_time, m.map, m.gamemode, m.duration_ms,
                   m.events_available, p.team_id, p.won, p.spot, r.role, mm.version AS metrics_version
            FROM match m
            JOIN player p ON p.game_id = m.game_id AND p.user_id = ?
            LEFT JOIN role r ON r.game_id = m.game_id AND r.team_id = p.team_id
            LEFT JOIN match_metrics mm ON mm.game_id = m.game_id
            ORDER BY m.start_time DESC, m.game_id
            LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()

    def matches_by_name(self, name: str) -> list[sqlite3.Row]:
        """game_id, user_id, metrics_version of every match someone played as `name` (ASCII case ignored), newest first."""
        return self._db.execute(
            """
            SELECT p.game_id, p.user_id, mm.version AS metrics_version
            FROM player p
            JOIN match m ON m.game_id = p.game_id
            LEFT JOIN match_metrics mm ON mm.game_id = p.game_id
            WHERE p.name = ? COLLATE NOCASE
            ORDER BY m.start_time DESC
            """,
            (name,),
        ).fetchall()

    def my_team(self, game_id: str, user_id: int) -> int | None:
        """This user's team_id in the given match, or None if they didn't play in it."""
        row = self._db.execute(
            "SELECT team_id FROM player WHERE game_id = ? AND user_id = ?", (game_id, user_id)
        ).fetchone()
        return None if row is None else row["team_id"]

    def match_metrics_wide(self, game_id: str) -> dict[int, dict[int, dict[str, float | None]]]:
        """{team_id: {checkpoint_s: {name: value}}} for one match."""
        out: dict[int, dict[int, dict[str, float | None]]] = {}
        for r in self.metrics(game_id):
            out.setdefault(r["team_id"], {}).setdefault(r["checkpoint_s"], {})[r["name"]] = r["value"]
        return out

    def spot_metrics_wide(
        self, map_name: str, spot: str, *, exclude_user: int | None, version: int | None = None
    ) -> dict[tuple[str, int], dict[int, dict[str, float | None]]]:
        """{(game_id, team_id): {checkpoint_s: {name: value}}} for every team that
        played position `spot` on `map_name`, except teams played by
        `exclude_user` (None = keep everyone), and only matches computed at
        `version` when given. Empty when no such team has metrics. Unordered;
        callers nest by key -- an ORDER BY here forces SQLite to walk the
        whole metric table in PK order instead of driving off the much
        smaller player table."""
        sql = """
            SELECT mt.game_id, mt.team_id, mt.checkpoint_s, mt.name, mt.value
            FROM metric mt
            JOIN player p ON p.game_id = mt.game_id AND p.team_id = mt.team_id
            JOIN match m ON m.game_id = mt.game_id
        """
        where, args = ["m.map = ?", "p.spot = ?"], [map_name, spot]
        if exclude_user is not None:
            where.append("p.user_id != ?")
            args.append(exclude_user)
        if version is not None:
            sql += " JOIN match_metrics mm ON mm.game_id = mt.game_id"
            where.append("mm.version = ?")
            args.append(version)
        out: dict[tuple[str, int], dict[int, dict[str, float | None]]] = {}
        for r in self._db.execute(sql + " WHERE " + " AND ".join(where), args):
            out.setdefault((r["game_id"], r["team_id"]), {}).setdefault(r["checkpoint_s"], {})[r["name"]] = r["value"]
        return out

    # -- milestones -----------------------------------------------------------

    def milestones(self, game_id: str, team_id: int | None = None) -> list[sqlite3.Row]:
        if team_id is None:
            return self._db.execute(
                "SELECT * FROM milestone WHERE game_id = ? ORDER BY team_id, at_s, milestone_id", (game_id,)
            ).fetchall()
        return self._db.execute(
            "SELECT * FROM milestone WHERE game_id = ? AND team_id = ? ORDER BY at_s, milestone_id",
            (game_id, team_id),
        ).fetchall()

    def milestone_stats(
        self, map_name: str, spot: str, *, version: int, exclude_user: int, min_skill_quantile: float = 0.75,
        team_filter: Callable[[dict[str, float]], bool] | None = None,
    ) -> dict[str, MilestoneStat]:
        """Data targets for a playbook on (map_name, spot).

        Cohort: every team with that position on that map in a match computed
        at `version`, except `exclude_user`'s. Top cohort: teams whose skill is
        at or above the nearest-rank `min_skill_quantile` of the cohort's
        skills (teams without a skill are left out). `min_skill_quantile` must
        be in (0, 1].

        Once the top cohort is non-empty, every id in
        `barcoach.milestones.MILESTONE_IDS` is returned -- a milestone no
        top-cohort team reached comes back as a true zero,
        `MilestoneStat(None, 0, n_cohort)`, rather than being absent from the
        result. The result is `{}` only when the cohort itself is empty or
        every team's skill is null (so there is no top cohort to report on).

        `team_filter` (a playbook variant's matcher) is called with each top
        team's `{milestone_id: at_s}` (`{}` for a team with none) and keeps
        only the teams it accepts -- medians, `n_hit` and `n_cohort` then
        describe the top-quartile teams on that line. The quantile is taken
        before the filter. `{}` when no top team passes it.
        """
        # Imported here, not at module level: barcoach.milestones ->
        # barcoach.events -> barcoach.store would otherwise be a circular
        # import at load time.
        from barcoach.milestones import MILESTONE_IDS

        if not (0 < min_skill_quantile <= 1):
            raise ValueError(f"min_skill_quantile must be in (0, 1], got {min_skill_quantile!r}")

        cut, top_rows = self.top_position_teams(
            map_name, spot, version=version, exclude_user=exclude_user, quantile=min_skill_quantile
        )
        if cut is None:
            return {}
        top = {(r["game_id"], r["team_id"]) for r in top_rows}
        every = self.position_team_milestones(map_name, spot)
        reached: dict[tuple[str, int], dict[str, float]] = {k: dict(every.get(k, {})) for k in top}
        if team_filter is not None:
            reached = {k: m for k, m in reached.items() if team_filter(m)}
            if not reached:
                return {}
        hits: dict[str, list[float]] = {}
        for m in reached.values():
            for mid, at in m.items():
                hits.setdefault(mid, []).append(at)
        return {
            mid: MilestoneStat(
                statistics.median(hits[mid]) if mid in hits else None,
                len(hits.get(mid, ())),
                len(reached),
            )
            for mid in MILESTONE_IDS
        }

    def position_team_milestones(self, map_name: str, spot: str) -> dict[tuple[str, int], dict[str, float]]:
        """{(game_id, team_id): {milestone_id: at_s}} for every team on (map, spot)
        that reached at least one milestone, across the whole history.

        Deliberately no version/user filter and no ORDER BY: callers intersect
        the keys with a version-filtered cohort of their own. ORDER BY is
        avoided in cross-history queries (Phase 3b-1: it forced a full scan of
        ~785k rows -- 2.8 s -> 75 ms without it).
        """
        out: dict[tuple[str, int], dict[str, float]] = {}
        rows = self._db.execute(
            """
            SELECT ms.game_id, ms.team_id, ms.milestone_id, ms.at_s
            FROM milestone ms
            JOIN player p ON p.game_id = ms.game_id AND p.team_id = ms.team_id
            JOIN match m ON m.game_id = ms.game_id
            WHERE m.map = ? AND p.spot = ?
            """,
            (map_name, spot),
        )
        for r in rows:
            out.setdefault((r["game_id"], r["team_id"]), {})[r["milestone_id"]] = r["at_s"]
        return out

    def position_players(self, map_name: str, spot: str) -> list[sqlite3.Row]:
        """game_id, user_id, name, won, start_time and enemy_skill (the average
        skill of the other ally team, null when unknown) for every player on
        (map, spot) in the history. Unordered."""
        return self._db.execute(
            """
            SELECT p.game_id, p.user_id, p.name, p.won, m.start_time,
                   (SELECT AVG(q.skill) FROM player q
                    WHERE q.game_id = p.game_id AND q.ally_team_id != p.ally_team_id) AS enemy_skill
            FROM player p
            JOIN match m ON m.game_id = p.game_id
            WHERE m.map = ? AND p.spot = ?
            """,
            (map_name, spot),
        ).fetchall()

    def top_position_teams(
        self, map_name: str, spot: str, *, version: int, exclude_user: int, quantile: float = 0.75
    ) -> tuple[float | None, list[sqlite3.Row]]:
        """The top-skill cohort on (map_name, spot): (skill cut, rows of game_id, team_id, skill, user_id).

        Cohort: every team with that position on that map in a match computed
        at `version`, except `exclude_user`'s. Top: teams whose skill is at or
        above the nearest-rank `quantile` of the cohort's skills (teams without
        a skill are left out). (None, []) when no cohort team has a skill.
        `quantile` must be in (0, 1]. Rows are unordered. Shared by
        `milestone_stats` (playbook targets) and `buildorder` (which also uses
        `user_id` to measure how many distinct players the reference has).
        """
        if not (0 < quantile <= 1):
            raise ValueError(f"quantile must be in (0, 1], got {quantile!r}")
        cohort = self._db.execute(
            """
            SELECT p.game_id, p.team_id, p.skill, p.user_id
            FROM player p
            JOIN match m ON m.game_id = p.game_id
            JOIN match_metrics mm ON mm.game_id = p.game_id
            WHERE m.map = ? AND p.spot = ? AND p.user_id != ? AND mm.version = ?
            """,
            (map_name, spot, exclude_user, version),
        ).fetchall()
        skills = sorted(r["skill"] for r in cohort if r["skill"] is not None)
        if not skills:
            return None, []
        # round() first: e.g. 0.28 * 25 == 7.000000000000001 in float, and a
        # naive ceil() of that would push the rank one team too high.
        rank = math.ceil(round(quantile * len(skills), 9)) - 1
        cut = skills[max(0, rank)]
        return cut, [r for r in cohort if r["skill"] is not None and r["skill"] >= cut]

    def teams_with_milestone(self, map_name: str, spot: str, milestone_id: str) -> set[tuple[str, int]]:
        """(game_id, team_id) of every team on (map_name, spot) that reached `milestone_id`.

        Deliberately no version filter: callers intersect this with a
        version-filtered cohort of their own (e.g. `buildorder`'s reference,
        already restricted to teams computed at the current version), so
        filtering by version here again would only narrow that intersection
        for no benefit.
        """
        rows = self._db.execute(
            """
            SELECT ms.game_id, ms.team_id
            FROM milestone ms
            JOIN player p ON p.game_id = ms.game_id AND p.team_id = ms.team_id
            JOIN match m ON m.game_id = ms.game_id
            WHERE m.map = ? AND p.spot = ? AND ms.milestone_id = ?
            """,
            (map_name, spot, milestone_id),
        )
        return {(r["game_id"], r["team_id"]) for r in rows}

    # -- explore (metric signals) --------------------------------------------

    def position_groups(self, version: int) -> list[tuple[str, str]]:
        """Every (map, spot) with at least one team in a match computed at `version`, sorted."""
        rows = self._db.execute(
            """
            SELECT DISTINCT m.map, p.spot
            FROM player p
            JOIN match m ON m.game_id = p.game_id
            JOIN match_metrics mm ON mm.game_id = p.game_id
            WHERE mm.version = ? AND p.spot IS NOT NULL
            """,
            (version,),
        )
        return sorted((r["map"], r["spot"]) for r in rows)

    def position_teams(self, map_name: str, spot: str, *, version: int) -> list[sqlite3.Row]:
        """Every team on (map, spot) in matches computed at `version`: game_id,
        team_id, ally_team_id, skill, skill_uncertainty, won. Unordered."""
        return self._db.execute(
            """
            SELECT p.game_id, p.team_id, p.ally_team_id, p.skill, p.skill_uncertainty, p.won
            FROM player p
            JOIN match m ON m.game_id = p.game_id
            JOIN match_metrics mm ON mm.game_id = p.game_id
            WHERE m.map = ? AND p.spot = ? AND mm.version = ?
            """,
            (map_name, spot, version),
        ).fetchall()

    def uncertainty_cut(self, quantile: float) -> float | None:
        """Nearest-rank `quantile` of every player's skill_uncertainty in the
        database (None when no player has one)."""
        if not 0 < quantile <= 1:
            raise ValueError(f"quantile must be in (0, 1], got {quantile!r}")
        vals = sorted(r[0] for r in self._db.execute(
            "SELECT skill_uncertainty FROM player WHERE skill_uncertainty IS NOT NULL"))
        if not vals:
            return None
        return vals[max(0, math.ceil(round(quantile * len(vals), 9)) - 1)]

    def replace_metric_signals(
        self, groups: list[tuple[str, str]] | None, signals: list, *, version: int, computed_at: str
    ) -> None:
        """Replace the rows of every (map, spot) in `groups` with `signals`
        (Signal-like objects: map_name, spot, checkpoint_s, metric, n_pairs,
        concordance, ci_lo, ci_hi, p, q, win_n, win_concordance, win_p,
        direction, verdict), in one transaction. Other groups are untouched.

        `groups=None` means a full explore run: the WHOLE table is cleared
        first (so a group that no longer has matches at the current version
        doesn't keep stale rows forever), then every signal is inserted --
        spec §4. When `groups` is given (a partial run), every signal must
        belong to one of `groups`; otherwise raises ValueError before
        touching the database (spec §7: fail loudly rather than silently
        writing a signal into a group the caller didn't ask to replace)."""
        if groups is not None:
            bad = sorted({(s.map_name, s.spot) for s in signals} - set(groups))
            if bad:
                raise ValueError(f"signals for groups not in `groups`: {bad!r}")
        with self._db:
            if groups is None:
                self._db.execute("DELETE FROM metric_signal")
            else:
                self._db.executemany("DELETE FROM metric_signal WHERE map_name = ? AND spot = ?", groups)
            self._db.executemany(
                """
                INSERT INTO metric_signal (map_name, spot, checkpoint_s, metric, n_pairs, concordance, ci_lo,
                    ci_hi, p, q, win_n, win_concordance, win_p, direction, verdict, metrics_version, computed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (s.map_name, s.spot, s.checkpoint_s, s.metric, s.n_pairs, s.concordance, s.ci_lo, s.ci_hi,
                     s.p, s.q, s.win_n, s.win_concordance, s.win_p, s.direction, s.verdict, version, computed_at)
                    for s in signals
                ],
            )

    def metric_signals(self, map_name: str, spot: str) -> list[sqlite3.Row]:
        """One group's rows, ordered by (checkpoint_s, metric); small cache table, so the ORDER BY is fine."""
        return self._db.execute(
            "SELECT * FROM metric_signal WHERE map_name = ? AND spot = ? ORDER BY checkpoint_s, metric",
            (map_name, spot),
        ).fetchall()

    def metric_signal_directions(self) -> set[tuple[str, int]]:
        """Distinct (metric, direction) pairs in metric_signal -- the directions explore wrote them under."""
        return {(r[0], r[1]) for r in self._db.execute("SELECT DISTINCT metric, direction FROM metric_signal")}

    def metric_signal_versions(self) -> set[int]:
        """Distinct metrics_version values in metric_signal (empty set when never explored)."""
        return {r[0] for r in self._db.execute("SELECT DISTINCT metrics_version FROM metric_signal")}

    # -- trends (the user's matches per position) --------------------------------------

    def my_positions(self, user_id: int, *, version: int, min_matches: int) -> list[tuple[str, str, int]]:
        """(map, spot, count) for every position where `user_id` has at least
        `min_matches` matches computed at `version`, by map, then count descending.
        Only the user's own matches are read, so the ORDER BY is cheap."""
        rows = self._db.execute(
            """
            SELECT m.map, p.spot, COUNT(*) AS n
            FROM player p
            JOIN match m ON m.game_id = p.game_id
            JOIN match_metrics mm ON mm.game_id = p.game_id
            WHERE p.user_id = ? AND mm.version = ? AND p.spot IS NOT NULL
            GROUP BY m.map, p.spot
            HAVING COUNT(*) >= ?
            ORDER BY m.map, n DESC, p.spot
            """,
            (user_id, version, min_matches),
        )
        return [(r["map"], r["spot"], r["n"]) for r in rows]

    def my_position_matches(
        self, user_id: int, map_name: str, spot: str, *, version: int, limit: int | None
    ) -> list[sqlite3.Row]:
        """game_id, team_id, start_time of the user's last `limit` matches on (map, spot)
        computed at `version`, newest first; `limit=None` = all of them."""
        return self._db.execute(
            """
            SELECT p.game_id, p.team_id, m.start_time
            FROM player p
            JOIN match m ON m.game_id = p.game_id
            JOIN match_metrics mm ON mm.game_id = p.game_id
            WHERE p.user_id = ? AND m.map = ? AND p.spot = ? AND mm.version = ?
            ORDER BY m.start_time DESC, p.game_id
            LIMIT ?
            """,
            (user_id, map_name, spot, version, -1 if limit is None else limit),   # LIMIT -1 = no limit
        ).fetchall()
