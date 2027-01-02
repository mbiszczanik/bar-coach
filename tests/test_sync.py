# tests/test_sync.py
from __future__ import annotations

import copy
from datetime import datetime, timedelta

import httpx
import pytest

from barcoach.gex import GexClient, GexError
from barcoach.raw import RawStore
from barcoach.store import SchemaError, Store
from barcoach.sync import SyncReport, sync
from tests.conftest import NON_8V8, PROCESSED_8V8, UNPROCESSED_8V8


def _duplicate_match(m: dict, new_id: str, hours: int) -> dict:
    """A deep copy of `m` with a new id and startTime `hours` later.

    Used to create a second processed, in-scope match without depending on
    fixture files, so tests can control ordering and count precisely.
    """
    dup = copy.deepcopy(m)
    dup["id"] = new_id
    ts = datetime.fromisoformat(m["startTime"].replace("Z", "+00:00"))
    ts += timedelta(hours=hours)
    dup["startTime"] = ts.strftime("%Y-%m-%dT%H:%M:%SZ")
    for p in dup.get("players", []):
        p["gameID"] = new_id
    for a in dup.get("allyTeams", []):
        a["gameID"] = new_id
    return dup


class FakeGex:
    """Serves the fixtures and records every request path."""

    def __init__(self, user_matches, game_events):
        self.user_matches = user_matches
        self.game_events = game_events
        self.calls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(path)
        if path.startswith("/api/match/user/"):
            return httpx.Response(200, json=self.user_matches)
        if path.startswith("/api/game-event/"):
            game_id = path.rsplit("/", 1)[1]
            if game_id == PROCESSED_8V8:
                return httpx.Response(200, json=self.game_events)
            return httpx.Response(204)
        return httpx.Response(404)

    def event_calls(self) -> list[str]:
        return [c for c in self.calls if c.startswith("/api/game-event/")]


def make_client(cfg, fake, fake_time, budget=None) -> GexClient:
    return GexClient(
        base_url="https://gex.test",
        user_agent=cfg.user_agent,
        min_interval_s=0.0,
        request_budget=cfg.request_budget if budget is None else budget,
        transport=httpx.MockTransport(fake.handler),
        sleep=fake_time.sleep,
        clock=fake_time.clock,
    )


@pytest.fixture
def env(cfg, fake_time, user_matches, game_events):
    fake = FakeGex(user_matches, game_events)
    client = make_client(cfg, fake, fake_time)
    raw = RawStore(cfg.raw_dir)
    store = Store(cfg.db_path)
    yield cfg, client, raw, store, fake
    store.close()
    client.close()


def test_sync_stores_every_match_and_player(env):
    cfg, client, raw, store, fake = env
    report = sync(cfg, client, raw, store)
    assert isinstance(report, SyncReport)
    assert report.matches_seen == 3
    assert store.count_matches() == 3
    assert len(store.players(PROCESSED_8V8)) == 16
    assert len(store.players(NON_8V8)) > 0


def test_sync_writes_raw_match_slice_for_every_match(env):
    cfg, client, raw, store, fake = env
    sync(cfg, client, raw, store)
    for gid in (PROCESSED_8V8, UNPROCESSED_8V8, NON_8V8):
        assert raw.has(gid, "match")
        assert raw.read(gid, "match")["id"] == gid


def test_sync_fetches_events_only_for_processed_in_scope_matches(env):
    cfg, client, raw, store, fake = env
    report = sync(cfg, client, raw, store)
    assert fake.event_calls() == [f"/api/game-event/{PROCESSED_8V8}"]
    assert raw.has_events(PROCESSED_8V8)
    assert not raw.has_events(UNPROCESSED_8V8)
    assert not raw.has_events(NON_8V8)
    assert store.match(PROCESSED_8V8)["events_available"] == 1
    assert store.match(UNPROCESSED_8V8)["events_available"] == 0
    assert report.matches_in_scope == 2
    assert report.events_fetched == 1
    assert report.events_pending == 1
    assert report.requests_made == 2


