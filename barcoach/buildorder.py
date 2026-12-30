"""Opening build order on one map position: the top quartile there against the user
(spec 2026-09-27-buildorder-design).

Reads `unitsCreated` from data/raw on demand; nothing is stored. A team's build
sequence is every non-commander unit it started before `until_s`. An item is
the k-th unit of one definition ("Lazarus #5"). The consensus is every item
that at least half of the top quartile starts, in their median order, with the user's
share and median beside it. This describes what they do differently; it does
not prove that doing it wins games.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter
from dataclasses import asdict, dataclass

from barcoach.benchmark import pct100
from barcoach.events import MatchEvents
from barcoach.metrics import FPS, definition
from barcoach.raw import RawStore
from barcoach.store import SchemaError, Store

FACTIONS = ("arm", "cor", "leg")
# The events carry no field for it: a unit a player can build is named <faction><letters> ("armwin").
# Worn cosmetics ("cor_hat_viking"), seasonal decorations ("xmasball1_1") and critters are not.
_BUILDABLE = re.compile(rf"(?:{'|'.join(FACTIONS)})[^_]")
CONSENSUS_SHARE = 0.5  # an item is in a group's build order when at least this share of its teams start it
SHARE_GAP = 0.25       # a deviation: the user's share and the top quartile's differ by at least this ...
TIME_GAP_S = 30.0      # ... or we both start it and the medians differ by at least this
TOP_QUANTILE = 0.75    # the reference: teams at or above this skill quantile (the playbook's top cohort)
MIN_REFERENCE = 20     # top-quartile teams needed after every filter
MIN_MINE = 10          # the user's matches needed after every filter
DEFAULT_LAST = 40      # the user's last N matches on the position (the trends window)
DEFAULT_UNTIL_S = 480  # 8:00
MAX_UNTIL_S = 1200     # 20:00

OPENINGS = {   # --opening value -> the factories that make it the team's first one
    "veh": ("armvp", "corvp", "legvp"),
    "bots": ("armlab", "corlab", "leglab"),
}

Build = tuple[float, str]   # (start second, definition name)
Key = tuple[str, int]   # (game_id, team_id)


def team_faction(ev: MatchEvents, team: int) -> str | None:
    """`arm`, `cor` or `leg` from the team's first commander in `unitsCreated`
    (`armcom` -> `arm`); None without a commander event or with another prefix."""
    for e in ev.created.get(team, []):
        d = definition(ev, e["definitionID"])
        if d["isCommander"]:
            prefix = d["definitionName"][:3]
            return prefix if prefix in FACTIONS else None
    return None


def team_opening(ev: MatchEvents, team: int) -> str | None:
    """`veh` or `bots` from the first Vehicle Plant or Bot Lab the team started, over the whole
    match (not cut at `until`); None when it started neither."""
    for e in ev.created.get(team, []):   # ascending frame
        name = definition(ev, e["definitionID"])["definitionName"]
        for opening, factories in OPENINGS.items():
            if name in factories:
                return opening
    return None


def build_sequence(ev: MatchEvents, team: int, until_s: float) -> list[Build]:
    """Every non-commander unit the team started before `until_s`, in frame order;
    cosmetics and decorations (`_BUILDABLE`) are left out."""
    out: list[Build] = []
    for e in ev.created.get(team, []):   # ascending frame
        t = e["frame"] / FPS
        if t >= until_s:
            break
        d = definition(ev, e["definitionID"])
        if not d["isCommander"] and _BUILDABLE.match(d["definitionName"]):
            out.append((t, d["definitionName"]))
    return out


@dataclass(frozen=True)
class ItemRow:
    name: str                   # display name ("Wind Turbine")
    definition: str             # definition name ("armwin")
    k: int                      # the k-th unit of that definition
    ref_share: float | None     # None: no team of the group lasted until the item's usual start
    ref_median_s: float | None
    my_share: float | None
    my_median_s: float | None
    deviation: bool


@dataclass(frozen=True)
class UnitCounts:
    name: str
    definition: str
    ref: list[float]            # median number started before minute 1, 2, ... (index 0 = 1:00)
    me: list[float]


@dataclass(frozen=True)
class Summary:
    consensus: list[ItemRow]
    only_me: list[ItemRow]
    deviations: list[ItemRow]
    counts: list[UnitCounts]


def _instances(seqs: list[list[Build]]) -> dict[tuple[str, int], list[tuple[float, int]]]:
    """(definition, k) -> (start second, team index) of the k-th such unit, one entry per team that has it."""
    out: dict[tuple[str, int], list[tuple[float, int]]] = {}
    for i, seq in enumerate(seqs):
        seen: Counter[str] = Counter()
        for t, d in seq:
            seen[d] += 1
            out.setdefault((d, seen[d]), []).append((t, i))
    return out


def _times(hits: list[tuple[float, int]]) -> list[float]:
    return [t for t, _ in hits]


def _share(hits: list[tuple[float, int]], ends: list[float], other_med: float | None = None) -> float | None:
    """Share of teams that start the item, among the teams that could have started it:
    a team without the item whose match ended before the median start of the teams that
    have it is censored and leaves the denominator. A group without the item uses
    `other_med`, the other group's median start. None when no team could have started it."""
    if hits:
        med = statistics.median(_times(hits))
    elif other_med is not None:
        med = other_med
    else:
        return None
    have = {i for _, i in hits}
    denom = len(hits) + sum(1 for i, e in enumerate(ends) if i not in have and e >= med)
    return len(hits) / denom if denom else None


