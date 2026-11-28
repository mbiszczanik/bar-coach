"""Position milestones: when a team first reached each step of a build line.

Computed for every team of every match by `compute` and stored in the
`milestone` table, so a playbook's targets can come from the whole history.
A team gets a milestone only if it reached it -- never a placeholder.
Detector rules and the fixture evidence behind them: spec 3b section 3.
"""

from __future__ import annotations

from dataclasses import dataclass

from barcoach.events import MatchEvents
from barcoach.metrics import FPS, definition, is_commander_selfd

# Catalogue order = the order rows are written and listed.
MILESTONE_IDS: tuple[str, ...] = (
    "t1_geo",
    "metal_donated",
    "t2_con_received",
    "t2_mex",
    "adv_geo",
    "fusion",
    "t2_lab",
    "commander_selfd",
    # Choices and plays (spec playbook-variants section 2): a playbook lists
    # them as optional steps.
    "vent_advanced",
    "vent_safe",
    "air_plant",
    "bomber_pack",
    "stealth_raid",
    "t2_artillery",
    "static_defense",
)

# Build-start detectors by definition name. Every name must exist in the
# fixtures' unitDefinitions (tested). No Legion names: the data has none.
MILESTONE_DEFS: dict[str, frozenset[str]] = {
    "t1_geo": frozenset({"armgeo", "corgeo", "armuwgeo", "coruwgeo"}),
    # T2 on the geo vent -- alternatives for the same slot: Advanced Geothermal (hazardous,
    # 1 250 E), Prude (armgmm, safe, 750 E) or Cerberus (corbhmth, 450 E + artillery).
    "adv_geo": frozenset({"armageo", "corageo", "armuwageo", "coruwageo", "armgmm", "corbhmth"}),
    "t2_mex": frozenset({"armmoho", "cormoho", "armuwmme", "coruwmme"}),
    "fusion": frozenset({"armfus", "corfus", "armckfus", "armafus", "corafus", "armuwfus", "coruwfus"}),
    # Which T2 sits on the vent -- `adv_geo` above counts either.
    "vent_advanced": frozenset({"armageo", "corageo", "armuwageo", "coruwageo"}),
    "vent_safe": frozenset({"armgmm", "corbhmth"}),
    "air_plant": frozenset({"armap", "corap"}),
    "stealth_raid": frozenset({"armgremlin", "corsktl"}),
    "t2_artillery": frozenset({"armmart", "armmerl", "cormart", "corvroc"}),
}

# Counted plays: the milestone is the build start of the Nth unit of the set.
BOMBERS: frozenset[str] = frozenset({"armthund", "corshad", "armpnix", "corhurc", "armliche"})
BOMBER_PACK_MIN = 6   # lower quartile of bombers by 12:00 among Geo teams that build any
DEFENSE_TOWERS: frozenset[str] = frozenset({
    "armllt", "armbeamer", "armhlt", "armclaw", "armguard", "armpb", "armamb", "armrl", "armcir", "armferret",
    "armflak", "armmercury",
    "corllt", "corhllt", "corhlt", "cormaw", "corpun", "cortoast", "corvipe", "corrl", "cormadsam", "corflak",
    "corerad", "corscreamer",
})
DEFENSE_MIN = 5       # separates the defensive Geo from the one or two towers most build
COUNTED: dict[str, tuple[frozenset[str], int]] = {
    "bomber_pack": (BOMBERS, BOMBER_PACK_MIN),
    "static_defense": (DEFENSE_TOWERS, DEFENSE_MIN),
}

# Structures only a T2 constructor can build: building one before owning a T2
# builder means the constructor was given to this team.
T2_STRUCTURES: frozenset[str] = MILESTONE_DEFS["t2_mex"] | MILESTONE_DEFS["adv_geo"] | MILESTONE_DEFS["fusion"]

# A deliberate donation is one 15-s teamStats window in which metalSent rose
# by at least this much, before the team's own T2 lab. Later >=400 jumps are
# mostly storage overflow, which the gate excludes.
DONATION_MIN_METAL = 400.0


@dataclass(frozen=True)
class MilestoneRow:
    team_id: int
    milestone_id: str
    at_s: float


def _is_t2_factory(d: dict) -> bool:
    return bool(d["isFactory"]) and d["unitGroup"] == "buildert2"


def _is_t2_builder(d: dict) -> bool:
    return not d["isFactory"] and d["unitGroup"] == "buildert2"


def team_milestones(ev: MatchEvents, team: int) -> dict[str, float]:
    """{milestone_id: in-game seconds} for the milestones `team` reached."""
    out: dict[str, float] = {}
    own_t2_builder = False
    counts = dict.fromkeys(COUNTED, 0)
    for e in ev.created.get(team, []):
        d = definition(ev, e["definitionID"])
        name = d["definitionName"]
        at = e["frame"] / FPS
        for mid, names in MILESTONE_DEFS.items():
            if name in names:
                out.setdefault(mid, at)
        for mid, (names, n) in COUNTED.items():
            if name in names:
                counts[mid] += 1
                if counts[mid] == n:
                    out[mid] = at
        if _is_t2_factory(d):
            out.setdefault("t2_lab", at)
        if name in T2_STRUCTURES and not own_t2_builder:
            out.setdefault("t2_con_received", at)
        # Non-factory buildert2 also covers non-builders (spies, decoy
        # commanders, air pads): this can miss a real hand-off. Intentionally
        # conservative -- fails to absent, never invents a hand-off.
        if _is_t2_builder(d):
            own_t2_builder = True

    # t2_lab (if any) is already known from the pass above, so the gate below
    # can compare against it.
    t2_lab = out.get("t2_lab")
    prev: float | None = None
    for s in ev.samples.get(team, []):
        sent = s.ts["metalSent"]
        if prev is not None and sent - prev >= DONATION_MIN_METAL:
            at = s.frame / FPS
            if t2_lab is None or at < t2_lab:
                out["metal_donated"] = at
            break
        prev = sent

    for e in ev.killed:
        if e["teamID"] == team and is_commander_selfd(ev, e):
            out["commander_selfd"] = e["frame"] / FPS
            break
    return out


def compute_match_milestones(ev: MatchEvents) -> list[MilestoneRow]:
    rows: list[MilestoneRow] = []
    for team in ev.teams:
        reached = team_milestones(ev, team)
        rows.extend(MilestoneRow(team, mid, reached[mid]) for mid in MILESTONE_IDS if mid in reached)
    return rows