def test_second_sync_makes_no_event_requests_and_keeps_flag(env):
    cfg, client, raw, store, fake = env
    sync(cfg, client, raw, store)
    fake.calls.clear()
    report = sync(cfg, client, raw, store)
    assert fake.event_calls() == []
    assert report.events_fetched == 0
    assert report.events_cached == 1
    assert store.match(PROCESSED_8V8)["events_available"] == 1
    assert store.count_matches() == 3


def test_sync_rebuilds_flag_from_raw_when_db_is_lost(cfg, fake_time, user_matches, game_events):
    fake = FakeGex(user_matches, game_events)
    raw = RawStore(cfg.raw_dir)
    with make_client(cfg, fake, fake_time) as client, Store(cfg.db_path) as store:
        sync(cfg, client, raw, store)
    cfg.db_path.unlink()
    fake.calls.clear()
    with make_client(cfg, fake, fake_time) as client, Store(cfg.db_path) as store:
        report = sync(cfg, client, raw, store)
        assert fake.event_calls() == []
        assert store.match(PROCESSED_8V8)["events_available"] == 1
        assert report.events_cached == 1


def test_empty_events_stay_unavailable_after_db_rebuild(cfg, fake_time, user_matches, game_events):
    empty_events = dict(game_events)
    empty_events["teamStats"] = []
    fake = FakeGex(user_matches, empty_events)
    raw = RawStore(cfg.raw_dir)
    with make_client(cfg, fake, fake_time) as client, Store(cfg.db_path) as store:
        sync(cfg, client, raw, store)
    cfg.db_path.unlink()
    fake.calls.clear()
    with make_client(cfg, fake, fake_time) as client, Store(cfg.db_path) as store:
        report = sync(cfg, client, raw, store)
        assert store.match(PROCESSED_8V8)["events_available"] == 0
        assert report.events_available_total == 0


def test_sync_reports_budget_exhaustion_cleanly(cfg, fake_time, user_matches, game_events):
    fake = FakeGex(user_matches, game_events)
    raw = RawStore(cfg.raw_dir)
    with make_client(cfg, fake, fake_time, budget=1) as client, Store(cfg.db_path) as store:
        report = sync(cfg, client, raw, store)
        assert report.budget_exhausted is True
        assert report.events_fetched == 0
        assert store.count_matches() == 3
        assert not raw.has_events(PROCESSED_8V8)


def test_sync_marks_events_available_only_when_team_stats_present(env):
    cfg, client, raw, store, fake = env
    fake.game_events = dict(fake.game_events)
    fake.game_events["teamStats"] = []
    report = sync(cfg, client, raw, store)
    assert raw.has_events(PROCESSED_8V8)  # still cached: never refetch
    assert store.match(PROCESSED_8V8)["events_available"] == 0
    assert report.events_empty == 1


def test_sync_counts_unknown_matches(env):
    cfg, client, raw, store, fake = env
    # Make the processed match unknown to the event endpoint (204).
    def handler(request):
        path = request.url.path
        fake.calls.append(path)
        if path.startswith("/api/match/user/"):
            return httpx.Response(200, json=fake.user_matches)
        return httpx.Response(204)
    with GexClient(
        base_url="https://gex.test", user_agent=cfg.user_agent, min_interval_s=0.0,
        transport=httpx.MockTransport(handler), sleep=lambda s: None, clock=lambda: 0.0,
    ) as client:
        report = sync(cfg, client, raw, store)
    assert report.events_unknown == 1
    assert not raw.has_events(PROCESSED_8V8)
    assert store.match(PROCESSED_8V8)["events_available"] == 0


def _raise_raw_read(self, *a, **k):
    raise AssertionError("raw read")


def test_empty_events_are_not_reread_on_later_runs(env, monkeypatch):
    cfg, client, raw, store, fake = env
    fake.game_events = dict(fake.game_events)
    fake.game_events["teamStats"] = []
    sync(cfg, client, raw, store)
    fake.calls.clear()

    monkeypatch.setattr(RawStore, "read", _raise_raw_read)
    sync(cfg, client, raw, store)
    sync(cfg, client, raw, store)

    assert fake.event_calls() == []
    assert store.match(PROCESSED_8V8)["events_available"] == 0


