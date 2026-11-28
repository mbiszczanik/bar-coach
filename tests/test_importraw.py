from __future__ import annotations

import gzip
import shutil

from barcoach.importraw import import_raw
from barcoach.raw import RawStore
from barcoach.store import Store
from tests.conftest import FULL_MATCH


def test_import_raw_imports_every_cached_match_and_is_idempotent(tmp_path, fixture_raw):
    ids = fixture_raw.game_ids()
    with Store(tmp_path / "t.db") as store:
        r = import_raw(fixture_raw, store)
        assert (r.matches, r.with_events, r.failed) == (len(ids), len(ids), 0)
        assert store.count_matches() == len(ids)
        assert store.count_matches_with_events() == len(ids)
        assert all(p["spot"] is not None for p in store.players(FULL_MATCH))
        r2 = import_raw(fixture_raw, store)
        assert (r2.matches, r2.with_events, r2.failed) == (len(ids), len(ids), 0)
        assert store.count_matches() == len(ids)
    assert "matches imported:" in r.summary()


def test_import_raw_does_not_re_read_events_for_rows_already_in_the_db(tmp_path, fixture_raw, monkeypatch):
    ids = fixture_raw.game_ids()
    with Store(tmp_path / "t.db") as store:
        import_raw(fixture_raw, store)

        def _must_not_re_read(self, game_id):
            raise AssertionError("must not re-read")

        monkeypatch.setattr(RawStore, "has_team_stats", _must_not_re_read)
        r2 = import_raw(fixture_raw, store)
        assert (r2.matches, r2.with_events, r2.failed) == (len(ids), len(ids), 0)


def test_import_raw_reports_a_bad_payload_and_continues(tmp_path, fixture_raw):
    root = tmp_path / "raw"
    shutil.copytree(fixture_raw.root, root)
    bad = root / "deadbeef"
    bad.mkdir()
    with gzip.open(bad / "match.json.gz", "wt", encoding="utf-8") as fh:
        fh.write('{"id": "deadbeef"}')
    with Store(tmp_path / "t.db") as store:
        r = import_raw(RawStore(root), store)
    assert r.failed == 1 and r.errors[0].startswith("deadbeef:") and "SchemaError" in r.errors[0]
    assert r.matches == len(fixture_raw.game_ids())


def test_has_team_stats(fixture_raw, tmp_path):
    assert fixture_raw.has_team_stats(FULL_MATCH) is True
    assert RawStore(tmp_path).has_team_stats("nope") is False
    raw = RawStore(tmp_path)
    raw.write("x", "match", {"id": "x"})
    raw.write("x", "events", {"teamStats": []})
    assert raw.has_team_stats("x") is False


def test_import_raw_reports_a_list_shaped_payload_and_continues(tmp_path, fixture_raw):
    root = tmp_path / "raw"
    shutil.copytree(fixture_raw.root, root)
    bad = root / "listshaped"
    bad.mkdir()
    with gzip.open(bad / "match.json.gz", "wt", encoding="utf-8") as fh:
        fh.write("[]")
    with Store(tmp_path / "t.db") as store:
        r = import_raw(RawStore(root), store)
    assert r.failed == 1 and r.errors[0].startswith("listshaped:") and "SchemaError" in r.errors[0]
    assert r.matches == len(fixture_raw.game_ids())


def test_import_raw_reports_a_wrong_typed_field_and_continues(tmp_path, fixture_raw):
    import json

    root = tmp_path / "raw"
    shutil.copytree(fixture_raw.root, root)
    m = dict(fixture_raw.read(FULL_MATCH, "match"))
    m["id"] = "wrongtype"
    m["gamemode"] = {"x": 1}
    bad = root / "wrongtype"
    bad.mkdir()
    with gzip.open(bad / "match.json.gz", "wt", encoding="utf-8") as fh:
        fh.write(json.dumps(m))
    with Store(tmp_path / "t.db") as store:
        r = import_raw(RawStore(root), store)
    assert r.failed == 1 and r.errors[0].startswith("wrongtype:") and "TypeError" in r.errors[0]
    assert r.matches == len(fixture_raw.game_ids())


def test_import_raw_repairs_a_flag_left_unset_by_an_interrupted_sync(tmp_path, fixture_raw):
    with Store(tmp_path / "t.db") as store:
        import_raw(fixture_raw, store)
        store.upsert_match(fixture_raw.read(FULL_MATCH, "match"), events_available=False)
        assert store.count_matches_with_events() == len(fixture_raw.game_ids()) - 1
        import_raw(fixture_raw, store)
        assert store.count_matches_with_events() == len(fixture_raw.game_ids())


def test_import_raw_skips_a_truncated_gzip_and_imports_the_healthy_matches(tmp_path, fixture_raw):
    root = tmp_path / "raw"
    shutil.copytree(fixture_raw.root, root)
    good = (root / FULL_MATCH / "match.json.gz").read_bytes()
    bad = root / "cafebabe"
    bad.mkdir()
    (bad / "match.json.gz").write_bytes(good[: len(good) // 2])
    with Store(tmp_path / "t.db") as store:
        r = import_raw(RawStore(root), store)
    assert r.failed == 1 and r.errors[0].startswith("cafebabe:")
    assert r.matches == len(fixture_raw.game_ids())
