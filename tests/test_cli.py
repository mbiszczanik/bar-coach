# tests/test_cli.py
from __future__ import annotations

import re

import httpx
import pytest

from barcoach import cli
from barcoach.explore import LEAD_PCT_MARGIN
from tests.conftest import PROCESSED_8V8


def test_resolve_user_prints_matches(capsys, monkeypatch):
    def handler(request):
        assert request.url.path == "/api/user/search/Player01"
        return httpx.Response(
            200, json=[{"userID": 1001, "username": "Player01", "previousName": "Player01"}]
        )

    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(handler))
    rc = cli.main(["resolve-user", "Player01"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "1001" in out
    assert "Player01" in out


def test_requests_carry_the_contact_in_the_user_agent(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, json=[])

    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(handler))
    cli.main(["resolve-user", "nobody"])
    assert seen and seen[0].startswith("bar-coach/") and seen[0].endswith("(tests (discord: tester))")


def test_network_commands_refuse_without_contact(capsys, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json=[])))
    monkeypatch.delenv("BARCOACH_CONTACT")
    monkeypatch.setenv("BARCOACH_USER_ID", "1")
    assert cli.main(["resolve-user", "nobody"]) == 2
    assert "BARCOACH_CONTACT" in capsys.readouterr().err
    assert cli.main(["sync", "--root", str(tmp_path)]) == 2
    assert "BARCOACH_CONTACT" in capsys.readouterr().err
    assert calls == []


def test_resolve_user_no_match_returns_1(capsys, monkeypatch):
    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(lambda r: httpx.Response(200, json=[])))
    rc = cli.main(["resolve-user", "nobody"])
    assert rc == 1
    assert "no user" in capsys.readouterr().out


def test_sync_requires_user_id(capsys, monkeypatch, tmp_path):
    monkeypatch.delenv("BARCOACH_USER_ID", raising=False)
    rc = cli.main(["sync", "--root", str(tmp_path)])
    assert rc == 2
    assert "BARCOACH_USER_ID" in capsys.readouterr().err


def _history_handler(user_matches, game_events, event_status=200):
    def handler(request):
        p = request.url.path
        if p.startswith("/api/match/user/"):
            return httpx.Response(200, json=user_matches)
        if p.startswith("/api/game-event/"):
            if event_status == 200:
                return httpx.Response(200, json=game_events)
            return httpx.Response(event_status)
        return httpx.Response(404)
    return handler


