from __future__ import annotations

import pytest

from barcoach.benchmark import Finding
from barcoach.explore import (
    EXPLORED_METRICS,
    Signal,
    TeamInfo,
    group_signals,
    mirror_pairs,
    rank_findings,
    render_signals,
    run_explore,
    signal_tag,
)
from barcoach.store import SchemaError

CUT = 5.0   # uncertainty cut used by the pure tests


def _pairs(specs, metric="metal_income_rate", cp=300):
    """specs: list of (skill_a, skill_b, value_a, value_b, won_a[, unc_a, unc_b, mp_a]).
    One match per spec, team 1 (ally 0) vs team 2 (ally 1)."""
    teams, wide = [], {}
    for i, s in enumerate(specs):
        sa, sb, va, vb, won_a = s[:5]
        unc_a, unc_b = (s[5], s[6]) if len(s) > 5 else (3.0, 3.0)
        mp_a = s[7] if len(s) > 7 else 1000.0
        gid = f"g{i:03d}"
        teams += [TeamInfo(gid, 1, 0, sa, unc_a, won_a), TeamInfo(gid, 2, 1, sb, unc_b, None if won_a is None else not won_a)]
        wide[(gid, 1)] = {cp: {metric: va, "metal_produced": mp_a}}
        wide[(gid, 2)] = {cp: {metric: vb, "metal_produced": 1000.0}}
    return teams, wide


def _sig(signals, cp, metric):
    return next(s for s in signals if s.checkpoint_s == cp and s.metric == metric)


def test_mirror_pairs_need_exactly_two_on_opposite_sides():
    t = [TeamInfo("a", 1, 0, 1.0, 1.0, True), TeamInfo("a", 2, 1, 2.0, 1.0, False),     # pair
         TeamInfo("b", 1, 0, 1.0, 1.0, True), TeamInfo("b", 3, 0, 2.0, 1.0, True),      # same side
         TeamInfo("c", 1, 0, 1.0, 1.0, True), TeamInfo("c", 2, 1, 1.0, 1.0, False), TeamInfo("c", 4, 1, 1.0, 1.0, False),
         TeamInfo("d", 1, 0, 1.0, 1.0, True)]                                             # alone
    assert [(a.game_id, a.team_id, b.team_id) for a, b in mirror_pairs(t)] == [("a", 1, 2)]


def test_all_concordant_tracks_skill():
    teams, wide = _pairs([(30.0, 20.0, 50.0, 40.0, True)] * 10)          # stronger earns more, stronger's team wins
    sig = _sig(group_signals("M", "geo", teams, wide, unc_cut=CUT, min_pairs=10), 300, "metal_income_rate")
    assert (sig.n_pairs, sig.concordance, sig.verdict) == (10, 1.0, "tracks_skill")
    assert sig.p == pytest.approx(0.001953125) and sig.q == pytest.approx(0.001953125)   # the only tested cell
    assert sig.ci_lo == pytest.approx(0.722467, abs=1e-6) and sig.ci_hi == pytest.approx(1.0)
    assert (sig.win_n, sig.win_concordance) == (10, 1.0) and sig.direction == 1


def test_lower_is_better_metric_against_its_direction_contradicts():
    teams, wide = _pairs([(30.0, 20.0, 0.3, 0.1, True)] * 10, metric="metal_excess_pct")  # stronger overflows more
    sig = _sig(group_signals("M", "geo", teams, wide, unc_cut=CUT, min_pairs=10), 300, "metal_excess_pct")
    assert (sig.concordance, sig.verdict, sig.direction) == (0.0, "contradicts", -1)


def test_direction_zero_is_neutral():
    teams, wide = _pairs([(30.0, 20.0, 9.0, 1.0, True)] * 10, metric="defense_value")
    assert _sig(group_signals("M", "geo", teams, wide, unc_cut=CUT, min_pairs=10), 300, "defense_value").verdict == "neutral"


def test_dropped_pairs_and_insufficient():
    specs = [(30.0, 20.0, 50.0, 40.0, True)] * 4 + [
        (30.0, 20.0, 50.0, 40.0, True, 9.0, 3.0),      # uncertainty above the cut
        (None, 20.0, 50.0, 40.0, True),                # no skill
        (25.0, 25.0, 50.0, 40.0, True),                # equal skills
        (30.0, 20.0, 45.0, 45.0, True),                # metric tie
        (30.0, 20.0, None, 40.0, True),                # null value: dropped, never zero
        (30.0, 20.0, 50.0, 40.0, True, 3.0, 3.0, 100.0),  # degenerate (100 metal produced in the window)
    ]
    teams, wide = _pairs(specs)
    sig = _sig(group_signals("M", "geo", teams, wide, unc_cut=CUT, min_pairs=10), 300, "metal_income_rate")
    assert (sig.n_pairs, sig.verdict, sig.q) == (4, "insufficient", None)
    assert sig.concordance == 1.0 and sig.p == pytest.approx(0.125)