def _gap(a: float, b: float) -> float:
    """|a - b| rounded to 9 places: 0.7 - 0.45 is 0.24999999999999994 in float."""
    return round(abs(a - b), 9)


def _counts(seqs: list[list[Build]], d: str, minutes: range) -> list[float]:
    return [float(statistics.median([sum(1 for t, x in s if x == d and t < m * 60) for s in seqs])) for m in minutes]


def _labels(present: set[str], names: dict[str, str]) -> dict[str, str]:
    """Display label for every definition in `present`: the plain display name,
    unless another present definition shares it ("Butler" for both armfark and
    armhack), in which case each is disambiguated as "name (definition)"."""
    groups: dict[str, list[str]] = {}
    for d in present:
        groups.setdefault(names.get(d, d), []).append(d)
    return {d: (f"{n} ({d})" if len(ds) > 1 else n) for n, ds in groups.items() for d in ds}


def summarize(ref: list[list[Build]], mine: list[list[Build]], *, until_s: int, names: dict[str, str],
              ref_end_s: list[float] | None = None, mine_end_s: list[float] | None = None) -> Summary:
    """Consensus, user-only items, ranked deviations and counts by minute (spec section 3).
    Both groups must be non-empty; `names` maps definition -> display name.
    `*_end_s` are the match end seconds per team (default: never censored)."""
    ref_end = ref_end_s if ref_end_s is not None else [float("inf")] * len(ref)
    mine_end = mine_end_s if mine_end_s is not None else [float("inf")] * len(mine)
    ri, mi = _instances(ref), _instances(mine)
    labels = _labels({i[0] for i in ri} | {i[0] for i in mi}, names)

    def row(item: tuple[str, int]) -> ItemRow:
        rt, mt = _times(ri.get(item, [])), _times(mi.get(item, []))
        rm = statistics.median(rt) if rt else None
        mm = statistics.median(mt) if mt else None
        rs, ms = _share(ri.get(item, []), ref_end, mm), _share(mi.get(item, []), mine_end, rm)
        both = rm is not None and mm is not None and rs >= CONSENSUS_SHARE and ms >= CONSENSUS_SHARE
        # for a user-only row, ref share < CONSENSUS_SHARE always, so `both` is
        # always False and the time rule never applies -- only the share gap can.
        dev = (rs is not None and ms is not None and _gap(ms, rs) >= SHARE_GAP) or (both and _gap(mm, rm) >= TIME_GAP_S)
        return ItemRow(labels[item[0]], item[0], item[1], rs, rm, ms, mm, dev)

    in_ref = {i for i, hs in ri.items() if (_share(hs, ref_end) or 0.0) >= CONSENSUS_SHARE}
    consensus = [row(i) for i in sorted(in_ref, key=lambda i: (statistics.median(_times(ri[i])), i))]
    mine_only = [i for i, hs in mi.items() if (_share(hs, mine_end) or 0.0) >= CONSENSUS_SHARE and i not in in_ref]
    only_me = [row(i) for i in sorted(mine_only, key=lambda i: (statistics.median(_times(mi[i])), i))]

    def rank(r: ItemRow) -> tuple[float, float, str, int]:
        time_gap = 0.0 if r.my_median_s is None or r.ref_median_s is None else _gap(r.my_median_s, r.ref_median_s)
        share_gap = 0.0 if r.my_share is None or r.ref_share is None else _gap(r.my_share, r.ref_share)
        return (-share_gap, -time_gap, r.definition, r.k)

    deviations = sorted([r for r in consensus if r.deviation] + [r for r in only_me if r.deviation], key=rank)
    minutes = range(1, until_s // 60 + 1)
    defs = list(dict.fromkeys(r.definition for r in consensus))
    counts = [UnitCounts(labels[d], d, _counts(ref, d, minutes), _counts(mine, d, minutes)) for d in defs]
    return Summary(consensus, only_me, deviations, counts)


class NotEnoughData(LookupError):
    """Too few teams to compare; the message names the count that fell short."""


@dataclass(frozen=True)
class BuildOrder:
    map_name: str
    spot: str
    faction: str
    until_s: int
    need: str | None
    skill_cut: float
    last: int
    reference_n: int
    reference_players: int    # distinct user ids among the kept reference teams
    top_player_share: float   # the largest such user's share of reference_n
    mine_n: int
    skipped: dict[str, dict[str, int]]   # "reference" / "me" -> {"no_events", "no_faction", "other_faction"}; with an opening filter also "no_factory", "other_opening"
    ended_early: dict[str, int]          # "reference" / "me" -> kept teams whose match ended before `until_s`
    consensus: list[ItemRow]
    only_me: list[ItemRow]
    deviations: list[ItemRow]
    counts: list[UnitCounts]
    opening: str | None = None      # "veh" / "bots": only teams whose first factory is that one; None: no filter


def _extract(raw: RawStore, keys: list[Key], until_s: int, with_opening: bool
             ) -> tuple[dict[Key, tuple[str | None, list[Build], float, str | None]], dict[str, str]]:
    """(faction, build sequence, end second, opening) for every team whose match has an events file, plus definition ->
    display name. Each match is read once and dropped before the next (a parsed match is large).
    The opening is None unless `with_opening`: finding it reads events past `until_s`, which a run without
    the filter must not depend on.

    A raw file that fails to parse (row-level drift, corrupt JSON, a
    definition with no usable `name`, ...) raises SchemaError naming the
    game -- exit 5, not a silent skip.
    """
    by_game: dict[str, set[int]] = {}
    for g, t in keys:
        by_game.setdefault(g, set()).add(t)
    teams: dict[Key, tuple[str | None, list[Build], float, str | None]] = {}
    names: dict[str, str] = {}
    for g in sorted(by_game):
        if not raw.has_events(g):
            continue
        try:
            ev = MatchEvents.from_raw(raw, g)
            for d in ev.defs.values():
                name = d["name"]
                if not isinstance(name, str):
                    raise SchemaError(f"events {g}: definition {d.get('definitionName')!r} has no name")
                names[d["definitionName"]] = name
            for t in sorted(by_game[g]):
                teams[(g, t)] = (team_faction(ev, t), build_sequence(ev, t, until_s), ev.duration_frames / FPS,
                                 team_opening(ev, t) if with_opening else None)
        except SchemaError:
            raise
        except (KeyError, TypeError, ValueError, OSError) as e:
            raise SchemaError(f"events {g}: {type(e).__name__}: {e}") from e
    return teams, names


def _group(keys: list[Key], teams: dict[Key, tuple[str | None, list[Build], float, str | None]], faction: str,
           opening: str | None = None) -> tuple[list[list[Build]], dict[str, int], list[Key]]:
    """Sequences of the given faction, the skip counts, and the subset of `keys` kept
    (same order as `seqs`) -- callers that need to know which teams survived
    (e.g. buildorder's player-spread stats) use the third element."""
    seqs: list[list[Build]] = []
    kept: list[Key] = []
    skipped = {"no_events": 0, "no_faction": 0, "other_faction": 0}
    if opening is not None:
        skipped |= {"no_factory": 0, "other_opening": 0}
    for k in keys:
        if k not in teams:
            skipped["no_events"] += 1
            continue
        f, seq, _, op = teams[k]
        if f is None:
            skipped["no_faction"] += 1
        elif f != faction:
            skipped["other_faction"] += 1
        elif opening is not None and op is None:
            skipped["no_factory"] += 1
        elif opening is not None and op != opening:
            skipped["other_opening"] += 1
        else:
            seqs.append(seq)
            kept.append(k)
    return seqs, skipped, kept


def run_buildorder(
    store: Store, raw: RawStore, user_id: int, map_name: str, spot: str, *, version: int,
    until_s: int = DEFAULT_UNTIL_S, need: str | None = None, faction: str | None = None, opening: str | None = None, last: int = DEFAULT_LAST,
    min_reference: int = MIN_REFERENCE, min_mine: int = MIN_MINE,
) -> BuildOrder:
    """The top quartile on (map_name, spot) against the user's last `last` matches there (spec section 2).
    Raises NotEnoughData when either group is too small after every filter."""
    cut, top = store.top_position_teams(map_name, spot, version=version, exclude_user=user_id, quantile=TOP_QUANTILE)
    if cut is None:
        raise NotEnoughData(f"no player with a skill on {spot} on {map_name} at metrics v{version}")
    ref_user = {(r["game_id"], r["team_id"]): r["user_id"] for r in top}
    ref_keys = list(ref_user)
    if need is not None:
        reached = store.teams_with_milestone(map_name, spot, need)
        ref_keys = [k for k in ref_keys if k in reached]
    my_keys = [(r["game_id"], r["team_id"])
               for r in store.my_position_matches(user_id, map_name, spot, version=version, limit=last)]
    if not my_keys:
        raise NotEnoughData(f"no matches of yours on {spot} on {map_name} at metrics v{version}")
    teams, names = _extract(raw, ref_keys + my_keys, until_s, opening is not None)
    if faction is None:
        played = Counter(teams[k][0] for k in my_keys if k in teams and teams[k][0] is not None)
        if not played:
            raise NotEnoughData(f"none of your {len(my_keys)} matches on {spot} on {map_name} has events with a commander")
        faction = min(played, key=lambda f: (-played[f], f))
    ref, ref_skipped, ref_kept = _group(ref_keys, teams, faction, opening)
    mine, my_skipped, mine_kept = _group(my_keys, teams, faction, opening)
    if len(ref) < min_reference:
        reached = f" that reached {need}" if need else ""
        raise NotEnoughData(f"only {len(ref)} top-quartile {faction}{_opening_words(opening)} teams on {spot} on {map_name}{reached}"
                            f" -- need {min_reference}")
    if len(mine) < min_mine:
        raise NotEnoughData(f"only {len(mine)} of your {faction}{_opening_words(opening)} matches on {spot} on {map_name} -- need {min_mine}")
    player_counts = Counter(ref_user[k] for k in ref_kept)
    reference_players = len(player_counts)
    top_player_share = max(player_counts.values()) / len(ref_kept)
    ref_end = [teams[k][2] for k in ref_kept]
    mine_end = [teams[k][2] for k in mine_kept]
    s = summarize(ref, mine, until_s=until_s, names=names, ref_end_s=ref_end, mine_end_s=mine_end)
    ended_early = {"reference": sum(1 for e in ref_end if e < until_s), "me": sum(1 for e in mine_end if e < until_s)}
    return BuildOrder(map_name, spot, faction, until_s, need, cut, last, len(ref), reference_players,
                      top_player_share, len(mine), {"reference": ref_skipped, "me": my_skipped}, ended_early,
                      s.consensus, s.only_me, s.deviations, s.counts, opening)


def _opening_words(opening: str | None) -> str:
    return f" {opening}-opening" if opening else ""


def _clock(s: float | None) -> str:
    if s is None:
        return "-"
    n = int(s + 0.5)
    return f"{n // 60}:{n % 60:02d}"


def _pct(share: float | None) -> str:
    return "-" if share is None else f"{pct100(share)}%"


def _row(r: ItemRow) -> str:
    suffix = f" #{r.k}"
    item = r.name[:32 - len(suffix)] + suffix
    return (f"{item:32s} {_pct(r.ref_share):>4s} {_clock(r.ref_median_s):>6s} | "
            f"{_pct(r.my_share):>4s} {_clock(r.my_median_s):>6s}")


def _skipped(d: dict[str, int]) -> str:
    out = f"{d['other_faction']} other faction, {d['no_faction']} no faction, {d['no_events']} no events"
    if "no_factory" in d:
        out += f", {d['no_factory']} no Bot Lab or Vehicle Plant, {d['other_opening']} other opening"
    return out


def render_text(bo: BuildOrder) -> str:
    reached = f", reached {bo.need}" if bo.need else ""
    opening = f", opening {bo.opening}" if bo.opening else ""
    lines = [
        f"Build order -- {bo.map_name} / {bo.spot}, {bo.faction}{opening}, until {_clock(bo.until_s)}",
        f"reference: top quartile (skill >= {bo.skill_cut:.1f}){reached}: {bo.reference_n} teams, "
        f"{bo.reference_players} players, largest one {pct100(bo.top_player_share)}%"
        f" (skipped {_skipped(bo.skipped['reference'])})",
        f"you: {bo.mine_n} of your matches here (window: your last {bo.last}; skipped {_skipped(bo.skipped['me'])})",
        f"ended before {_clock(bo.until_s)}: {bo.ended_early['reference']} top-quartile teams, {bo.ended_early['me']} of your matches"
        " (left out of an item's share once they ended before its usual start)",
        "",
        "Started by at least half of the top quartile, in their order (share, median start; ! = you differ):",
        f"{'#':>3s}  {'item':32s} {'top':>4s} {'at':>6s} | {'you':>4s} {'at':>6s}",
    ]
    lines += [f"{i:3d}  {_row(r)}{'  !' if r.deviation else ''}" for i, r in enumerate(bo.consensus, 1)]
    if bo.only_me:
        lines += ["", "Only you (at least half of your matches, under half of theirs):"]
        lines += [f"     {_row(r)}" for r in bo.only_me]
    minutes = range(1, bo.until_s // 60 + 1)
    lines += ["", "Started before each minute, median (top / you):"]
    if not minutes:
        lines.append("  (no full minute)")
    else:
        lines.append(f"  {'unit':24s} " + " ".join(f"{m}:00".rjust(7) for m in minutes))
        lines += [f"  {c.name[:24]:24s} " + " ".join(f"{a:g}/{b:g}".rjust(7) for a, b in zip(c.ref, c.me))
                  for c in bo.counts]
    return "\n".join(lines)


def render_lua(bo: BuildOrder, *, today: str) -> str:
    """A draft `build` block for the checklist widget config: consensus rows, neighbours of one unit merged."""
    steps: list[ItemRow] = []
    for r in bo.consensus:
        if not re.fullmatch(r"[a-z0-9_]+", r.definition):
            continue   # replay text: anything else could close the Lua string
        if steps and steps[-1].definition == r.definition:
            if r.k > steps[-1].k:   # each k has its own sample, so a lower k can sort later
                steps[-1] = r
        else:
            steps.append(r)
    head = re.sub(r"[\r\n]+", " ", f"{bo.spot} on {bo.map_name}, {bo.faction}"
                  + (f", opening {bo.opening}" if bo.opening else ""))
    lines = [f"-- buildorder {head}, {bo.reference_n} reference games, {today}",
             f"-- paste into lists.{bo.spot}.build",
             f"{bo.faction} = {{"]
    lines += [f'\t{{ unit = "{r.definition}", count = {r.k}, by = "{_clock(r.ref_median_s)}" }},' for r in steps]
    lines.append("},")
    return "\n".join(lines)


def to_json(bo: BuildOrder) -> str:
    doc = asdict(bo)
    if bo.opening is None:
        del doc["opening"]   # the output without --opening stays as it was
    return json.dumps(doc, indent=2)