def test_sync_runs_and_prints_summary(capsys, monkeypatch, tmp_path, user_matches, game_events):
    monkeypatch.setenv("BARCOACH_USER_ID", "1017")
    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(_history_handler(user_matches, game_events)))
    monkeypatch.setattr(cli, "_sleep", lambda s: None)
    rc = cli.main(["sync", "--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0
    assert re.search(r"matches seen:\s+3", out)
    assert re.search(r"events fetched now:\s+1", out)
    assert (tmp_path / "data" / "barcoach.db").exists()
    assert (tmp_path / "data" / "raw").is_dir()


def test_sync_budget_flag_is_passed_through(capsys, monkeypatch, tmp_path, user_matches, game_events):
    monkeypatch.setenv("BARCOACH_USER_ID", "1017")
    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(_history_handler(user_matches, game_events)))
    monkeypatch.setattr(cli, "_sleep", lambda s: None)
    rc = cli.main(["sync", "--root", str(tmp_path), "--budget", "1"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "budget exhausted" in out


def test_sync_exits_3_when_events_failed(capsys, monkeypatch, tmp_path, user_matches, game_events):
    monkeypatch.setenv("BARCOACH_USER_ID", "1017")
    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(_history_handler(user_matches, game_events, event_status=404)))
    monkeypatch.setattr(cli, "_sleep", lambda s: None)
    rc = cli.main(["sync", "--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 3
    assert "error:" in out


def test_sync_budget_zero_is_rejected(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("BARCOACH_USER_ID", "1017")
    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(lambda r: httpx.Response(500)))
    monkeypatch.setattr(cli, "_sleep", lambda s: None)
    with pytest.raises(SystemExit) as exc:
        cli.main(["sync", "--root", str(tmp_path), "--budget", "0"])
    assert exc.value.code == 2
    assert "between 1 and 300" in capsys.readouterr().err


def test_sync_budget_too_large_is_rejected(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("BARCOACH_USER_ID", "1017")
    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(lambda r: httpx.Response(500)))
    monkeypatch.setattr(cli, "_sleep", lambda s: None)
    with pytest.raises(SystemExit) as exc:
        cli.main(["sync", "--root", str(tmp_path), "--budget", "301"])
    assert exc.value.code == 2
    assert "between 1 and 300" in capsys.readouterr().err


def test_resolve_user_network_error_exits_4(capsys, monkeypatch):
    def handler(request):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(handler))
    rc = cli.main(["resolve-user", "Player01"])
    assert rc == 4
    assert "ConnectError" in capsys.readouterr().err


def test_sync_network_error_on_history_exits_4(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("BARCOACH_USER_ID", "1017")

    def handler(request):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(handler))
    monkeypatch.setattr(cli, "_sleep", lambda s: None)
    rc = cli.main(["sync", "--root", str(tmp_path)])
    assert rc == 4
    raw_dir = tmp_path / "data" / "raw"
    assert not raw_dir.exists() or list(raw_dir.iterdir()) == []


def test_real_network_is_blocked(monkeypatch, tmp_path):
    monkeypatch.setenv("BARCOACH_USER_ID", "1")
    with pytest.raises(RuntimeError, match="real network access blocked"):
        cli.main(["sync", "--root", str(tmp_path)])


def test_sync_warns_on_empty_history(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("BARCOACH_USER_ID", "1017")
    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(lambda r: httpx.Response(200, json=[])))
    monkeypatch.setattr(cli, "_sleep", lambda s: None)
    rc = cli.main(["sync", "--root", str(tmp_path)])
    assert rc == 0
    assert "no matches" in capsys.readouterr().err


def test_sync_schema_error_exits_5(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("BARCOACH_USER_ID", "1017")
    monkeypatch.setattr(cli, "_transport", lambda: httpx.MockTransport(lambda r: httpx.Response(200, json=[{"map": "x"}])))
    monkeypatch.setattr(cli, "_sleep", lambda s: None)
    rc = cli.main(["sync", "--root", str(tmp_path)])
    assert rc == 5
    assert "schema error" in capsys.readouterr().err


def _seed_fixture_db(root, fixture_raw):
    from barcoach.store import Store
    from tests.conftest import FULL_MATCH, SHORT_MATCH

    (root / "data").mkdir(parents=True, exist_ok=True)
    with Store(root / "data" / "barcoach.db") as store:
        for gid in (SHORT_MATCH, FULL_MATCH):
            m = fixture_raw.read(gid, "match")
            store.upsert_match(m, events_available=True)
            store.upsert_players(m)


def test_compute_runs_over_raw_dir(capsys, monkeypatch, tmp_path, fixture_raw):
    import shutil

    monkeypatch.setenv("BARCOACH_USER_ID", "1001")
    _seed_fixture_db(tmp_path, fixture_raw)
    shutil.copytree(fixture_raw.root, tmp_path / "data" / "raw")
    rc = cli.main(["compute", "--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0
    assert re.search(r"computed:\s+2", out)
    rc = cli.main(["compute", "--root", str(tmp_path)])
    assert rc == 0
    assert re.search(r"skipped \(current\):\s+2", capsys.readouterr().out)
    rc = cli.main(["compute", "--root", str(tmp_path), "--force"])
    assert rc == 0
    assert re.search(r"computed:\s+2", capsys.readouterr().out)


def test_compute_exits_5_on_failures(capsys, monkeypatch, tmp_path, fixture_raw):
    import shutil
    from barcoach.raw import RawStore
    from tests.conftest import SHORT_MATCH

    monkeypatch.setenv("BARCOACH_USER_ID", "1001")
    _seed_fixture_db(tmp_path, fixture_raw)
    shutil.copytree(fixture_raw.root, tmp_path / "data" / "raw")
    raw = RawStore(tmp_path / "data" / "raw")
    ev = raw.read(SHORT_MATCH, "events"); del ev["unitDefinitions"]; raw.write(SHORT_MATCH, "events", ev)
    rc = cli.main(["compute", "--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 5
    assert "error:" in out and "unitDefinitions" in out


def test_compute_game_id_flag(capsys, monkeypatch, tmp_path, fixture_raw):
    import shutil
    from tests.conftest import SHORT_MATCH

    monkeypatch.setenv("BARCOACH_USER_ID", "1001")
    _seed_fixture_db(tmp_path, fixture_raw)
    shutil.copytree(fixture_raw.root, tmp_path / "data" / "raw")
    rc = cli.main(["compute", "--root", str(tmp_path), "--game-id", SHORT_MATCH])
    assert rc == 0
    assert re.search(r"computed:\s+1", capsys.readouterr().out)


def _seed_full_match_db(root, fixture_raw):
    import shutil
    from barcoach.compute import compute_all
    from barcoach.raw import RawStore
    from barcoach.store import Store
    from tests.conftest import FULL_MATCH

    (root / "data").mkdir(parents=True, exist_ok=True)
    shutil.copytree(fixture_raw.root, root / "data" / "raw")
    with Store(root / "data" / "barcoach.db") as store:
        m = fixture_raw.read(FULL_MATCH, "match")
        store.upsert_match(m, events_available=True)
        store.upsert_players(m)
        compute_all(RawStore(root / "data" / "raw"), store, game_ids=[FULL_MATCH], now=lambda: "t")


def test_matches_lists_my_matches(capsys, monkeypatch, tmp_path, fixture_raw):
    from tests.conftest import FULL_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_full_match_db(tmp_path, fixture_raw)
    rc = cli.main(["matches", "--root", str(tmp_path), "--limit", "5"])
    out = capsys.readouterr().out
    assert rc == 0
    assert FULL_MATCH[:8] in out and "FRONT" in out and "Supreme Isthmus" in out and "loss" in out and "yes" in out


def test_analyze_text_and_json(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from tests.conftest import FULL_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_full_match_db(tmp_path, fixture_raw)
    rc = cli.main(["analyze", FULL_MATCH, "--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0 and "findings" in out and "FRONT" in out and "Supreme Isthmus" in out
    rc = cli.main(["analyze", FULL_MATCH, "--root", str(tmp_path), "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 0 and doc["game_id"] == FULL_MATCH and doc["my_role"] == "FRONT"
    assert doc["match"]["my_name"] == "Player01" and doc["match"]["map"] == "Supreme Isthmus v2.1"
    assert doc["match"]["duration_frames"] is not None
    assert doc["match"]["position"]["spot"] == "front"
    assert doc["primary"] == "spot" and set(doc["cohorts"]) == {"spot", "role"}
    assert doc["cohorts"]["spot"]["peer_count"] == 1        # the other Front team in the only match in this DB
    assert doc["cohorts"]["role"]["peer_count"] == 4
    rc = cli.main(["analyze", FULL_MATCH[:8], "--root", str(tmp_path), "--json"])   # prefix works
    assert rc == 0 and json.loads(capsys.readouterr().out)["game_id"] == FULL_MATCH
    rc = cli.main(["analyze", FULL_MATCH, "--root", str(tmp_path), "--json", "--rows"])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 0 and len(doc["cohorts"]["role"]["rows"]) == 37 * 4


def test_analyze_latest_picks_newest_with_metrics(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from barcoach.store import Store
    from tests.conftest import FULL_MATCH, MY_USER_ID, SHORT_MATCH

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_full_match_db(tmp_path, fixture_raw)
    # SHORT_MATCH is newer than FULL_MATCH but has no computed metrics (never
    # compute()'d here) -- 'latest' must skip it and still pick FULL_MATCH.
    short = dict(fixture_raw.read(SHORT_MATCH, "match"))
    short["startTime"] = "2026-09-01T00:00:00Z"
    with Store(tmp_path / "data" / "barcoach.db") as store:
        store.upsert_match(short, events_available=False)
        store.upsert_players(short)
    rc = cli.main(["analyze", "latest", "--root", str(tmp_path), "--json"])
    assert rc == 0 and json.loads(capsys.readouterr().out)["game_id"] == FULL_MATCH


def test_analyze_unknown_match_exits_6(capsys, monkeypatch, tmp_path, fixture_raw):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_full_match_db(tmp_path, fixture_raw)
    rc = cli.main(["analyze", "deadbeef", "--root", str(tmp_path)])
    assert rc == 6 and "no match" in capsys.readouterr().err


def test_analyze_ambiguous_prefix_exits_6(capsys, monkeypatch, tmp_path, fixture_raw):
    from barcoach.store import Store
    from tests.conftest import FULL_MATCH, MY_USER_ID, SHORT_MATCH

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_full_match_db(tmp_path, fixture_raw)
    # FULL_MATCH and SHORT_MATCH share no common id prefix (they start with '6'
    # and 'f' respectively), so a hand-made twin id is used instead: SHORT_MATCH's
    # own data under an id that starts with FULL_MATCH's first 4 characters,
    # giving two of the user's matches a genuinely ambiguous shared prefix.
    twin = dict(fixture_raw.read(SHORT_MATCH, "match"))
    twin["id"] = FULL_MATCH[:4] + SHORT_MATCH[4:]
    with Store(tmp_path / "data" / "barcoach.db") as store:
        store.upsert_match(twin, events_available=False)
        store.upsert_players(twin)
    rc = cli.main(["analyze", FULL_MATCH[:4], "--root", str(tmp_path)])
    assert rc == 6 and "ambiguous" in capsys.readouterr().err


def test_analyze_cohort_all(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from tests.conftest import FULL_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_full_match_db(tmp_path, fixture_raw)
    rc = cli.main(["analyze", FULL_MATCH, "--root", str(tmp_path), "--json", "--cohort", "all"])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 0 and doc["primary"] == "all" and doc["cohorts"]["all"]["peer_count"] == 15
    assert {"all", "spot", "role"} == set(doc["cohorts"])


def test_analyze_spot_cohort_over_imported_history(capsys, monkeypatch, tmp_path, fixture_raw):
    import json, shutil
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    (tmp_path / "data").mkdir()
    shutil.copytree(fixture_raw.root, tmp_path / "data" / "raw")
    assert cli.main(["import-raw", "--root", str(tmp_path)]) == 0
    assert cli.main(["compute", "--root", str(tmp_path)]) == 0
    capsys.readouterr()
    rc = cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 0 and doc["match"]["position"] == {"start_spot": "P15", "spot": "geo"}
    assert doc["primary"] == "spot" and doc["cohorts"]["spot"]["peer_count"] == 5
    rc = cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0 and "position geo (P15)" in out and "pct order: spot role" in out


def test_analyze_without_position_falls_back_to_role_and_notes_it(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from tests.conftest import FULL_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_full_match_db(tmp_path, fixture_raw)
    from barcoach.store import Store
    with Store(tmp_path / "data" / "barcoach.db") as store:
        store._db.execute("UPDATE player SET spot = NULL, start_spot = NULL WHERE game_id = ?", (FULL_MATCH,))
        store._db.commit()
    rc = cli.main(["analyze", FULL_MATCH, "--root", str(tmp_path), "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 0 and doc["primary"] == "role" and set(doc["cohorts"]) == {"role"}
    assert any("no position label" in n for n in doc["notes"])


def test_analyze_spot_cohort_empty_falls_back_and_notes_it(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from barcoach.store import Store
    from tests.conftest import FULL_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_full_match_db(tmp_path, fixture_raw)
    with Store(tmp_path / "data" / "barcoach.db") as store:   # position known, but nobody else ever played it
        store._db.execute("UPDATE player SET spot = 'nowhere' WHERE game_id = ? AND user_id = ?", (FULL_MATCH, MY_USER_ID))
        store._db.commit()
    rc = cli.main(["analyze", FULL_MATCH, "--root", str(tmp_path), "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 0 and doc["primary"] == "role" and set(doc["cohorts"]) == {"role"}
    assert any("no other" in n for n in doc["notes"])


def test_analyze_role_unknown_falls_back_to_all_and_notes_it_honestly(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from barcoach.store import Store
    from tests.conftest import FULL_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_full_match_db(tmp_path, fixture_raw)
    with Store(tmp_path / "data" / "barcoach.db") as store:
        my_team = store.my_team(FULL_MATCH, MY_USER_ID)
        store._db.execute("UPDATE role SET role = NULL WHERE game_id = ? AND team_id = ?", (FULL_MATCH, my_team))
        store._db.commit()
    rc = cli.main(["analyze", FULL_MATCH, "--root", str(tmp_path), "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 0 and set(doc["cohorts"]) == {"spot", "all"}
    assert any("role unknown" in n for n in doc["notes"])


def test_analyze_missing_user_id_exits_2(capsys, monkeypatch, tmp_path):
    monkeypatch.delenv("BARCOACH_USER_ID", raising=False)
    rc = cli.main(["analyze", "latest", "--root", str(tmp_path)])
    assert rc == 2 and "BARCOACH_USER_ID" in capsys.readouterr().err


def test_import_raw_command_then_matches_shows_spot(capsys, monkeypatch, tmp_path, fixture_raw):
    import shutil
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    (tmp_path / "data").mkdir()
    shutil.copytree(fixture_raw.root, tmp_path / "data" / "raw")
    rc = cli.main(["import-raw", "--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0 and "matches imported:" in out and "failed:           0" in out
    rc = cli.main(["matches", "--root", str(tmp_path), "--limit", "5"])
    out = capsys.readouterr().out
    assert rc == 0 and "front" in out and "spot" in out.splitlines()[0]


GEO_PLAYBOOK = """```yaml
milestones:
  - id: t1_geo
    stage: open
  - id: metal_donated
    stage: open
    target_s: 240
  - id: t2_con_received
    stage: handoff
  - id: t2_mex
    stage: eco
  - id: adv_geo
    stage: eco
  - id: t2_lab
    stage: army
  - id: commander_selfd
    stage: army
    optional: true
```
"""


def _seed_imported_history(root, fixture_raw, *, playbook: str | None):
    import shutil

    (root / "data").mkdir(parents=True, exist_ok=True)
    shutil.copytree(fixture_raw.root, root / "data" / "raw")
    assert cli.main(["import-raw", "--root", str(root)]) == 0
    assert cli.main(["compute", "--root", str(root)]) == 0
    if playbook is not None:
        p = root / "playbooks" / "supreme-isthmus-v2-1" / "geo.md"
        p.parent.mkdir(parents=True)
        p.write_text(playbook, encoding="utf-8")


def test_analyze_evaluates_the_geo_playbook(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=GEO_PLAYBOOK)
    capsys.readouterr()
    rc = cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 0 and doc["playbook"]["path"] == "playbooks/supreme-isthmus-v2-1/geo.md"
    by = {m["id"]: m for m in doc["playbook"]["milestones"]}
    assert by["metal_donated"]["at_s"] == 270.0 and by["metal_donated"]["status"] == "late"      # rule 240
    assert by["t2_con_received"]["at_s"] == pytest.approx(330.0)
    assert by["commander_selfd"]["status"] == "hit"                  # few Geo peers in fixtures -> no data target
    # the other Geo player in the fixtures (Player58) self-teched, so nobody in the top cohort
    # reached this hand-off milestone: the true zero must flow through as 0 / 0.0, not null.
    assert by["t2_con_received"]["target_n"] == 0 and by["t2_con_received"]["hit_rate"] == 0.0
    assert all(m["ahead_of"] == [] for m in doc["playbook"]["milestones"])
    rc = cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path)])
    assert rc == 0 and "playbook (playbooks/supreme-isthmus-v2-1/geo.md)" in capsys.readouterr().out


GEO_VARIANTS_PLAYBOOK = """```yaml
milestones:
  - id: t1_geo
    stage: open
  - id: metal_donated
    stage: open
    variant: eko
  - id: t2_con_received
    stage: handoff
    variant: eko
  - id: t2_lab
    stage: army
  - id: bomber_pack
    stage: plays
    optional: true
variants:
  - name: self-tech
    when: t2_lab
    unless: t2_con_received
    note: own T2 lab
  - name: eko
```
"""


def test_analyze_grades_the_line_i_played(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=GEO_VARIANTS_PLAYBOOK)
    capsys.readouterr()
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"]) == 0
    pb = json.loads(capsys.readouterr().out)["playbook"]
    by = {m["id"]: m for m in pb["milestones"]}
    # Player01 handed off: the eko line. The only other Geo in the fixtures (Player58)
    # self-teched, so the eko line has no top-quartile teams: no data, not a 0 % hit rate.
    assert (pb["variant"], pb["variant_note"], pb["variant_n"]) == ("eko", None, 0)
    assert by["t2_con_received"]["status"] == "hit" and by["t2_con_received"]["hit_rate"] is None
    assert by["bomber_pack"]["status"] == "skipped"

    monkeypatch.setenv("BARCOACH_USER_ID", "1058")                    # Player58, the self-teching Geo
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"]) == 0
    pb = json.loads(capsys.readouterr().out)["playbook"]
    assert (pb["variant"], pb["variant_note"], pb["variant_n"]) == ("self-tech", "own T2 lab", 2)
    assert [m["id"] for m in pb["milestones"]] == ["t1_geo", "t2_lab", "bomber_pack"]   # no hand-off steps
    assert all(m["status"] != "missed" for m in pb["milestones"])
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path)]) == 0
    assert "line: self-tech -- own T2 lab; top-quartile teams on this line: 2" in capsys.readouterr().out


def test_analyze_without_playbook_file_has_none(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    capsys.readouterr()
    rc = cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"])
    assert rc == 0 and json.loads(capsys.readouterr().out)["playbook"] is None


def test_analyze_refuses_a_match_computed_at_a_stale_metrics_version(capsys, monkeypatch, tmp_path, fixture_raw):
    from barcoach.compute import METRICS_VERSION
    from barcoach.store import Store
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=GEO_PLAYBOOK)
    with Store(tmp_path / "data" / "barcoach.db") as store:
        store._db.execute("UPDATE match_metrics SET version = ? WHERE game_id = ?", (METRICS_VERSION - 1, GEO_MATCH))
        store._db.commit()
    capsys.readouterr()
    rc = cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"])
    err = capsys.readouterr().err
    assert rc == 6 and f"computed at metrics v{METRICS_VERSION - 1}" in err and "run compute" in err


def test_analyze_bad_playbook_exits_6(capsys, monkeypatch, tmp_path, fixture_raw):
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook="```yaml\nmilestones:\n  - id: warp_drive\n```\n")
    capsys.readouterr()
    rc = cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path)])
    err = capsys.readouterr().err
    assert rc == 6 and "unknown milestone" in err and "geo.md" in err


# -- unit tests for the extracted _playbook_for helper -----------------------

def test_playbook_for_no_spot_is_none():
    # spot is checked before store/cfg are touched -- None stand-ins are safe here.
    assert cli._playbook_for(None, None, "gid", "Some Map", None, 1, []) is None


def test_playbook_for_empty_slug_is_none_without_raising(tmp_path):
    from barcoach.config import Config

    cfg = Config(user_id=1, data_dir=tmp_path / "data")
    notes: list[str] = []
    # "???" slugs to "" -- data (a punctuation-only map/spot label), not a malformed file.
    assert cli._playbook_for(None, cfg, "gid", "???", "geo", 1, notes) is None
    assert cli._playbook_for(None, cfg, "gid", "Some Map", "???", 1, notes) is None
    assert notes == []


def test_playbook_for_stale_version_is_none_with_a_note(monkeypatch, tmp_path, fixture_raw):
    from barcoach.compute import METRICS_VERSION
    from barcoach.config import Config
    from barcoach.store import Store
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=GEO_PLAYBOOK)
    cfg = Config(user_id=MY_USER_ID, data_dir=tmp_path / "data")
    with Store(cfg.db_path) as store:
        store._db.execute("UPDATE match_metrics SET version = ? WHERE game_id = ?", (METRICS_VERSION - 1, GEO_MATCH))
        store._db.commit()
        team = store.my_team(GEO_MATCH, MY_USER_ID)
        m = store.match(GEO_MATCH)
        notes: list[str] = []
        result = cli._playbook_for(store, cfg, GEO_MATCH, m["map"], "geo", team, notes)
    assert result is None
    assert notes == [
        f"playbook skipped: this match was computed with metrics v{METRICS_VERSION - 1}, "
        f"milestones need v{METRICS_VERSION} -- run compute"
    ]


def test_playbook_for_no_metrics_row_notes_not_computed(monkeypatch, tmp_path, fixture_raw):
    from barcoach.config import Config
    from barcoach.store import Store
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=GEO_PLAYBOOK)
    cfg = Config(user_id=MY_USER_ID, data_dir=tmp_path / "data")
    with Store(cfg.db_path) as store:
        store._db.execute("DELETE FROM match_metrics WHERE game_id = ?", (GEO_MATCH,))
        store._db.commit()
        team = store.my_team(GEO_MATCH, MY_USER_ID)
        m = store.match(GEO_MATCH)
        notes: list[str] = []
        result = cli._playbook_for(store, cfg, GEO_MATCH, m["map"], "geo", team, notes)
    assert result is None
    assert notes == ["playbook skipped: this match's metrics are not computed -- run compute"]


def test_playbook_for_malformed_file_raises_playbook_error(monkeypatch, tmp_path, fixture_raw):
    from barcoach.config import Config
    from barcoach.playbook import PlaybookError
    from barcoach.store import Store
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook="```yaml\nmilestones:\n  - id: warp_drive\n```\n")
    cfg = Config(user_id=MY_USER_ID, data_dir=tmp_path / "data")
    with Store(cfg.db_path) as store:
        team = store.my_team(GEO_MATCH, MY_USER_ID)
        m = store.match(GEO_MATCH)
        with pytest.raises(PlaybookError):
            cli._playbook_for(store, cfg, GEO_MATCH, m["map"], "geo", team, [])


def test_explore_on_fixtures_reports_small_groups_and_writes_signals(capsys, monkeypatch, tmp_path, fixture_raw):
    from barcoach.compute import METRICS_VERSION
    from barcoach.config import Config
    from barcoach.store import Store
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    capsys.readouterr()
    assert cli.main(["explore", "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Supreme Isthmus v2.1 / geo -- " in out and "no verdicts" in out
    with Store(Config.from_env(root=tmp_path).db_path) as store:
        assert store.metric_signal_versions() == {METRICS_VERSION}
        assert {r["verdict"] for r in store.metric_signals("Supreme Isthmus v2.1", "geo")} == {"insufficient"}


def test_explore_filters_by_map_and_spot(capsys, monkeypatch, tmp_path, fixture_raw):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    capsys.readouterr()
    assert cli.main(["explore", "--root", str(tmp_path), "--spot", "Geo"]) == 0
    out = capsys.readouterr().out
    assert "/ geo -- " in out and "/ front -- " not in out
    assert cli.main(["explore", "--root", str(tmp_path), "--map", "No Such Map"]) == 6
    assert "no (map, position) group" in capsys.readouterr().err


def test_explore_without_computed_matches_exits_6(capsys, monkeypatch, tmp_path):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    assert cli.main(["explore", "--root", str(tmp_path)]) == 6
    assert "run compute" in capsys.readouterr().err


def test_analyze_notes_missing_signals_and_tags_untested(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    capsys.readouterr()
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert any("metric signals missing or stale" in n for n in doc["notes"])
    assert all(f["signal"] is None for c in doc["cohorts"].values() for f in c["findings"])


def test_analyze_orders_validated_findings_first(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from barcoach.compute import METRICS_VERSION
    from barcoach.config import Config
    from barcoach.explore import Signal
    from barcoach.store import Store
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    capsys.readouterr()
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    primary = doc["primary"]
    findings = doc["cohorts"][primary]["findings"]
    assert len(findings) >= 2
    cands = [f for f in findings[1:] if abs(f["pct"] - 0.5) >= LEAD_PCT_MARGIN]
    assert cands, "fixture precondition: a non-first finding far enough from the middle to lead"
    last = cands[-1]
    mp, spot = doc["match"]["map"], doc["match"]["position"]["spot"]
    with Store(Config.from_env(root=tmp_path).db_path) as store:
        store.replace_metric_signals(
            [(mp, spot)],
            [Signal(mp, spot, last["checkpoint_s"], last["name"], 40, 0.7, 0.55, 0.82, 0.01, 0.04, 40, 0.6, 0.2,
                    last["direction"], "tracks_skill")],
            version=METRICS_VERSION, computed_at="t")
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    first = doc["cohorts"][primary]["findings"][0]
    assert (first["name"], first["checkpoint_s"]) == (last["name"], last["checkpoint_s"])
    assert first["signal"] == {"verdict": "tracks_skill", "concordance": 0.7, "q": 0.04}
    assert not any("metric signals" in n for n in doc["notes"])
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path)]) == 0
    assert "[skill 70%]" in capsys.readouterr().out


def test_analyze_promotes_a_validated_finding_from_outside_the_top_k(capsys, monkeypatch, tmp_path, fixture_raw):
    """A tracks_skill signal on a candidate that top_findings' old default (k=8)
    would have dropped must still surface -- this is what pins
    `top_findings(b, k=len(METRIC_NAMES))` in cmd_analyze; the sibling test
    above (`test_analyze_orders_validated_findings_first`) only reorders a
    finding that was already in the visible 8, so it would still pass if that
    widening were reverted to the plain `top_findings(b)`."""
    import json

    from barcoach.benchmark import benchmark_match, top_findings
    from barcoach.compute import METRICS_VERSION
    from barcoach.config import Config
    from barcoach.explore import Signal
    from barcoach.metrics import METRIC_NAMES
    from barcoach.store import Store
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    capsys.readouterr()
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    primary = doc["primary"]
    mp, spot = doc["match"]["map"], doc["match"]["position"]["spot"]

    with Store(Config.from_env(root=tmp_path).db_path) as store:
        bench = benchmark_match(store, GEO_MATCH, MY_USER_ID, cohort=primary)
        # same candidate pool cmd_analyze builds before ranking/cutting to 8.
        outside_top_k = top_findings(bench, k=len(METRIC_NAMES))[8:]
        assert outside_top_k, (
            "fixture has no 9th candidate for the primary cohort -- cannot exercise "
            "promotion of a validated finding from outside the visible top 8"
        )
        target = next((f for f in outside_top_k if abs(f.pct - 0.5) >= LEAD_PCT_MARGIN), None)
        assert target is not None, "fixture precondition: a 9th+ candidate far enough from the middle to lead"
        store.replace_metric_signals(
            [(mp, spot)],
            [Signal(mp, spot, target.checkpoint_s, target.name, 40, 0.7, 0.55, 0.82, 0.01, 0.04, 40, 0.6, 0.2,
                    target.direction, "tracks_skill")],
            version=METRICS_VERSION, computed_at="t")

    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    first = doc["cohorts"][primary]["findings"][0]
    assert (first["name"], first["checkpoint_s"]) == (target.name, target.checkpoint_s)
    assert first["signal"] == {"verdict": "tracks_skill", "concordance": 0.7, "q": 0.04}


def test_analyze_stale_signals_are_ignored_with_a_note(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from barcoach.compute import METRICS_VERSION
    from barcoach.config import Config
    from barcoach.explore import Signal
    from barcoach.store import Store
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    with Store(Config.from_env(root=tmp_path).db_path) as store:
        store.replace_metric_signals(
            [("Supreme Isthmus v2.1", "geo")],
            [Signal("Supreme Isthmus v2.1", "geo", 480, "metal_produced", 40, 0.7, 0.55, 0.82, 0.01, 0.04, 40, 0.6,
                    0.2, 1, "tracks_skill")],
            version=METRICS_VERSION - 1, computed_at="t")
    capsys.readouterr()
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert any("metric signals missing or stale" in n for n in doc["notes"])
    assert all(f["signal"] is None for c in doc["cohorts"].values() for f in c["findings"])


def _trend_root(tmp_path, user_matches, my_values, *, signals=True):
    from barcoach.config import Config
    from barcoach.store import Store
    from tests.test_trends import seed_trend_history

    with Store(Config.from_env(root=tmp_path).db_path) as store:
        seed_trend_history(store, user_matches[0], my_values, signal_metric=None if signals else False)


def test_trends_writes_the_player_model_and_prints_json(capsys, monkeypatch, tmp_path, user_matches):
    import json

    from barcoach.config import Config
    from barcoach.trends import BEGIN
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _trend_root(tmp_path, user_matches, [40.0] * 12)
    assert cli.main(["trends", "--root", str(tmp_path), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    path = Config.from_env(root=tmp_path).player_model_path
    assert doc["player_model"] == str(path)
    (pos,) = doc["positions"]
    assert (pos["spot"], pos["cells"][0]["verdict"]) == ("geo", "weakness")
    text = path.read_text(encoding="utf-8")
    assert BEGIN in text and f"## {user_matches[0]['map']} / geo -- last 12 of 12 matches" in text

    assert cli.main(["trends", "--root", str(tmp_path)]) == 0
    assert "player model: updated" in capsys.readouterr().out


def test_trends_filtered_or_custom_window_does_not_write(capsys, monkeypatch, tmp_path, user_matches):
    from barcoach.config import Config
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _trend_root(tmp_path, user_matches, [40.0] * 12)
    path = Config.from_env(root=tmp_path).player_model_path

    assert cli.main(["trends", "--root", str(tmp_path), "--spot", "Geo"]) == 0
    out = capsys.readouterr().out
    assert "weakness" in out and "player model: not written" in out

    assert cli.main(["trends", "--root", str(tmp_path), "--map", user_matches[0]["map"]]) == 0
    out = capsys.readouterr().out
    assert "weakness" in out and "player model: not written" in out

    assert cli.main(["trends", "--root", str(tmp_path), "--last", "12"]) == 0
    out = capsys.readouterr().out
    assert "weakness" in out and "player model: not written" in out

    with pytest.raises(SystemExit) as exc:
        cli.main(["trends", "--root", str(tmp_path), "--last", "0"])
    assert exc.value.code == 2

    assert not path.exists()


def test_trends_malformed_markers_exit_7(capsys, monkeypatch, tmp_path, user_matches):
    from barcoach.config import Config
    from barcoach.trends import BEGIN
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _trend_root(tmp_path, user_matches, [40.0] * 12)
    path = Config.from_env(root=tmp_path).player_model_path
    path.parent.mkdir(parents=True)
    path.write_text(f"{BEGIN}\nno end marker\n", encoding="utf-8")
    assert cli.main(["trends", "--root", str(tmp_path)]) == 7
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "fix the trends markers" in captured.err
    assert path.read_text(encoding="utf-8") == f"{BEGIN}\nno end marker\n"


def test_trends_write_error_exits_7(capsys, monkeypatch, tmp_path, user_matches):
    import barcoach.trends as trends_mod
    from barcoach.config import Config
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _trend_root(tmp_path, user_matches, [40.0] * 12)

    def _boom(*args, **kwargs):
        raise PermissionError("locked")

    monkeypatch.setattr(trends_mod.os, "replace", _boom)
    assert cli.main(["trends", "--root", str(tmp_path)]) == 7
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "player model not written" in captured.err
    path = Config.from_env(root=tmp_path).player_model_path
    assert not path.exists()
    assert not path.with_name(path.name + ".tmp").exists()


def test_trends_without_signals_exits_6(capsys, monkeypatch, tmp_path, user_matches):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _trend_root(tmp_path, user_matches, [40.0] * 12, signals=False)
    assert cli.main(["trends", "--root", str(tmp_path)]) == 6
    assert "run explore" in capsys.readouterr().err


def test_trends_without_enough_matches_exits_6(capsys, monkeypatch, tmp_path, user_matches):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _trend_root(tmp_path, user_matches, [40.0] * 5)
    assert cli.main(["trends", "--root", str(tmp_path)]) == 6
    err = capsys.readouterr().err
    assert "at least 10" in err and "play more matches on one position" in err


def test_analyze_ignores_signals_written_under_another_direction(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from barcoach.compute import METRICS_VERSION
    from barcoach.config import Config
    from barcoach.explore import Signal
    from barcoach.store import Store
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    with Store(Config.from_env(root=tmp_path).db_path) as store:
        store.replace_metric_signals(
            [("Supreme Isthmus v2.1", "geo")],
            [Signal("Supreme Isthmus v2.1", "geo", 480, "metal_produced", 40, 0.7, 0.55, 0.82, 0.01, 0.04, 40, 0.6,
                    0.2, -1, "tracks_skill")],                      # DIRECTION says +1 now
            version=METRICS_VERSION, computed_at="t")
    capsys.readouterr()
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert any("metric signals missing or stale" in n for n in doc["notes"])
    assert all(f["signal"] is None for c in doc["cohorts"].values() for f in c["findings"])


def test_trends_signals_written_under_another_direction_are_stale(capsys, monkeypatch, tmp_path, user_matches):
    from barcoach.config import Config
    from barcoach.store import Store
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _trend_root(tmp_path, user_matches, [40.0] * 12)
    with Store(Config.from_env(root=tmp_path).db_path) as store, store._db:
        store._db.execute("UPDATE metric_signal SET direction = -direction WHERE direction != 0")
    assert cli.main(["trends", "--root", str(tmp_path)]) == 6
    assert "metric signals missing or stale" in capsys.readouterr().err


def test_explore_then_analyze_end_to_end(capsys, monkeypatch, tmp_path, fixture_raw):
    """explore's real output (not hand-written signals) reaches analyze: every
    finding carries the verdict explore stored for its (checkpoint, metric).
    The fixtures are too small for anything but `insufficient` verdicts, so this
    pins the plumbing, not the leading order (tests above cover that)."""
    import json
    from barcoach.config import Config
    from barcoach.store import Store
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    assert cli.main(["explore", "--root", str(tmp_path)]) == 0
    capsys.readouterr()
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert not any("metric signals" in n for n in doc["notes"])
    mp, spot = doc["match"]["map"], doc["match"]["position"]["spot"]
    with Store(Config.from_env(root=tmp_path).db_path) as store:
        stored = {(r["checkpoint_s"], r["metric"]): r["verdict"] for r in store.metric_signals(mp, spot)}
    assert stored, "fixture precondition: explore wrote verdicts for my position"
    findings = [f for c in doc["cohorts"].values() for f in c["findings"]]
    assert any((f["checkpoint_s"], f["name"]) in stored for f in findings)
    assert all(f["signal"] is not None for f in findings if (f["checkpoint_s"], f["name"]) in stored)
    assert all(f["signal"]["verdict"] == stored[(f["checkpoint_s"], f["name"])]
               for f in findings if f["signal"] is not None)


def _buildorder_root(tmp_path, user_matches):
    """20 top-quartile arm teams and 10 of the user's arm matches on Geo -- exactly the command's minimums."""
    from barcoach.raw import RawStore
    from barcoach.store import Store
    from tests.test_buildorder import history

    (tmp_path / "data").mkdir()
    with Store(tmp_path / "data" / "barcoach.db") as store:
        history(store, RawStore(tmp_path / "data" / "raw"), user_matches[0], n_top=20, n_mine=10)


def test_buildorder_json_and_text(capsys, monkeypatch, tmp_path, user_matches):
    import json

    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _buildorder_root(tmp_path, user_matches)
    assert cli.main(["buildorder", "Geo", "--root", str(tmp_path), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert (doc["map_name"], doc["spot"], doc["faction"]) == (user_matches[0]["map"], "geo", "arm")
    assert (doc["reference_n"], doc["mine_n"]) == (20, 10)
    assert doc["deviations"][0]["definition"] == "armwin"

    assert cli.main(["buildorder", "geo", "--root", str(tmp_path), "--until", "2:30"]) == 0
    out = capsys.readouterr().out
    assert f"Build order -- {user_matches[0]['map']} / geo, arm, until 2:30" in out and "  !" in out


def test_buildorder_lua_draft_and_exclusive_with_json(capsys, monkeypatch, tmp_path, user_matches):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _buildorder_root(tmp_path, user_matches)
    assert cli.main(["buildorder", "geo", "--root", str(tmp_path), "--lua"]) == 0
    out = capsys.readouterr().out
    assert "-- paste into lists.geo.build" in out and '{ unit = "armmex", count = 1, by = "0:10" },' in out
    with pytest.raises(SystemExit) as e:
        cli.main(["buildorder", "geo", "--root", str(tmp_path), "--lua", "--json"])
    assert e.value.code == 2


def test_buildorder_opening_filters_and_reports_too_few(capsys, monkeypatch, tmp_path, user_matches):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _buildorder_root(tmp_path, user_matches)   # every team there builds no factory but the weak side's bot lab
    assert cli.main(["buildorder", "geo", "--root", str(tmp_path), "--opening", "veh"]) == 6
    assert "only 0 top-quartile arm veh-opening teams" in capsys.readouterr().err
    with pytest.raises(SystemExit) as e:
        cli.main(["buildorder", "geo", "--root", str(tmp_path), "--opening", "air"])
    assert e.value.code == 2


def test_buildorder_not_enough_data_and_map_resolution(capsys, monkeypatch, tmp_path, user_matches):
    from barcoach.store import Store
    from tests.conftest import MY_USER_ID
    from tests.test_buildorder import MY_ARM, seed

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _buildorder_root(tmp_path, user_matches)
    assert cli.main(["buildorder", "geo", "--root", str(tmp_path), "--need", "t2_con_received"]) == 6
    assert "only 2 top-quartile arm teams" in capsys.readouterr().err
    assert cli.main(["buildorder", "front", "--root", str(tmp_path)]) == 6
    assert "no map with at least 10 of your matches on front" in capsys.readouterr().err
    assert cli.main(["buildorder", "front", "--root", str(tmp_path), "--lua"]) == 6
    assert capsys.readouterr().out == ""

    with Store(tmp_path / "data" / "barcoach.db") as store:
        for i in range(10):
            seed(store, None, user_matches[0], f"o{i:02d}", f"2026-06-{i + 1:02d}T18:00:00Z",
                 {1: (MY_USER_ID, 30.0, "armcom", MY_ARM, [])}, map_name="Other Map")
    assert cli.main(["buildorder", "geo", "--root", str(tmp_path)]) == 6
    err_lines = capsys.readouterr().err.splitlines()
    assert err_lines[0] == "geo: at least 10 of your matches on several maps -- pass --map with one of:"
    assert f"  {user_matches[0]['map']}" in err_lines
    assert "  Other Map" in err_lines
    assert cli.main(["buildorder", "geo", "--root", str(tmp_path), "--map", user_matches[0]["map"]]) == 0


@pytest.mark.parametrize("text, seconds", [("8", 480), ("7:30", 450), ("0:05", 5), ("20", 1200), ("20:00", 1200)])
def test_until_parses_minutes_and_clock(text, seconds):
    assert cli._until(text) == seconds


@pytest.mark.parametrize("text", ["0", "0:00", "20:01", "21", "7:75", "7:5", "abc", "-1", "", "+8", "1_0", "1:+5"])
def test_until_rejects_bad_values(text):
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        cli._until(text)


def test_buildorder_rejects_an_unknown_milestone(monkeypatch, tmp_path):
    monkeypatch.setenv("BARCOACH_USER_ID", "1")
    with pytest.raises(SystemExit) as exc:
        cli.main(["buildorder", "geo", "--root", str(tmp_path), "--need", "bogus"])
    assert exc.value.code == 2


def test_widget_command_is_registered(capsys) -> None:
    with pytest.raises(SystemExit) as e:
        cli.main(["widget", "--help"])
    assert e.value.code == 0
    assert "--map" in capsys.readouterr().out


def test_analyze_player_coaches_someone_else_in_a_watched_match(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from tests.conftest import FULL_MATCH

    monkeypatch.setenv("BARCOACH_USER_ID", "999999")   # in no stored match
    _seed_full_match_db(tmp_path, fixture_raw)
    args = ["analyze", FULL_MATCH, "--root", str(tmp_path), "--json"]
    assert cli.main(args) == 6
    capsys.readouterr()
    assert cli.main([*args, "--player", "player101"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["match"]["my_name"] == "Player101"
    assert cli.main([*args, "--player", "nobody"]) == 6
    assert "'nobody'" in capsys.readouterr().err


def test_analyze_player_goes_by_the_name_used_in_that_match(capsys, monkeypatch, tmp_path, fixture_raw):
    import copy
    from barcoach.store import Store
    from tests.conftest import FULL_MATCH

    monkeypatch.setenv("BARCOACH_USER_ID", "999999")
    _seed_full_match_db(tmp_path, fixture_raw)
    older = copy.deepcopy(fixture_raw.read(FULL_MATCH, "match"))
    older["id"] = "0" * 32
    older["startTime"] = "2020-01-01T00:00:00Z"
    next(p for p in older["players"] if p["name"] == "Player101")["name"] = "OldName"
    with Store(tmp_path / "data" / "barcoach.db") as store:
        store.upsert_match(older, events_available=False)
        store.upsert_players(older)
    assert cli.main(["analyze", FULL_MATCH, "--root", str(tmp_path), "--player", "OldName"]) == 6
    assert "'OldName'" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["latest", "../x", PROCESSED_8V8[:8], PROCESSED_8V8 + "/"])
def test_sync_match_takes_only_a_full_id(bad, tmp_path):
    with pytest.raises(SystemExit) as e:
        cli.main(["sync", "--root", str(tmp_path), "--match", bad])
    assert e.value.code == 2
