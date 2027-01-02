"""What destroyed a player's structures and constructors in one match, and when.

Covers units the player started themselves and applies the loss rule of
`metal_lost` (`docs/metrics.md`): a deliberate removal is a loss only when an
enemy caused it. Commanders are left out, as there.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from barcoach.events import MatchEvents
from barcoach.metrics import DELIBERATE_REMOVAL_IDS, FPS, definition, is_buildable


@dataclass(frozen=True)
class Loss:
    unit: str
    started_s: float
    lost_s: float
    killer: str | None          # unit type, never its owner
    distance: float | None      # map distance in game units (elmos)
    killer_range: float | None


def _is_target(d: dict) -> bool:
    """A structure or a constructor; not every mobile unit with build power is one."""
    return is_buildable(d) and not d["isCommander"] and (d["speed"] == 0 or d["unitGroup"].startswith("builder"))


def find_losses(ev: MatchEvents, team: int, until_s: int | None = None) -> list[Loss]:
    started: dict[int, list[int]] = {}
    for e in ev.created.get(team, []):
        started.setdefault(e["unitID"], []).append(e["frame"])
    out = []
    for e in ev.killed:
        if until_s is not None and e["frame"] > until_s * FPS:
            break
        # The engine reuses unit ids: take the latest start before this death.
        starts = [f for f in started.get(e["unitID"], []) if f <= e["frame"]]
        if e["teamID"] != team or not starts:
            continue
        d = definition(ev, e["definitionID"])
        if not _is_target(d):
            continue
        a, b = ev.ally_of.get(team), ev.ally_of.get(e.get("attackerTeam"))
        by_enemy = a is not None and b is not None and a != b
        if e["weaponDefinitionID"] in DELIBERATE_REMOVAL_IDS and not by_enemy:
            continue
        killer = distance = None
        if e.get("attackerDefinitionID") is not None:
            killer = definition(ev, e["attackerDefinitionID"])
        if e.get("attackerX") is not None and e.get("attackerZ") is not None:
            distance = math.hypot(e["killedX"] - e["attackerX"], e["killedZ"] - e["attackerZ"])
        out.append(Loss(
            unit=d["name"], started_s=starts[-1] / FPS, lost_s=e["frame"] / FPS,
            killer=killer["name"] if killer else None, distance=distance,
            killer_range=killer["attackRange"] if killer else None))
    return out


def render_losses(losses: list[Loss]) -> str:
    if not losses:
        return "no structures or constructors lost"

    def clock(s: float) -> str:
        return f"{int(s) // 60}:{int(s) % 60:02d}"

    def num(v: float | None) -> str:
        return "?" if v is None else f"{v:.0f}"

    rows = [("lost", "started", "unit", "destroyed by", "distance", "range")]
    rows += [(clock(x.lost_s), clock(x.started_s), x.unit, x.killer or "?", num(x.distance), num(x.killer_range))
             for x in losses]
    w = [max(len(r[i]) for r in rows) for i in range(6)]
    return "\n".join(
        f"{r[0]:>{w[0]}}  {r[1]:>{w[1]}}  {r[2]:<{w[2]}}  {r[3]:<{w[3]}}  {r[4]:>{w[4]}}  {r[5]:>{w[5]}}" for r in rows)
