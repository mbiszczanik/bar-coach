"""Raw API payloads on disk: the source of truth.

Layout: <root>/<game_id>/<name>.json.gz. Writes are atomic (temp file + rename)
so an interrupted sync never leaves a truncated file that looks like a cache hit.

Compression is deterministic (no embedded mtime): an identical payload always
produces identical bytes. A write whose bytes match what is already on disk
is skipped entirely, so re-running a sync against unchanged data does not
touch data/raw/, so it stays clean under git.
"""

from __future__ import annotations

import gzip
import json
import os
from pathlib import Path
from typing import Any


class RawStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, game_id: str, name: str) -> Path:
        return self.root / game_id / f"{name}.json.gz"

    def has(self, game_id: str, name: str) -> bool:
        return self._path(game_id, name).exists()

    def has_events(self, game_id: str) -> bool:
        return self.has(game_id, "events")

    def has_team_stats(self, game_id: str) -> bool:
        """True if the cached events file exists and carries teamStats (reads it once)."""
        return self.has_events(game_id) and bool(self.read(game_id, "events").get("teamStats"))

    def read(self, game_id: str, name: str) -> Any:
        with gzip.open(self._path(game_id, name), "rt", encoding="utf-8") as fh:
            return json.load(fh)

    def write(self, game_id: str, name: str, payload: Any) -> None:
        """Write `payload` atomically via temp file + rename.

        The gzip stream is built with mtime=0 so byte-identical payloads
        produce byte-identical files; when the on-disk bytes already match,
        the write is skipped (no temp file, no rename, mtime untouched).

        On Windows, `os.replace` raises `PermissionError` if another process
        holds the destination open (e.g. an AV scanner); the temp file is
        left behind in that case.
        """
        final = self._path(game_id, name)
        final.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        blob = gzip.compress(data, mtime=0)  # no timestamp → identical payload, identical bytes
        if final.exists() and final.read_bytes() == blob:
            return
        tmp = final.with_suffix(".tmp")
        tmp.write_bytes(blob)
        os.replace(tmp, final)

    def game_ids(self) -> list[str]:
        if not self.root.exists():
            return []
        return sorted(
            p.name
            for p in self.root.iterdir()
            if p.is_dir() and (p / "match.json.gz").exists()
        )