def test_no_uncertainty_cut_drops_everything():
    teams, wide = _pairs([(30.0, 20.0, 50.0, 40.0, True)] * 10)
    assert _sig(group_signals("M", "geo", teams, wide, unc_cut=None, min_pairs=10), 300, "metal_income_rate").n_pairs == 0


def test_win_control_counts_the_better_in_metric_side():
    specs = [(30.0, 20.0, 50.0, 40.0, True)] * 7 + [(30.0, 20.0, 50.0, 40.0, False)] * 3 + [(30.0, 20.0, 50.0, 40.0, None)]
    teams, wide = _pairs(specs)
    sig = _sig(group_signals("M", "geo", teams, wide, unc_cut=CUT, min_pairs=10), 300, "metal_income_rate")
    assert sig.n_pairs == 11 and (sig.win_n, sig.win_concordance) == (10, 0.7)


def test_orientation_and_win_control_track_the_actual_stronger_and_better_side():
    """Regression for two independent mutations that both pass the suite
    without this test: dropping the (a, b) -> (strong, weak) orientation swap
    in `_count`, and crediting a pair's win always to the stronger player
    instead of to whichever side actually had the better metric value.

    6 pairs: team 2 is stronger, team 2 is better (higher metal_income_rate),
    team 2 wins -- concordant, and the winner is the (stronger) better side.
    4 pairs: team 1 is stronger, but team 2 is better, and team 2 wins --
    discordant, and the winner is the (weaker) better side. So concordance is
    6/10 = 0.6, but every one of the 10 pairs' win went to the metric-better
    side, so win_concordance is 10/10 = 1.0. Without the swap, concordance
    would come out 0.0; crediting wins to "strong" would make win_concordance
    0.6 instead of 1.0 -- both were checked by hand by reverting each fix
    locally and confirming this test then fails.
    """
    specs = [(20.0, 30.0, 40.0, 50.0, False)] * 6 + [(30.0, 20.0, 40.0, 50.0, False)] * 4
    teams, wide = _pairs(specs)
    sig = _sig(group_signals("M", "geo", teams, wide, unc_cut=CUT, min_pairs=10), 300, "metal_income_rate")
    assert (sig.n_pairs, sig.concordance) == (10, 0.6)
    assert (sig.win_n, sig.win_concordance) == (10, 1.0)


def test_degenerate_check_uses_the_previous_checkpoint_window():
    """metal_produced is cumulative, so a team frozen between checkpoints (0
    produced in the 300->480 window, even though its cumulative total still
    looks fine) is degenerate at 480 but not at 300, where there's no
    previous checkpoint and the whole cumulative total is the window."""
    teams = [TeamInfo("g1", 1, 0, 30.0, 3.0, True), TeamInfo("g1", 2, 1, 20.0, 3.0, False)]
    wide = {
        ("g1", 1): {300: {"metal_income_rate": 50.0, "metal_produced": 1000.0},
                    480: {"metal_income_rate": 55.0, "metal_produced": 1000.0}},   # 0 produced in the 300->480 window
        ("g1", 2): {300: {"metal_income_rate": 40.0, "metal_produced": 1000.0},
                    480: {"metal_income_rate": 45.0, "metal_produced": 2000.0}},
    }
    sigs = group_signals("M", "geo", teams, wide, unc_cut=CUT, min_pairs=1)
    assert _sig(sigs, 300, "metal_income_rate").n_pairs == 1
    assert _sig(sigs, 480, "metal_income_rate").n_pairs == 0


def test_no_signal_when_concordance_is_even():
    specs = [(30.0, 20.0, 50.0, 40.0, True)] * 5 + [(30.0, 20.0, 30.0, 50.0, True)] * 5   # 5 concordant, 5 discordant
    teams, wide = _pairs(specs)
    sig = _sig(group_signals("M", "geo", teams, wide, unc_cut=CUT, min_pairs=10), 300, "metal_income_rate")
    assert (sig.n_pairs, sig.concordance, sig.verdict) == (10, 0.5, "no_signal")


def test_every_cell_is_reported_once():
    teams, wide = _pairs([(30.0, 20.0, 50.0, 40.0, True)] * 3)
    sigs = group_signals("M", "geo", teams, wide, unc_cut=CUT, min_pairs=10)
    assert len(sigs) == 4 * len(EXPLORED_METRICS)
    assert len({(s.checkpoint_s, s.metric) for s in sigs}) == len(sigs)
    assert not {"first_t2_s", "commander_died_s", "commander_selfd_s"} & set(EXPLORED_METRICS)


