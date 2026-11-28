"""Rebuild the SQLite cache from data/raw without touching the network.

Every `data/raw/<id>/match.json.gz` is upserted (match + players). The
events_available flag is kept when the DB already has it set; otherwise the cached
events file is read once to see whether it carries teamStats, which also repairs a
sync that stopped between writing the events and setting the flag. Idempotent; a bad payload is counted,
reported and skipped.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field

from barcoach.raw import RawStore
from barcoach.store import SchemaError, Store


@dataclass
class ImportReport:
    matches: int = 0
    with_events: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"matches imported: {self.matches}",
            f"with events:      {self.with_events}",
            f"failed:           {self.failed}",
        ]
        lines += [f"error: {e}" for e in self.errors]
        return "\n".join(lines)


def import_raw(raw: RawStore, store: Store) -> ImportReport:
    report = ImportReport()
    for gid in raw.game_ids():
        try:
            m = raw.read(gid, "match")
            existing = store.match(gid)
            has_events = (
                existing is not None and bool(existing["events_available"])
            ) or raw.has_team_stats(gid)
            store.upsert_match(m, events_available=has_events)
            store.upsert_players(m)
        except (SchemaError, KeyError, ValueError, OSError, TypeError, EOFError, zlib.error) as e:
            # ValueError covers json.JSONDecodeError; OSError covers gzip.BadGzipFile;
            # EOFError and zlib.error cover a truncated or corrupt gzip stream.
            # TypeError: int()/str ops on a non-scalar field
            report.failed += 1
            report.errors.append(f"{gid}: {type(e).__name__}: {e}")
            continue
        report.matches += 1
        report.with_events += int(has_events)
    return report
