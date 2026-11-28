# tests/test_roles.py
from __future__ import annotations

from barcoach.events import MatchEvents
from barcoach.metrics import ROLE_CHECKPOINT_S, compute_match_metrics
from barcoach.roles import assign_roles, role_shares
from tests.conftest import FULL_MATCH


def test_sixteen_teams_split_five_six_five():
    shares = {t: t / 100 for t in range(16)}          # 0.00 .. 0.15, ascending by team id
    roles = assign_roles(shares)
    assert [roles[t] for t in range(16)] == ["ECO"] * 5 + ["FLEX"] * 6 + ["FRONT"] * 5


def test_roles_follow_share_not_team_id():
    shares = {1: 0.9, 2: 0.1, 3: 0.5}
    roles = assign_roles(shares)
    assert roles == {2: "ECO", 3: "FLEX", 1: "FRONT"}


def test_null_share_gets_null_role_and_is_excluded_from_tertiles():
    shares = {1: None, 2: 0.1, 3: 0.2, 4: 0.3}
    roles = assign_roles(shares)
    assert roles[1] is None
    assert roles[2] == "ECO" and roles[3] == "FLEX" and roles[4] == "FRONT"


def test_fewer_than_three_known_shares_are_all_flex():
    assert assign_roles({1: 0.2, 2: 0.8}) == {1: "FLEX", 2: "FLEX"}
    assert assign_roles({}) == {}


def test_role_shares_reads_military_share_at_role_checkpoint(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    rows = compute_match_metrics(ev)
    shares = role_shares(rows)
    assert set(shares) == set(ev.teams)
    expected = {r.team_id: r.value for r in rows if r.name == "military_share" and r.checkpoint_s == ROLE_CHECKPOINT_S}
    assert shares == expected
    roles = assign_roles(shares)
    values = list(roles.values())
    assert values.count("ECO") == 5 and values.count("FLEX") == 5 and values.count("FRONT") == 5
    assert values.count(None) == 1   # the team that died at 4:00 has no 8:00 share


def test_role_labels_match_known_players(fixture_raw):
    """Pins the role split to invented players with different army shares."""
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    rows = compute_match_metrics(ev)
    shares = role_shares(rows)
    roles = assign_roles(shares)
    players = fixture_raw.read(FULL_MATCH, "match")["players"]
    name_by_team = {p["teamID"]: p["name"] for p in players}
    table = sorted(
        ((name_by_team[t], shares[t], roles[t]) for t in ev.teams if shares[t] is not None),
        key=lambda row: row[1],
    )
    for name, share, role in table:
        print(name, share, role)
    assert len(table) == 15   # the dead team has no share and is excluded

    by_name = {name: role for name, _, role in table}
    assert by_name["Player33"] == "ECO"     # lowest military_share
    assert by_name["Player36"] == "FLEX"     # middle military_share
    assert by_name["Player42"] == "FRONT"   # highest military_share