def test_cached_events_not_reread_when_flag_set(env, monkeypatch):
    cfg, client, raw, store, fake = env
    sync(cfg, client, raw, store)
    fake.calls.clear()

    monkeypatch.setattr(RawStore, "read", _raise_raw_read)
    report = sync(cfg, client, raw, store)

    assert fake.event_calls() == []
    assert report.events_cached == 1
    assert store.match(PROCESSED_8V8)["events_available"] == 1


def test_gex_error_on_one_match_is_counted_and_others_continue(cfg, fake_time, user_matches, game_events):
    dup_id = "a" * 32
    dup = _duplicate_match(user_matches[0], dup_id, hours=1)
    history = [dup] + user_matches
    fake = FakeGex(history, game_events)

    def handler(request):
        path = request.url.path
        fake.calls.append(path)
        if path.startswith("/api/match/user/"):
            return httpx.Response(200, json=history)
        if path.startswith("/api/game-event/"):
            gid = path.rsplit("/", 1)[1]
            if gid == dup_id:
                return httpx.Response(500)
            if gid == PROCESSED_8V8:
                return httpx.Response(200, json=game_events)
            return httpx.Response(204)
        return httpx.Response(404)

    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store, GexClient(
        base_url="https://gex.test", user_agent=cfg.user_agent, min_interval_s=0.0,
        request_budget=cfg.request_budget, max_retries=0,
        transport=httpx.MockTransport(handler), sleep=fake_time.sleep, clock=fake_time.clock,
    ) as client:
        report = sync(cfg, client, raw, store)

    assert report.events_failed == 1
    assert report.events_fetched == 1
    assert len(report.errors) == 1
    assert report.aborted is False


def test_three_consecutive_failures_abort(cfg, fake_time, user_matches, game_events):
    base = user_matches[0]
    dups = [
        _duplicate_match(base, "a" * 32, hours=3),
        _duplicate_match(base, "b" * 32, hours=2),
        _duplicate_match(base, "c" * 32, hours=1),
    ]
    history = dups + user_matches  # PROCESSED_8V8 is a 4th eligible match, never reached
    fake = FakeGex(history, game_events)

    def handler(request):
        path = request.url.path
        fake.calls.append(path)
        if path.startswith("/api/match/user/"):
            return httpx.Response(200, json=history)
        if path.startswith("/api/game-event/"):
            return httpx.Response(500)
        return httpx.Response(404)

    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store, GexClient(
        base_url="https://gex.test", user_agent=cfg.user_agent, min_interval_s=0.0,
        request_budget=cfg.request_budget, max_retries=0,
        transport=httpx.MockTransport(handler), sleep=fake_time.sleep, clock=fake_time.clock,
    ) as client:
        report = sync(cfg, client, raw, store)

    assert report.aborted is True
    assert report.events_failed == 3
    assert len(fake.event_calls()) == 3


def test_breaker_resets_after_success(cfg, fake_time, user_matches, game_events):
    base = user_matches[0]
    dups = [
        _duplicate_match(base, "a" * 32, hours=4),
        _duplicate_match(base, "b" * 32, hours=3),
        _duplicate_match(base, "c" * 32, hours=2),
    ]
    history = dups + user_matches  # fetch order: a, b, c, PROCESSED_8V8
    fake = FakeGex(history, game_events)
    status_by_id = {"a" * 32: 500, "b" * 32: 200, "c" * 32: 500, PROCESSED_8V8: 500}

    def handler(request):
        path = request.url.path
        fake.calls.append(path)
        if path.startswith("/api/match/user/"):
            return httpx.Response(200, json=history)
        if path.startswith("/api/game-event/"):
            gid = path.rsplit("/", 1)[1]
            status = status_by_id[gid]
            if status == 200:
                return httpx.Response(200, json={**game_events, "gameID": gid})
            return httpx.Response(status)
        return httpx.Response(404)

    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store, GexClient(
        base_url="https://gex.test", user_agent=cfg.user_agent, min_interval_s=0.0,
        request_budget=cfg.request_budget, max_retries=0,
        transport=httpx.MockTransport(handler), sleep=fake_time.sleep, clock=fake_time.clock,
    ) as client:
        report = sync(cfg, client, raw, store)

    assert report.aborted is False
    assert report.events_failed == 3
    assert report.events_fetched == 1