def test_unknown_metric_name_is_schema_drift():
    teams, wide = _pairs([(30.0, 20.0, 50.0, 40.0, True)], metric="not_a_metric")
    with pytest.raises(SchemaError):
        group_signals("M", "geo", teams, wide, unc_cut=CUT, min_pairs=10)


def _finding(name, cp, pct):
    return Finding(name=name, checkpoint_s=cp, my_value=1.0, median=0.0, n=10, pct=pct, direction=1, rank=1,
                   consistent=False)


def _signal(cp, metric, verdict, concordance=0.68):
    return Signal("M", "geo", cp, metric, 40, concordance, 0.5, 0.8, 0.01, 0.05, 40, 0.6, 0.2, 1, verdict)


def test_rank_findings_puts_leading_first_and_keeps_order_inside():
    fs = [_finding("a", 300, 1.0), _finding("b", 300, 0.95), _finding("c", 480, 0.9), _finding("d", 480, 0.86)]
    sigs = {(480, "c"): _signal(480, "c", "tracks_skill"), (300, "a"): _signal(300, "a", "no_signal"),
            (480, "d"): _signal(480, "d", "tracks_skill")}
    assert [f.name for f in rank_findings(fs, sigs, k=3)] == ["c", "d", "a"]
    assert [f.name for f in rank_findings(fs, {}, k=8)] == ["a", "b", "c", "d"]


def test_rank_findings_small_validated_deviation_does_not_lead():
    # |pct - 0.5| >= 0.34 leads (boundary 0.16 / 0.84 included, either side); a validated 0.65 is "in line with peers"
    fs = [_finding("big", 300, 0.0), _finding("neg", 480, 0.10), _finding("edge", 480, 0.84),
          _finding("low_edge", 600, 0.16), _finding("small", 720, 0.65)]   # incoming order, as top_findings gives
    sigs = {(480, "edge"): _signal(480, "edge", "tracks_skill"), (480, "neg"): _signal(480, "neg", "tracks_skill"),
            (600, "low_edge"): _signal(600, "low_edge", "tracks_skill"),
            (720, "small"): _signal(720, "small", "tracks_skill")}
    assert [f.name for f in rank_findings(fs, sigs, k=8)] == ["neg", "edge", "low_edge", "big", "small"]
    assert [f.name for f in rank_findings(fs, sigs, k=3)] == ["neg", "edge", "low_edge"]


def test_signal_tags():
    assert signal_tag(_signal(300, "a", "tracks_skill", 0.68)) == "[skill 68%]"
    assert signal_tag(_signal(300, "a", "no_signal")) == "[no signal]"
    assert signal_tag(_signal(300, "a", "contradicts")) == "[contradicts]"
    assert signal_tag(_signal(300, "a", "neutral")) == "[neutral]"
    assert signal_tag(_signal(300, "a", "insufficient")) == "[insufficient]"
    assert signal_tag(None) == "[untested]"


def test_run_explore_writes_every_group_and_renders(tmp_path, user_matches):
    from barcoach.metrics import MetricRow
    from barcoach.store import Store

    base = user_matches[0]
    with Store(tmp_path / "t.db") as store:
        for i in range(12):
            gid = f"g{i:02d}"
            m = dict(base, id=gid,
                     players=[dict(base["players"][0], teamID=t, userID=500 + 2 * i + t, skill=s, skillUncertainty=3.0,
                                   allyTeamID=t - 1) for t, s in ((1, 30.0), (2, 20.0))],
                     teams=[{"teamID": t, "startSpot": f"P{t}", "startSpotLabel": "Geo"} for t in (1, 2)],
                     allyTeams=[{"allyTeamID": 0, "won": True}, {"allyTeamID": 1, "won": False}])
            store.upsert_match(m, events_available=True)
            store.upsert_players(m)
            rows = [MetricRow(t, 300, n, v) for t, inc in ((1, 50.0), (2, 40.0))
                    for n, v in (("metal_produced", 1000.0), ("metal_income_rate", inc))]
            store.replace_match_metrics(gid, rows, roles={}, shares={}, version=4, computed_at="t")
        results = run_explore(store, version=4, computed_at="now", min_pairs=10)
        assert [(g.map_name, g.spot, g.mirror_pairs) for g in results] == [(base["map"], "geo", 12)]
        stored = store.metric_signals(base["map"], "geo")
        assert len(stored) == 4 * len(EXPLORED_METRICS)
        cell = next(r for r in stored if r["checkpoint_s"] == 300 and r["metric"] == "metal_income_rate")
        assert (cell["verdict"], cell["n_pairs"], cell["metrics_version"], cell["computed_at"]) == ("tracks_skill", 12, 4, "now")
        text = render_signals(results, min_pairs=10)
        assert f"{base['map']} / geo -- 12 mirror pairs" in text
        assert "metal_income_rate" in text and "tracks_skill" in text
        assert run_explore(store, version=4, computed_at="x", spot="front") == []    # filter hits nothing


