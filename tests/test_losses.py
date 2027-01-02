"""`losses` on one small invented match."""

from __future__ import annotations

import re

import pytest

from barcoach import cli
from barcoach.raw import RawStore
from barcoach.store import Store
from tests.conftest import FULL_MATCH, MY_USER_ID


def _def(i: int, internal: str, name: str, **kw) -> dict:
    return {"definitionID": i, "definitionName": internal, "name": name, "metalCost": 50, "weaponCount": 0,
            "speed": 0, "buildPower": 0, "attackRange": 0, "unitGroup": "", "isCommander": False,
            "isMetalExtractor": False, "isFactory": False, **kw}


DEFS = [
    _def(1, "armmex", "Metal Extractor", isMetalExtractor=True),
    _def(2, "armck", "Construction Bot", speed=36, buildPower=80, unitGroup="builder"),
    _def(3, "armpw", "Pawn", speed=80, attackRange=180),
    _def(4, "corcom", "Cortex Commander", speed=37, buildPower=300, unitGroup="builder", isCommander=True),
    _def(5, "corstorm", "Aggravator", speed=50, attackRange=475),
    _def(6, "armspy", "Ghost", speed=60, buildPower=50, unitGroup="emp"),
]


@pytest.fixture
def root(tmp_path, monkeypatch, fixture_raw):
    """A data root with one match: my team, an enemy team and the losses below."""
    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    match = fixture_raw.read(FULL_MATCH, "match")
    me = next(p for p in match["players"] if p["userID"] == MY_USER_ID)
    enemy = next(p for p in match["players"] if p["allyTeamID"] != me["allyTeamID"])
    mine = me["teamID"]

    def made(unit: int, definition: int, second: int, team: int = mine) -> dict:
        return {"teamID": team, "unitID": unit, "definitionID": definition, "frame": second * 30}

    def killed(unit: int, definition: int, second: int, by: int | None = None, weapon: int = 7, team: int = mine,
               at: tuple[int, int] = (100, 100), frm: tuple[int, int] = (400, 500)) -> dict:
        e = {"teamID": team, "unitID": unit, "definitionID": definition, "frame": second * 30,
             "weaponDefinitionID": weapon, "killedX": at[0], "killedZ": at[1], "attackerID": None,
             "attackerTeam": None, "attackerDefinitionID": None, "attackerX": None, "attackerZ": None}
        if by is not None:
            e.update(attackerID=99, attackerTeam=enemy["teamID"], attackerDefinitionID=by, attackerX=frm[0], attackerZ=frm[1])
        return e

    no_position = killed(13, 1, 400, by=5)
    no_position.update(attackerX=None, attackerZ=None)
    events = {
        "gameID": match["id"], "unitDefinitions": DEFS, "teamStats": [], "extraStats": [], "teamDiedEvents": [],
        "unitsCreated": [made(1, 4, 0), made(10, 1, 20), made(11, 2, 65), made(12, 3, 70), made(13, 1, 80),
                         made(14, 1, 90), made(15, 1, 95), made(16, 6, 99), made(10, 1, 350),
                         made(50, 1, 5, team=enemy["teamID"])],
        "unitsKilled": [
            no_position,
            killed(11, 2, 300),                          # no attacker
            killed(10, 1, 245, by=5),                    # 500 units away
            killed(12, 3, 250, by=5),                    # an army unit: not listed
            killed(16, 6, 251, by=5),                    # builds, but is no constructor
            killed(14, 1, 260, weapon=-12),              # reclaimed by me: not a loss
            killed(15, 1, 270, by=4, weapon=-12),        # reclaimed by an enemy: a loss
            killed(50, 1, 280, by=5, team=enemy["teamID"]),
            killed(1, 4, 500, by=5),                     # commander: not listed
            killed(10, 1, 510, by=5, frm=(100, 100)),    # the id was reused: the later start counts
        ],
    }
    (tmp_path / "data").mkdir()
    raw = RawStore(tmp_path / "data" / "raw")
    raw.write(FULL_MATCH, "match", match)
    raw.write(FULL_MATCH, "events", events)
    with Store(tmp_path / "data" / "barcoach.db") as store:
        store.upsert_match(match, events_available=True)
        store.upsert_players(match)
    return tmp_path


def _rows(out: str) -> list[list[str]]:
    return [re.split(r"\s{2,}", line.strip()) for line in out.splitlines()]


def test_losses_rows(root, capsys):
    assert cli.main(["losses", FULL_MATCH[:8], "--root", str(root)]) == 0
    assert _rows(capsys.readouterr().out) == [
        ["lost", "started", "unit", "destroyed by", "distance", "range"],
        ["4:05", "0:20", "Metal Extractor", "Aggravator", "500", "475"],
        ["4:30", "1:35", "Metal Extractor", "Cortex Commander", "500", "0"],
        ["5:00", "1:05", "Construction Bot", "?", "?", "?"],
        ["6:40", "1:20", "Metal Extractor", "Aggravator", "?", "475"],
        ["8:30", "5:50", "Metal Extractor", "Aggravator", "0", "475"],
    ]


def test_until_leaves_out_later_losses(root, capsys):
    assert cli.main(["losses", FULL_MATCH, "--until", "4:30", "--root", str(root)]) == 0
    assert [r[0] for r in _rows(capsys.readouterr().out)[1:]] == ["4:05", "4:30"]
    assert cli.main(["losses", FULL_MATCH, "--until", "0:30", "--root", str(root)]) == 0
    assert capsys.readouterr().out.strip() == "no structures or constructors lost"
    with pytest.raises(SystemExit) as e:
        cli.main(["losses", FULL_MATCH, "--until", "430", "--root", str(root)])
    assert e.value.code == 2


def test_output_names_no_player(root, capsys):
    assert cli.main(["losses", FULL_MATCH, "--root", str(root)]) == 0
    out = capsys.readouterr().out
    players = RawStore(root / "data" / "raw").read(FULL_MATCH, "match")["players"]
    assert players
    for p in players:
        assert p["name"] not in out and str(p["userID"]) not in out


def test_unknown_match_and_missing_events_exit_6(root, capsys):
    assert cli.main(["losses", "nope", "--root", str(root)]) == 6
    assert "no match for 'nope'" in capsys.readouterr().err
    (root / "data" / "raw" / FULL_MATCH / "events.json.gz").unlink()
    assert cli.main(["losses", FULL_MATCH, "--root", str(root)]) == 6
    got = capsys.readouterr()
    assert "no events" in got.err and got.out == ""