def test_unknown_match_is_not_repolled(cfg, fake_time, user_matches, game_events):
    fake = FakeGex(user_matches, game_events)

    def handler(request):
        path = request.url.path
        fake.calls.append(path)
        if path.startswith("/api/match/user/"):
            return httpx.Response(200, json=fake.user_matches)
        return httpx.Response(204)

    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store, GexClient(
        base_url="https://gex.test", user_agent=cfg.user_agent, min_interval_s=0.0,
        request_budget=cfg.request_budget,
        transport=httpx.MockTransport(handler), sleep=fake_time.sleep, clock=fake_time.clock,
    ) as client:
        report1 = sync(cfg, client, raw, store)
        report2 = sync(cfg, client, raw, store)

    assert len(fake.event_calls()) == 1
    assert report1.events_unknown == 1
    assert report2.events_unknown == 1


def test_newest_processed_match_is_fetched_first_under_budget(cfg, fake_time, user_matches, game_events):
    dup_id = "a" * 32
    dup = _duplicate_match(user_matches[0], dup_id, hours=1)
    history = user_matches + [dup]
    fake = FakeGex(history, game_events)
    raw = RawStore(cfg.raw_dir)
    with make_client(cfg, fake, fake_time, budget=2) as client, Store(cfg.db_path) as store:
        sync(cfg, client, raw, store)

    assert fake.event_calls() == [f"/api/game-event/{dup_id}"]


def test_cumulative_totals_after_two_syncs(env):
    cfg, client, raw, store, fake = env
    sync(cfg, client, raw, store)
    report = sync(cfg, client, raw, store)
    assert report.events_available_total == 1
    assert report.matches_in_db == 3


def test_missing_id_raises_schema_error(cfg, fake_time):
    history = [{"map": "x"}]
    fake = FakeGex(history, {})
    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store, make_client(cfg, fake, fake_time) as client:
        with pytest.raises(SchemaError, match="id"):
            sync(cfg, client, raw, store)
    assert raw.game_ids() == []


def test_missing_processing_key_fails_loudly(cfg, fake_time):
    history = [{"id": "abc"}]
    fake = FakeGex(history, {})
    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store, make_client(cfg, fake, fake_time) as client:
        with pytest.raises(SchemaError, match="processing"):
            sync(cfg, client, raw, store)


def _one_match_client(cfg, fake_time, status, payload, game_events):
    calls = []

    def handler(request):
        calls.append(request.url)
        if request.url.path.startswith("/api/game-event/"):
            return httpx.Response(200, json=game_events)
        return httpx.Response(status, json=payload)

    return make_client(cfg, type("F", (), {"handler": staticmethod(handler)}), fake_time), calls


def test_sync_one_match_fetches_only_that_match(cfg, fake_time, user_matches, game_events):
    m = next(x for x in user_matches if x["id"] == PROCESSED_8V8)
    client, calls = _one_match_client(cfg, fake_time, 200, m, game_events)
    with client, Store(cfg.db_path) as store:
        report = sync(cfg, client, RawStore(cfg.raw_dir), store, game_id=PROCESSED_8V8)
        assert store.match(PROCESSED_8V8)["events_available"] == 1
        assert len(store.players(PROCESSED_8V8)) == len(m["players"])
    assert [u.path for u in calls] == [f"/api/match/{PROCESSED_8V8}", f"/api/game-event/{PROCESSED_8V8}"]
    assert {"includeTeams", "includeAllyTeams", "includePlayers"} <= set(calls[0].params)
    assert report.events_fetched == 1


def test_sync_one_match_refuses_an_unknown_or_wrong_match(cfg, fake_time, user_matches, game_events):
    other = next(x for x in user_matches if x["id"] != PROCESSED_8V8)
    for status, payload, error in ((204, None, GexError), (200, other, SchemaError)):
        client, _ = _one_match_client(cfg, fake_time, status, payload, game_events)
        with client, Store(cfg.db_path) as store, pytest.raises(error):
            sync(cfg, client, RawStore(cfg.raw_dir), store, game_id=PROCESSED_8V8)