def test_run_explore_unfiltered_clears_stale_groups_filtered_leaves_others(tmp_path, user_matches):
    """Task 4 deviation (from Task 3's review): replace_metric_signals(groups=None,...)
    clears the WHOLE metric_signal table on an unfiltered run, so a group that no
    longer has matches at the current version doesn't keep stale rows forever. A
    filtered (--map/--spot) run must only touch the groups it recomputed."""
    from barcoach.metrics import MetricRow
    from barcoach.store import Store

    base = user_matches[0]
    with Store(tmp_path / "t.db") as store:
        for i in range(12):
            gid = f"g{i:02d}"
            m = dict(base, id=gid,
                     players=[dict(base["players"][0], teamID=t, userID=500 + 2 * i + t, skill=s, skillUncertainty=3.0,
                                   allyTeamID=t - 1) for t, s in ((1, 30.0), (2, 20.0))],
                     teams=[{"teamID": t, "startSpot": f"P{t}", "startSpotLabel": "Geo"} for t in (1, 2)],
                     allyTeams=[{"allyTeamID": 0, "won": True}, {"allyTeamID": 1, "won": False}])
            store.upsert_match(m, events_available=True)
            store.upsert_players(m)
            rows = [MetricRow(t, 300, n, v) for t, inc in ((1, 50.0), (2, 40.0))
                    for n, v in (("metal_produced", 1000.0), ("metal_income_rate", inc))]
            store.replace_match_metrics(gid, rows, roles={}, shares={}, version=4, computed_at="t")

        # Pre-insert a stale group's signal row: a (map, spot) with no matches at version 4.
        stale_sig = Signal(base["map"], "stale-spot", 300, "metal_income_rate", 40, 0.6, 0.5, 0.8, 0.01, 0.05,
                            40, 0.6, 0.2, 1, "tracks_skill")
        store.replace_metric_signals([(base["map"], "stale-spot")], [stale_sig], version=3, computed_at="earlier")
        assert len(store.metric_signals(base["map"], "stale-spot")) == 1

        # Unfiltered run: clears the whole table, so the stale group's rows are gone.
        run_explore(store, version=4, computed_at="now", min_pairs=10)
        assert store.metric_signals(base["map"], "stale-spot") == []
        assert len(store.metric_signals(base["map"], "geo")) == 4 * len(EXPLORED_METRICS)

        # Re-insert the stale group, then run a filtered (map, spot="geo") run: it
        # must leave the unrelated "stale-spot" group alone.
        store.replace_metric_signals([(base["map"], "stale-spot")], [stale_sig], version=3, computed_at="earlier")
        run_explore(store, version=4, computed_at="later", map_name=base["map"], spot="geo", min_pairs=10)
        assert len(store.metric_signals(base["map"], "stale-spot")) == 1
        assert len(store.metric_signals(base["map"], "geo")) == 4 * len(EXPLORED_METRICS)


def test_signals_current_checks_version_and_direction(tmp_path):
    from dataclasses import replace

    from barcoach.compute import METRICS_VERSION
    from barcoach.explore import signals_current
    from barcoach.store import Store

    sig = Signal("M", "geo", 480, "metal_produced", 40, 0.7, 0.55, 0.82, 0.01, 0.04, 40, 0.6, 0.2, 1, "tracks_skill")
    with Store(tmp_path / "t.db") as store:
        assert signals_current(store, version=METRICS_VERSION) is False                                   # never explored
        store.replace_metric_signals([("M", "geo")], [sig], version=METRICS_VERSION, computed_at="t")
        assert signals_current(store, version=METRICS_VERSION) is True
        # DIRECTION["metal_produced"] is +1: a row written under another direction is stale
        store.replace_metric_signals([("M", "geo")], [replace(sig, direction=-1)], version=METRICS_VERSION, computed_at="t")
        assert signals_current(store, version=METRICS_VERSION) is False
        store.replace_metric_signals([("M", "geo")], [sig], version=METRICS_VERSION - 1, computed_at="t")
        assert signals_current(store, version=METRICS_VERSION) is False
