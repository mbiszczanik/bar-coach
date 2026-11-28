# barcoach/events.py
"""A typed, indexed view over one match's raw payloads.

Knows the Gex event payload shape and nothing about metrics or SQL. Validates
the keys it needs and fails loudly on drift, per the spec.
"""

from __future__ import annotations

from dataclasses import dataclass

from barcoach.raw import RawStore
from barcoach.store import SchemaError
from barcoach.store import duration_frames as frames_of

REQUIRED_EVENT_KEYS = (
    "gameID",
    "unitDefinitions",
    "unitsCreated",
    "unitsKilled",
    "teamStats",
    "extraStats",
    "teamDiedEvents",
)


@dataclass
class Sample:
    """One 15-second engine sample for one team."""

    frame: int
    ts: dict           # teamStats row (cumulative economy/combat counters)
    ex: dict | None    # extraStats row (values, build power, actions) or None if absent


@dataclass
class MatchEvents:
    game_id: str
    duration_frames: int
    defs: dict[int, dict]              # definitionID -> unit definition
    teams: list[int]                   # team ids with at least one sample, ascending
    samples: dict[int, list[Sample]]   # per team, ascending frame
    created: dict[int, list[dict]]     # per team, ascending frame
    killed: list[dict]                 # all teams, ascending frame
    died_frame: dict[int, int]         # team -> earliest team_died frame
    ally_of: dict[int, int]            # team -> allyTeamID

    @classmethod
    def from_raw(cls, raw: RawStore, game_id: str) -> MatchEvents:
        match = raw.read(game_id, "match")
        events = raw.read(game_id, "events")
        missing = [k for k in REQUIRED_EVENT_KEYS if k not in events]
        if missing:
            raise SchemaError(f"events {game_id} missing keys: {', '.join(missing)}")
        if events["gameID"] != match["id"]:
            raise SchemaError(f"events {game_id}: gameID {events['gameID']!r} != match id {match['id']!r}")
        if match.get("durationFrameCount") is None:
            raise SchemaError(f"match {game_id} missing or null key: durationFrameCount")
        return cls.from_payloads(match, events)

    @classmethod
    def from_payloads(cls, match: dict, events: dict) -> MatchEvents:
        """Build a MatchEvents from already-loaded match/events dicts.

        Row-level drift (a sample missing `frame`, etc.) surfaces as KeyError,
        not SchemaError; compute counts it per match.
        """
        defs = {d["definitionID"]: d for d in events["unitDefinitions"]}
        ex_by_key = {(e["teamID"], e["frame"]): e for e in events["extraStats"]}

        samples: dict[int, list[Sample]] = {}
        for ts in sorted(events["teamStats"], key=lambda e: (e["teamID"], e["frame"])):
            team = ts["teamID"]
            samples.setdefault(team, []).append(
                Sample(frame=ts["frame"], ts=ts, ex=ex_by_key.get((team, ts["frame"])))
            )

        created: dict[int, list[dict]] = {}
        for e in sorted(events["unitsCreated"], key=lambda e: e["frame"]):
            created.setdefault(e["teamID"], []).append(e)

        killed = sorted(events["unitsKilled"], key=lambda e: e["frame"])

        died: dict[int, int] = {}
        for e in events["teamDiedEvents"]:
            team, frame = e["teamID"], e["frame"]
            died[team] = min(frame, died.get(team, frame))

        ally_of = {p["teamID"]: p["allyTeamID"] for p in match.get("players", [])}
        frames = frames_of(match)
        if frames is None:
            raise SchemaError(f"match {match.get('id')}: durationFrameCount missing -- events need the match length")

        return cls(
            game_id=match["id"],
            duration_frames=frames,
            defs=defs,
            teams=sorted(samples),
            samples=samples,
            created=created,
            killed=killed,
            died_frame=died,
            ally_of=ally_of,
        )

    def sample_at(self, team: int, frame: int) -> Sample | None:
        """Latest sample at or before `frame`.

        None when the checkpoint is not observable: beyond the match end, at or
        after the team's death, or before the team's first sample.
        """
        if frame > self.duration_frames:
            return None
        death = self.died_frame.get(team)
        if death is not None and death <= frame:
            return None
        best: Sample | None = None
        for s in self.samples.get(team, []):
            if s.frame > frame:
                break
            best = s
        return best