def _drop_one_player_and_their_team(m):
    gone = m["players"].pop()["teamID"]
    m["teams"] = [t for t in m["teams"] if t["teamID"] != gone]


def _repeat_a_team_id(m):
    for rows in (m["players"], m["teams"]):
        rows[-1]["teamID"] = rows[0]["teamID"]


@pytest.mark.parametrize("broken", [
    _repeat_a_team_id,
    lambda m: m.update(players=[]),
    lambda m: m.update(teams=[]),
    lambda m: m.update(allyTeams=[]),
    lambda m: m["players"].pop(),
    _drop_one_player_and_their_team,
    lambda m: m.pop("playerCount"),
    lambda m: m.update(processing=True),
    lambda m: m.pop("map"),
    lambda m: m["players"][0].pop("userID"),
])
def test_sync_one_match_rejects_an_incomplete_answer_and_keeps_what_is_stored(
    broken, cfg, fake_time, user_matches, game_events
):
    m = next(x for x in user_matches if x["id"] == PROCESSED_8V8)
    pending = {**m, "processing": {**m["processing"], "actionsParsed": None}}
    bad = copy.deepcopy(m)
    broken(bad)
    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store:
        client, _ = _one_match_client(cfg, fake_time, 200, pending, game_events)
        with client:
            sync(cfg, client, raw, store, game_id=PROCESSED_8V8)
        before = [tuple(p) for p in store.players(PROCESSED_8V8)]
        client, _ = _one_match_client(cfg, fake_time, 200, bad, game_events)
        with client, pytest.raises(SchemaError):
            sync(cfg, client, raw, store, game_id=PROCESSED_8V8)
        assert [tuple(p) for p in store.players(PROCESSED_8V8)] == before
    assert raw.read(PROCESSED_8V8, "match") == pending


def test_events_of_another_match_are_not_stored(cfg, fake_time, user_matches, game_events):
    m = next(x for x in user_matches if x["id"] == PROCESSED_8V8)
    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store:
        for events, failed, fetched in (({**game_events, "gameID": "0" * 32}, 1, 0), (game_events, 0, 1)):
            client, _ = _one_match_client(cfg, fake_time, 200, m, events)
            with client:
                report = sync(cfg, client, raw, store, game_id=PROCESSED_8V8)
            assert (report.events_failed, report.events_fetched) == (failed, fetched)
            assert raw.has_events(PROCESSED_8V8) == bool(fetched)


def test_sync_one_match_resumes_with_a_budget_of_one(cfg, fake_time, user_matches, game_events):
    m = next(x for x in user_matches if x["id"] == PROCESSED_8V8)
    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store:
        for fetched in (0, 1):
            fake = type("F", (), {"handler": staticmethod(lambda r: httpx.Response(
                200, json=game_events if "game-event" in r.url.path else m))})
            with make_client(cfg, fake, fake_time, budget=1) as client:
                assert sync(cfg, client, raw, store, game_id=PROCESSED_8V8).events_fetched == fetched


def test_sync_one_match_already_on_disk_makes_no_request(cfg, fake_time, user_matches, game_events):
    m = next(x for x in user_matches if x["id"] == PROCESSED_8V8)
    client, calls = _one_match_client(cfg, fake_time, 200, m, game_events)
    with client, Store(cfg.db_path) as store:
        sync(cfg, client, RawStore(cfg.raw_dir), store, game_id=PROCESSED_8V8)
        calls.clear()
        report = sync(cfg, client, RawStore(cfg.raw_dir), store, game_id=PROCESSED_8V8)
    assert calls == [] and report.events_cached == 1


def test_summary_mentions_budget_when_exhausted():
    r = SyncReport(matches_seen=3, budget_exhausted=True)
    assert "budget exhausted" in r.summary()
    assert "matches seen:" in r.summary()


def test_non_object_events_payload_is_a_failure_and_is_not_cached(cfg, fake_time, user_matches, game_events):
    fake = FakeGex(user_matches, ["not", "an", "object"])
    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store, make_client(cfg, fake, fake_time) as client:
        report = sync(cfg, client, raw, store)
    assert report.events_failed == 1 and report.events_fetched == 0
    assert not raw.has_events(PROCESSED_8V8)
