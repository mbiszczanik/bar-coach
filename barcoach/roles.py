# barcoach/roles.py
"""Role classification: tertiles of military metal share within one match.

Bottom third ECO, middle FLEX, top third FRONT. Self-normalising per match:
no absolute thresholds, no training data. Teams with an unknown share get no
role and do not count toward the tertile boundaries.
"""

from __future__ import annotations

from barcoach.metrics import ROLE_CHECKPOINT_S, MetricRow

ECO, FLEX, FRONT = "ECO", "FLEX", "FRONT"


def role_shares(rows: list[MetricRow]) -> dict[int, float | None]:
    """military_share at the role checkpoint, per team."""
    return {
        r.team_id: r.value
        for r in rows
        if r.name == "military_share" and r.checkpoint_s == ROLE_CHECKPOINT_S
    }


def assign_roles(shares: dict[int, float | None]) -> dict[int, str | None]:
    known = sorted((share, team) for team, share in shares.items() if share is not None)
    n = len(known)
    k = n // 3
    roles: dict[int, str | None] = {team: None for team in shares}
    for i, (_, team) in enumerate(known):
        if i < k:
            roles[team] = ECO
        elif i >= n - k:
            roles[team] = FRONT
        else:
            roles[team] = FLEX
    return roles
