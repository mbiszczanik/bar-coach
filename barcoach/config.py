"""Runtime configuration. Everything that varies per machine lives here."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from barcoach import __version__

LARGE_TEAM = 3  # BarGamemode.LARGE_TEAM in gex.Common
CONTACT_RE = re.compile(r"[\x20-\x7e]{3,100}")   # printable ASCII: it goes into an HTTP header


@dataclass(frozen=True)
class Config:
    user_id: int
    data_dir: Path
    base_url: str = "https://gex.honu.pw"
    contact: str = ""
    min_interval_s: float = 1.0
    request_budget: int = 60
    gamemodes: frozenset[int] = frozenset({LARGE_TEAM})

    @property
    def user_agent(self) -> str:
        """The Gex API usage policy asks for contact info: `project (discord: name)`."""
        return f"bar-coach/{__version__} ({self.contact})" if self.contact else f"bar-coach/{__version__}"

    def require_contact(self) -> None:
        """Raise before any request goes out without usable contact info."""
        if not self.contact:
            raise RuntimeError(
                "BARCOACH_CONTACT is not set. The Gex API requires a User-Agent with contact info; "
                "set it to a Discord name or an e-mail address, for example 'discord: yourname'."
            )
        if not CONTACT_RE.fullmatch(self.contact):
            raise RuntimeError("BARCOACH_CONTACT must be 3 to 100 printable ASCII characters.")

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "barcoach.db"

    @property
    def playbooks_dir(self) -> Path:
        """Position playbooks live next to data/: <root>/playbooks/<map-slug>/<spot-slug>.md."""
        return self.data_dir.parent / "playbooks"

    @property
    def player_model_path(self) -> Path:
        """The player model lives next to data/: <root>/state/player-model.md."""
        return self.data_dir.parent / "state" / "player-model.md"

    @classmethod
    def from_env(cls, root: Path | None = None) -> Config:
        """Build a Config for this checkout. `root` defaults to the repo root."""
        root = root or Path(__file__).resolve().parent.parent
        uid = os.environ.get("BARCOACH_USER_ID")
        if not uid:
            raise RuntimeError(
                "BARCOACH_USER_ID is not set. "
                "Run `python -m barcoach resolve-user <your BAR name>` to find it."
            )
        try:
            user_id = int(uid)
        except ValueError:
            raise RuntimeError(
                f"BARCOACH_USER_ID must be an integer, got {uid!r}"
            ) from None
        return cls(user_id=user_id, data_dir=root / "data", contact=os.environ.get("BARCOACH_CONTACT", "").strip())
