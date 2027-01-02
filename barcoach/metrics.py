# barcoach/metrics.py
"""Checkpoint metrics per team: pure functions over MatchEvents.

Every ratio returns None (never 0) when its denominator is zero, and every
metric is None when the checkpoint is not observable for that team. See the
spec's "null, never zero" rule.

Composition sums count units by build start, not completion:
`unitsCreated.completed` is 0 for every unit in matches recorded before engine
2026.07.04, and a uniform basis keeps in-match comparisons consistent across
the whole history. `metal_spent` therefore counts metal *committed* to builds
started by the checkpoint.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from barcoach.events import MatchEvents, Sample
from barcoach.store import SchemaError

FPS = 30
CHECKPOINTS_S: tuple[int, ...] = (300, 480, 720, 960)
ROLE_CHECKPOINT_S = 480
T2_UNIT_GROUPS = frozenset({"buildert2"})
FACTIONS = ("arm", "cor", "leg")
# The events carry no field for it: a unit a player can build is named <faction><letters> ("armwin").
# Worn cosmetics ("cor_hat_viking"), seasonal decorations ("xmasball1_1") and critters are not.
_BUILDABLE = re.compile(rf"(?:{'|'.join(FACTIONS)})[^_]")

# Engine pseudo weapon id for self-destruct without an attacker.
SELFD_WEAPON_ID = -10
# Engine pseudo weapon ids (negated CSolidObject::DAMAGE_* in Recoil's SolidObject.h):
# self-destruct, reclaimed, cancelled in the factory, an abandoned build that decayed, turned
# into a feature, force-deleted (mostly the units of a player who left) and killed by Lua.
# An enemy can cause some of them.
DELIBERATE_REMOVAL_IDS = frozenset({SELFD_WEAPON_ID, -12, -16, -19, -20, -21, -22})

# Damage (HP) a team must deal in one 15-s sample for its army to count as
# fighting in that sample; below it the army's value counts as idle. Set in
# the 4a acceptance run: per-sample damage is bimodal (Supreme Isthmus, army
# > 0: 50 % deal exactly 0, only 5.7 % deal 1-99, p75 = 958), so 100 sits in
# the gap between idle and fighting and ignores stray chip damage.
IDLE_DAMAGE_MIN = 100.0

# Samples come every 15 s. A sample older than three intervals at a checkpoint
# means the stream stopped; the stat-based metrics are then None, not stale.
STALE_SAMPLE_S = 45
# Metrics read from teamStats/extraStats samples; the rest come from the event ledger.
STAT_METRICS = frozenset({
    "metal_produced", "energy_produced", "metal_excess_pct", "energy_excess_pct",
    "metal_income_rate", "army_value", "eco_value", "defense_value", "total_value",
    "build_power", "build_power_used_pct", "metal_current", "metal_banked_avg", "apm",
    "units_produced", "damage_dealt", "damage_received", "damage_per_metal",
    "damage_per_military_metal", "idle_army_share", "metal_sent", "metal_received",
    "energy_sent", "energy_received", "units_received",
})
INCOME_WINDOW_S = 60

# teamStats.metalUsed / energyUsed are never read: they equal the frame number
# in Gex, not a real economy counter.
METRIC_NAMES: tuple[str, ...] = (
    # economy (teamStats, cumulative)
    "metal_produced",
    "energy_produced",
    "metal_spent",
    "metal_excess_pct",
    "energy_excess_pct",
    "metal_income_rate",
    "mex_count",
    # tempo (extraStats snapshot + composition)
    "army_value",
    "eco_value",
    "defense_value",
    "total_value",
    "build_power",
    "build_power_used_pct",
    "metal_current",
    "metal_banked_avg",
    "apm",
    "units_produced",
    "first_t2_s",
    # combat
    "damage_dealt",
    "damage_received",
    "metal_lost",
    "units_lost",
    "metal_killed",
    "units_killed",
    "trade_ratio",
    "commander_died_s",
    "commander_selfd_s",
    # efficiency
    "military_share",
    "damage_per_metal",
    "damage_per_military_metal",
    "metal_lost_share",
    "idle_army_share",
    # sharing (teamStats, cumulative)
    "metal_sent",
    "metal_received",
    "energy_sent",
    "energy_received",
    "units_received",
)


@dataclass(frozen=True)
class MetricRow:
    team_id: int
    checkpoint_s: int
    name: str
    value: float | None


def _ratio(num: float | None, den: float | None) -> float | None:
    if num is None or den is None or den == 0:
        return None
    return num / den


def definition(ev: MatchEvents, definition_id: int) -> dict:
    d = ev.defs.get(definition_id)
    if d is None:
        raise SchemaError(f"match {ev.game_id}: unknown definitionID {definition_id}")
    return d


def is_buildable(d: dict) -> bool:
    """False for cosmetics, decorations and critters, which no player builds."""
    return _BUILDABLE.match(d["definitionName"]) is not None


def is_commander_selfd(ev: MatchEvents, e: dict) -> bool:
    """True if `e` (a `unitsKilled` row) is a commander self-destruct: no
    attacker, and the engine's self-destruct-expired damage type (see
    `SELFD_WEAPON_ID`)."""
    d = definition(ev, e["definitionID"])
    return bool(d["isCommander"]) and e["weaponDefinitionID"] == SELFD_WEAPON_ID and e["attackerID"] is None


def _ledger_at(ev: MatchEvents, team: int, frame: int) -> dict[str, float | int | None]:
    """Composition and combat sums for `team` over events up to `frame`.

    Composition counts every buildable non-commander unit whose build *started* by
    `frame`, never gated on `completed`, which is unavailable before engine
    2026.07.04 (see module docstring).

    Losses count units this team built itself (inherited units from leavers
    are ignored), so `metal_lost` and `metal_spent` share a basis and
    `mex_count` cannot go negative. Removals in `DELIBERATE_REMOVAL_IDS`
    are losses only when an enemy caused them (an enemy can reclaim a unit),
    but a mex removed that way always leaves `mex_count`.
    Kills count only enemy, buildable, non-commander units: ally-team and unresolvable-ally kills don't count, and a
    commander death is tracked separately as `commander_died_frame`, never as
    a loss or a kill. `commander_selfd_frame` is the subset of commander
    deaths with no attacker and the self-destruct damage type -- a
    deliberate eco move on Geo/Tech, not a loss.
    """
    started_cost = military_cost = 0.0
    mex_built = 0
    first_t2_frame: int | None = None
    own_units: set[int] = set()
    for e in ev.created.get(team, []):
        if e["frame"] > frame:
            break
        d = definition(ev, e["definitionID"])
        if d["isCommander"] or not is_buildable(d):
            continue
        own_units.add(e["unitID"])
        if first_t2_frame is None and d["unitGroup"] in T2_UNIT_GROUPS:
            first_t2_frame = e["frame"]          # counted from build start
        started_cost += d["metalCost"]
        if d["weaponCount"] > 0:
            military_cost += d["metalCost"]
        if d["isMetalExtractor"]:
            mex_built += 1

    metal_lost = metal_killed = 0.0
    units_lost = units_killed = mex_gone = 0
    commander_died_frame: int | None = None
    commander_selfd_frame: int | None = None
    for e in ev.killed:
        if e["frame"] > frame:
            break
        d = definition(ev, e["definitionID"])
        a, b = ev.ally_of.get(e["teamID"]), ev.ally_of.get(e.get("attackerTeam"))
        by_enemy = a is not None and b is not None and a != b
        if e["teamID"] == team:
            if d["isCommander"]:
                if commander_died_frame is None:
                    commander_died_frame = e["frame"]
                if commander_selfd_frame is None and is_commander_selfd(ev, e):
                    commander_selfd_frame = e["frame"]
            elif e["unitID"] in own_units:
                if d["isMetalExtractor"]:
                    mex_gone += 1
                if by_enemy or e["weaponDefinitionID"] not in DELIBERATE_REMOVAL_IDS:
                    metal_lost += d["metalCost"]
                    units_lost += 1
        elif e.get("attackerTeam") == team and by_enemy and not d["isCommander"] and is_buildable(d):
            metal_killed += d["metalCost"]
            units_killed += 1

    return {
        "started_cost": started_cost,
        "military_cost": military_cost,
        "mex_alive": mex_built - mex_gone,
        "first_t2_frame": first_t2_frame,
        "metal_lost": metal_lost,
        "units_lost": units_lost,
        "metal_killed": metal_killed,
        "units_killed": units_killed,
        "commander_died_frame": commander_died_frame,
        "commander_selfd_frame": commander_selfd_frame,
    }


def _window_samples(
    ev: MatchEvents, team: int, checkpoint_s: int, prev_checkpoint_s: int | None
) -> list[tuple[Sample | None, Sample]]:
    """(preceding sample, sample) for every sample of `team` with
    prev checkpoint < frame <= checkpoint (from the game start at the first
    checkpoint). The preceding sample may lie before the window; it is None
    only for the team's very first sample."""
    lo = prev_checkpoint_s * FPS if prev_checkpoint_s is not None else -1
    hi = checkpoint_s * FPS
    out: list[tuple[Sample | None, Sample]] = []
    before: Sample | None = None
    for s in ev.samples.get(team, []):
        if s.frame > hi:
            break
        if s.frame > lo:
            out.append((before, s))
        before = s
    return out


