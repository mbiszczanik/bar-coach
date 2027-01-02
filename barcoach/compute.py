# barcoach/compute.py
"""Compute metrics and roles for every match with events, into SQLite.

METRICS_VERSION is recorded per match. Bump it when metric definitions change;
the next `compute` run recomputes stale matches. A match that fails is counted
and reported; the rest continue.

`--game-id` bypasses the `events_available` filter; raw events on disk plus a synced match row are enough.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from barcoach.events import MatchEvents
from barcoach.metrics import compute_match_metrics
from barcoach.milestones import compute_match_milestones
from barcoach.raw import RawStore
from barcoach.roles import assign_roles, role_shares
from barcoach.store import Store

METRICS_VERSION = 8  # 3: milestones; 4: idle army, banked metal, 60-s income (spec 4a); 5: choice and play milestones; 6: stale team samples are null; 7: losses exclude deliberate removals; 8: cosmetics are not units


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class ComputeReport:
    computed: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"metrics version: {METRICS_VERSION}",
            f"computed:        {self.computed}",
            f"skipped (current): {self.skipped}",
            f"failed:          {self.failed}",
        ]
        lines += [f"error: {e}" for e in self.errors]
        return "\n".join(lines)


def compute_match(raw: RawStore, store: Store, game_id: str, *, now: Callable[[], str]) -> None:
    ev = MatchEvents.from_raw(raw, game_id)
    rows = compute_match_metrics(ev)
    shares = role_shares(rows)
    roles = assign_roles(shares)
    milestones = compute_match_milestones(ev)
    store.replace_match_metrics(
        game_id, rows, roles=roles, shares=shares, version=METRICS_VERSION, computed_at=now(),
        milestones=milestones,
    )


def compute_all(
    raw: RawStore,
    store: Store,
    *,
    force: bool = False,
    game_ids: list[str] | None = None,
    now: Callable[[], str] = _now_iso,
) -> ComputeReport:
    report = ComputeReport()
    if game_ids is not None:
        targets = list(dict.fromkeys(game_ids))
    elif force:
        targets = store.games_with_events()
    else:
        targets = store.games_needing_metrics(METRICS_VERSION)

    if not force and game_ids is None:
        report.skipped = len(store.games_with_events()) - len(targets)

    for gid in targets:
        if not force and game_ids is not None and store.metrics_version(gid) == METRICS_VERSION:
            report.skipped += 1
            continue
        if store.match(gid) is None:
            report.failed += 1
            report.errors.append(f"{gid}: not in database -- run sync first")
            continue
        try:
            compute_match(raw, store, gid, now=now)
        except Exception as e:  # counted, reported, run continues; CLI exits non-zero
            report.failed += 1
            report.errors.append(f"{gid}: {type(e).__name__}: {e}")
            continue
        report.computed += 1
    return report
