# tests/test_compute.py
from __future__ import annotations

import pytest

from barcoach.compute import METRICS_VERSION, ComputeReport, compute_all
from barcoach.metrics import CHECKPOINTS_S, METRIC_NAMES
from barcoach.raw import RawStore
from barcoach.store import Store
from tests.conftest import FULL_MATCH, SHORT_MATCH


@pytest.fixture
def seeded(tmp_path, fixture_raw):
    """A Store with both fixture matches registered as having events, and a RawStore over the fixtures."""
    store = Store(tmp_path / "t.db")
    for gid in (SHORT_MATCH, FULL_MATCH):
        m = fixture_raw.read(gid, "match")
        store.upsert_match(m, events_available=True)
        store.upsert_players(m)
    yield fixture_raw, store
    store.close()


def test_compute_all_fills_metrics_and_roles(seeded):
    raw, store = seeded
    report = compute_all(raw, store, now=lambda: "2026-09-19T00:00:00Z")
    assert isinstance(report, ComputeReport)
    assert report.computed == 2 and report.failed == 0
    for gid in (SHORT_MATCH, FULL_MATCH):
        assert len(store.metrics(gid)) == 16 * len(CHECKPOINTS_S) * len(METRIC_NAMES)
        assert store.metrics_version(gid) == METRICS_VERSION
    # FULL: 15 teams alive at 8:00 (team 1 died at 4:00) → 5 / 5 / 5 and one null role
    roles = [r["role"] for r in store.roles(FULL_MATCH)]
    assert roles.count("ECO") == 5 and roles.count("FLEX") == 5 and roles.count("FRONT") == 5 and roles.count(None) == 1
    # SHORT ended before 8:00 → no role for anyone, and that is the honest answer
    assert all(r["role"] is None for r in store.roles(SHORT_MATCH))


def test_second_run_skips_current_version(seeded):
    raw, store = seeded
    compute_all(raw, store, now=lambda: "t")
    report = compute_all(raw, store, now=lambda: "t")
    assert report.computed == 0 and report.skipped == 2


def test_force_recomputes(seeded):
    raw, store = seeded
    compute_all(raw, store, now=lambda: "t")
    report = compute_all(raw, store, force=True, now=lambda: "t2")
    assert report.computed == 2


def test_game_ids_restricts_scope(seeded):
    raw, store = seeded
    report = compute_all(raw, store, game_ids=[SHORT_MATCH], now=lambda: "t")
    assert report.computed == 1
    assert store.metrics_version(FULL_MATCH) is None


def test_game_ids_skips_current_unless_forced(seeded):
    raw, store = seeded
    compute_all(raw, store, now=lambda: "t")
    r = compute_all(raw, store, game_ids=[SHORT_MATCH], now=lambda: "t")
    assert (r.computed, r.skipped, r.failed) == (0, 1, 0)
    r = compute_all(raw, store, force=True, game_ids=[SHORT_MATCH], now=lambda: "t2")
    assert (r.computed, r.skipped, r.failed) == (1, 0, 0)


def test_unknown_game_id_is_reported_clearly(seeded):
    raw, store = seeded
    report = compute_all(raw, store, game_ids=["deadbeef"])
    assert report.failed == 1
    assert "run sync first" in report.errors[0]


def test_bad_match_is_counted_and_others_continue(tmp_path, seeded):
    raw, store = seeded
    broken = RawStore(tmp_path / "raw")
    for gid in (SHORT_MATCH, FULL_MATCH):
        broken.write(gid, "match", raw.read(gid, "match"))
        broken.write(gid, "events", raw.read(gid, "events"))
    ev = broken.read(SHORT_MATCH, "events"); del ev["teamStats"]; broken.write(SHORT_MATCH, "events", ev)
    report = compute_all(broken, store, now=lambda: "t")
    assert report.computed == 1 and report.failed == 1
    assert len(report.errors) == 1 and SHORT_MATCH in report.errors[0] and "teamStats" in report.errors[0]
    assert store.metrics_version(SHORT_MATCH) is None
    assert store.metrics_version(FULL_MATCH) == METRICS_VERSION


def test_summary_mentions_counts():
    r = ComputeReport(computed=3, skipped=2, failed=1, errors=["x: boom"])
    s = r.summary()
    assert "computed:" in s and "3" in s and "error: x: boom" in s


def test_compute_writes_milestones_for_every_team(tmp_path, fixture_raw):
    from barcoach.compute import compute_all
    from barcoach.store import Store
    from tests.conftest import GEO_MATCH

    with Store(tmp_path / "t.db") as store:
        m = fixture_raw.read(GEO_MATCH, "match")
        store.upsert_match(m, events_available=True)
        store.upsert_players(m)
        r = compute_all(fixture_raw, store, game_ids=[GEO_MATCH], now=lambda: "t")
        assert r.computed == 1 and r.failed == 0
        mine = {x["milestone_id"]: x["at_s"] for x in store.milestones(GEO_MATCH, 12)}
        assert mine["t2_con_received"] == pytest.approx(330.0) and mine["commander_selfd"] == 510.0
        all_rows = store.milestones(GEO_MATCH)
        assert {x["team_id"] for x in all_rows} <= set(range(16))
        assert len({x["team_id"] for x in all_rows}) > 1               # more than one team reached a milestone
        assert store.metrics_version(GEO_MATCH) == METRICS_VERSION