def _idle_army_share(window: list[tuple[Sample | None, Sample]]) -> float | None:
    """Share of army value (summed over the window's samples) held in samples
    where the team dealt < IDLE_DAMAGE_MIN damage. None without extraStats, or
    with no army at all (no army is not an idle army)."""
    if not window or any(s.ex is None for _, s in window):
        return None
    idle = total = 0.0
    for before, s in window:
        if before is None:
            continue
        army = s.ex["armyValue"]
        total += army
        if s.ts["damageDealt"] - before.ts["damageDealt"] < IDLE_DAMAGE_MIN:
            idle += army
    return _ratio(idle, total)


def _banked_avg(window: list[tuple[Sample | None, Sample]]) -> float | None:
    """Mean metal in storage over the window's samples; None without extraStats."""
    if not window or any(s.ex is None for _, s in window):
        return None
    return sum(s.ex["metalCurrent"] for _, s in window) / len(window)


def team_checkpoint(
    ev: MatchEvents, team: int, checkpoint_s: int, prev_checkpoint_s: int | None
) -> dict[str, float | None]:
    """All METRIC_NAMES for one team at one checkpoint. `apm` uses the window
    since the previous checkpoint (None at the first checkpoint);
    `metal_income_rate` uses the last INCOME_WINDOW_S seconds."""
    frame = checkpoint_s * FPS
    s = ev.sample_at(team, frame)
    if s is None:
        return {name: None for name in METRIC_NAMES}
    ts, ex = s.ts, s.ex
    prev = ev.sample_at(team, prev_checkpoint_s * FPS) if prev_checkpoint_s is not None else None
    if prev is not None and prev_checkpoint_s * FPS - prev.frame > STALE_SAMPLE_S * FPS:
        prev = None
    window_s = (checkpoint_s - prev_checkpoint_s) if prev is not None else None
    L = _ledger_at(ev, team, frame)
    back = ev.sample_at(team, frame - INCOME_WINDOW_S * FPS)
    window = _window_samples(ev, team, checkpoint_s, prev_checkpoint_s)

    out: dict[str, float | None] = {
        "metal_produced": ts["metalProduced"],
        "energy_produced": ts["energyProduced"],
        "metal_spent": L["started_cost"],
        "metal_excess_pct": _ratio(ts["metalExcess"], ts["metalProduced"]),
        "energy_excess_pct": _ratio(ts["energyExcess"], ts["energyProduced"]),
        "metal_income_rate": _ratio(ts["metalProduced"] - back.ts["metalProduced"], INCOME_WINDOW_S) if back else None,
        "mex_count": L["mex_alive"],
        "army_value": ex["armyValue"] if ex else None,
        "eco_value": ex["ecoValue"] if ex else None,
        "defense_value": ex["defenseValue"] if ex else None,
        "total_value": ex["totalValue"] if ex else None,
        "build_power": ex["buildPowerAvailable"] if ex else None,
        "build_power_used_pct": _ratio(ex["buildPowerUsed"], ex["buildPowerAvailable"]) if ex else None,
        "metal_current": ex["metalCurrent"] if ex else None,
        "metal_banked_avg": _banked_avg(window),
        "apm": _ratio(ex["actions"] - prev.ex["actions"], window_s / 60) if (ex and prev and prev.ex) else None,
        "units_produced": ts["unitsProduced"],
        "first_t2_s": L["first_t2_frame"] / FPS if L["first_t2_frame"] is not None else None,
        "damage_dealt": ts["damageDealt"],
        "damage_received": ts["damageReceived"],
        "metal_lost": L["metal_lost"],
        "units_lost": L["units_lost"],
        "metal_killed": L["metal_killed"],
        "units_killed": L["units_killed"],
        "trade_ratio": _ratio(L["metal_killed"], L["metal_lost"]),
        "commander_died_s": L["commander_died_frame"] / FPS if L["commander_died_frame"] is not None else None,
        "commander_selfd_s": L["commander_selfd_frame"] / FPS if L["commander_selfd_frame"] is not None else None,
        "military_share": _ratio(L["military_cost"], L["started_cost"]),
        "damage_per_metal": _ratio(ts["damageDealt"], L["started_cost"]),
        "damage_per_military_metal": _ratio(ts["damageDealt"], L["military_cost"]),
        "metal_lost_share": _ratio(L["metal_lost"], L["started_cost"]),
        "idle_army_share": _idle_army_share(window),
        "metal_sent": ts["metalSent"],
        "metal_received": ts["metalReceived"],
        "energy_sent": ts["energySent"],
        "energy_received": ts["energyReceived"],
        "units_received": ts["unitsReceived"],
    }
    if frame - s.frame > STALE_SAMPLE_S * FPS:
        for name in STAT_METRICS:
            out[name] = None
    return out


def compute_match_metrics(ev: MatchEvents) -> list[MetricRow]:
    rows: list[MetricRow] = []
    for team in ev.teams:
        for i, cp in enumerate(CHECKPOINTS_S):
            prev = CHECKPOINTS_S[i - 1] if i else None
            for name, value in team_checkpoint(ev, team, cp, prev).items():
                rows.append(MetricRow(team, cp, name, value))
    return rows
