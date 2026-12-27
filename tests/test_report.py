from __future__ import annotations

import json
import re

import pytest

from barcoach.benchmark import FINDINGS_MIN_N, benchmark_match, top_findings
from barcoach.metrics import METRIC_NAMES
from barcoach.report import Analysis, render_text, to_json
from barcoach.store import Store
from tests.test_benchmark import _seed

INFO = {"map": "Supreme Isthmus", "start_time": "2026-01-01T00:00:00Z", "duration_ms": 600000, "my_name": "p1"}


def _analysis(store: Store, game_id: str, user_id: int, cohorts: tuple[str, ...], notes=()) -> Analysis:
    benches = [(b, top_findings(b)) for b in (benchmark_match(store, game_id, user_id, cohort=c) for c in cohorts)]
    me = next(p for p in store.players(game_id) if p["user_id"] == user_id)
    b0 = benches[0][0]
    return Analysis(
        game_id=game_id, match_info=dict(INFO), my_team=b0.my_team, my_role=b0.my_role,
        position={"start_spot": me["start_spot"], "spot": me["spot"]}, won=b0.won,
        cohorts=benches, notes=list(notes),
    )


def _one_cohort(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    wide = {t: {cp: dict(base, metal_produced=1000 * (i + 1) + 10 * t, trade_ratio=0.5 * t, units_lost=10 - t)
                for i, cp in enumerate((300, 480))} for t in (1, 2, 3, 4)}
    _seed(store, wide, {t: "FRONT" for t in wide}, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
    a = _analysis(store, "g", 101, ("role",))
    store.close()
    return a


def _two_cohorts(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    def wide_for(seed):
        return {t: {cp: dict(base, metal_produced=1000 * (i + 1) + 10 * t + seed, trade_ratio=0.5 * t + seed / 10, units_lost=10 - t)
                    for i, cp in enumerate((300, 480))} for t in (1, 2, 3, 4)}
    spots = {1: "Geo", 2: "Geo", 3: "Front", 4: "Front"}
    _seed(store, wide_for(0), {t: "FRONT" for t in spots}, {t: .5 for t in spots}, [(t, 100 + t, f"p{t}") for t in spots], game_id="g1", spots=spots)
    _seed(store, wide_for(5), {t: "FRONT" for t in spots}, {t: .5 for t in spots}, [(t, 110 + t, f"q{t}") for t in spots], game_id="g2", spots=spots)
    _seed(store, wide_for(9), {t: "FRONT" for t in spots}, {t: .5 for t in spots}, [(t, 120 + t, f"r{t}") for t in spots], game_id="g3", spots=spots)
    a = _analysis(store, "g1", 101, ("spot", "role"), notes=["example note"])
    store.close()
    return a


def test_to_json_shape_with_two_cohorts(tmp_path):
    a = _two_cohorts(tmp_path)
    doc = json.loads(to_json(a, include_rows=True))
    assert doc["game_id"] == "g1" and doc["primary"] == "spot" and doc["my_role"] == "FRONT"
    assert doc["match"]["map"] == "Supreme Isthmus" and doc["match"]["position"] == {"start_spot": "P1", "spot": "geo"}
    assert set(doc["cohorts"]) == {"spot", "role"}
    spot, role = doc["cohorts"]["spot"], doc["cohorts"]["role"]
    assert spot["peer_count"] == 5 and spot["peers"][0] == "g1:2" and "geo" in spot["label"]
    assert role["peer_count"] == 3 and role["peers"] == ["2", "3", "4"]
    for c in (spot, role):
        assert len(c["rows"]) == len(METRIC_NAMES) * 4
        assert {"checkpoint_s", "name", "my_value", "n", "median", "pct", "rank", "direction", "degenerate"} <= set(c["rows"][0])
        assert not {"mean", "z", "signed_z", "std"} & set(c["rows"][0])
        assert c["findings"] and all(f["rank_of"] == f["n"] + 1 for f in c["findings"])
    assert doc["notes"] == ["example note"] and doc["playbook"] is None
    assert doc["checkpoints_s"] == [300, 480, 720, 960]
    r720 = next(r for r in role["rows"] if r["checkpoint_s"] == 720 and r["name"] == "metal_produced")
    assert r720["my_value"] is None and r720["pct"] is None


def test_to_json_omits_rows_by_default(tmp_path):
    a = _two_cohorts(tmp_path)
    raw = to_json(a)
    doc = json.loads(raw)
    assert "rows" not in doc["cohorts"]["spot"] and "rows" not in doc["cohorts"]["role"]
    assert len(raw.encode("utf-8")) < 20_000


def test_render_text_two_cohorts(tmp_path):
    a = _two_cohorts(tmp_path)
    txt = render_text(a)
    assert txt.isascii()
    lines = txt.split("\n")
    assert "Supreme Isthmus" in lines[0] and ("won" in lines[0] or "lost" in lines[0])
    assert "position geo (P1)" in lines[1] and "role FRONT" in lines[1]
    assert "note: example note" in txt
    assert "findings vs geo players on Supreme Isthmus in your history (peers: 5)" in txt
    assert "findings vs same-role peers in this match (peers: 3)" in txt
    head = next(l for l in lines if l.startswith("metric"))
    assert "5:00" in head and "16:00" in head
    assert "pct order: spot role" in txt
    row = next(l for l in lines if l.startswith("trade_ratio"))
    # value followed by two percentiles per observed checkpoint, then null cells
    assert re.search(r"\d\s+\d{1,3}\s+\d{1,3}\s", row) and "null" in row
    # name + (value, pct_spot, pct_role) x 2 observed checkpoints (300, 480) + 2 null cells (720, 960)
    assert len(row.split()) == 1 + 2 * 3 + 2
    apm = next(l for l in lines if l.startswith("apm"))
    assert apm.split()[1] == "null"


def test_table_lines_have_equal_width(tmp_path):
    txt = render_text(_two_cohorts(tmp_path))
    lines = txt.split("\n")
    start = next(i for i, l in enumerate(lines) if l.startswith("metric"))
    table = lines[start:start + 2 + len(METRIC_NAMES)]
    assert len({len(l) for l in table}) == 1


def test_render_text_one_cohort_and_no_findings(tmp_path):
    a = _one_cohort(tmp_path)
    txt = render_text(a)
    assert "findings vs same-role peers in this match (peers: 3)" in txt and "trade_ratio" in txt
    a.cohorts = [(a.cohorts[0][0], [])]
    assert f"none with n >= {FINDINGS_MIN_N}" in render_text(a)


def test_wide_values_keep_a_separator(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    wide = {
        # metal_produced: the user's value at 480 is 1,107,248 -- exactly 9 chars, the old VAL_W --
        # so it used to butt straight up against the previous cell's percentile with no gap.
        1: {300: dict(base, metal_produced=700_000, trade_ratio=100.0), 480: dict(base, metal_produced=1_107_248)},
        2: {300: dict(base, metal_produced=690_000, trade_ratio=1.0), 480: dict(base, metal_produced=1_200_000)},
        3: {300: dict(base, metal_produced=695_000, trade_ratio=1.1), 480: dict(base, metal_produced=1_300_000)},
        4: {300: dict(base, metal_produced=705_000, trade_ratio=1.2), 480: dict(base, metal_produced=1_250_000)},
    }
    roles = {t: "FRONT" for t in wide}
    _seed(store, wide, roles, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
    a = _analysis(store, "g", 101, ("role",))
    store.close()
    txt = render_text(a)

    mp_row = next(l for l in txt.split("\n") if l.startswith("metal_produced"))
    tr_row = next(l for l in txt.split("\n") if l.startswith("trade_ratio"))
    assert "1,107,248" in mp_row
    assert "1,107,248 " in mp_row
    assert re.search(r"\s100\b", tr_row)                       # the user beats every peer
    # name + (value, pct) per observed checkpoint + one "null" token per unobserved one --
    # a merged cell (no separator) would collapse two tokens into one and miss this count.
    assert len(mp_row.split()) == 1 + 2 * 2 + 2   # metal_produced: observed at 300, 480; null at 720, 960
    assert len(tr_row.split()) == 1 + 2 * 1 + 3   # trade_ratio: observed at 300 only; null at 480, 720, 960


def test_afk_cell_and_json_degenerate_row(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    wide = {t: {300: dict(base, metal_produced=1000, trade_ratio=1.0), 480: dict(base, metal_produced=1000 if t == 1 else 2000, trade_ratio=1.0)} for t in (1, 2, 3, 4)}
    _seed(store, wide, {t: "FRONT" for t in wide}, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
    a = _analysis(store, "g", 101, ("role",))
    store.close()
    row_txt = next(l for l in render_text(a).split("\n") if l.startswith("metal_produced"))
    assert "afk" in row_txt
    r = next(r for r in json.loads(to_json(a, include_rows=True))["cohorts"]["role"]["rows"] if r["checkpoint_s"] == 480 and r["name"] == "metal_produced")
    assert r["degenerate"] is True and r["pct"] is None and r["rank"] is None and r["n"] == 3 and r["median"] is not None


def _with_playbook(a):
    from pathlib import Path

    from barcoach.playbook import PlaybookReport, evaluate, parse_playbook
    from barcoach.store import MilestoneStat

    text = "```yaml\nmilestones:\n  - id: t1_geo\n    stage: open\n  - id: metal_donated\n    stage: open\n    target_s: 240\n  - id: t2_con_received\n    stage: handoff\n  - id: t2_lab\n    stage: army\n  - id: commander_selfd\n    stage: army\n    optional: true\n```\n"
    pb = parse_playbook(text, Path("playbooks/m/geo.md"))
    results = evaluate(pb, {"t1_geo": 500.0, "metal_donated": 285.0, "t2_lab": 473.4}, {"t1_geo": MilestoneStat(150.0, 40, 50)})
    a.playbook = PlaybookReport(path="playbooks/m/geo.md", results=results)
    return a


def test_json_playbook_section(tmp_path):
    from barcoach.playbook import STATUSES

    assert STATUSES == {"on time", "late", "hit", "missed", "skipped"}
    a = _with_playbook(_two_cohorts(tmp_path))
    doc = json.loads(to_json(a))
    pb = doc["playbook"]
    assert pb["path"] == "playbooks/m/geo.md"
    by = {m["id"]: m for m in pb["milestones"]}
    assert set(by["t1_geo"]) == {
        "id", "stage", "at_s", "target_s", "target_source", "target_n",
        "hit_rate", "status", "ahead_of", "note", "optional",
    }
    assert {m["status"] for m in pb["milestones"]} <= STATUSES
    assert by["t1_geo"]["status"] == "late" and by["t1_geo"]["target_source"] == "data" and by["t1_geo"]["hit_rate"] == 0.8
    assert by["metal_donated"]["status"] == "late" and by["metal_donated"]["target_source"] == "rule"
    assert by["t2_con_received"]["status"] == "missed" and by["commander_selfd"]["status"] == "skipped"
    assert by["t2_lab"]["ahead_of"] == ["t1_geo"]
    assert json.loads(to_json(_two_cohorts(tmp_path)))["playbook"] is None


def test_text_playbook_section(tmp_path):
    txt = render_text(_with_playbook(_two_cohorts(tmp_path)))
    assert txt.isascii()
    lines = txt.split("\n")
    head = next(i for i, l in enumerate(lines) if l.startswith("playbook (playbooks/m/geo.md)"))
    assert lines[head + 1].strip().startswith("source n/%")   # the header is split across two lines
    block = lines[head:head + 8]
    t1 = next(l for l in block if l.strip().startswith("t1_geo"))
    assert "8:20" in t1 and "2:30" in t1 and "data n=40 80%" in t1 and "late" in t1
    lab = next(l for l in block if l.strip().startswith("t2_lab"))
    assert "OUT OF ORDER" in lab and "t1_geo" in lab
    assert any("missed" in l for l in block if l.strip().startswith("t2_con_received"))
    assert head < next(i for i, l in enumerate(lines) if l.startswith("metric"))   # before the table


def test_source_column_variants():
    from barcoach.playbook import MilestoneResult
    from barcoach.report import _source

    rule_with_rate = MilestoneResult(
        id="a", stage="s", at_s=100.0, target_s=90.0, target_source="rule",
        target_n=None, hit_rate=0.9, status="late", ahead_of=(), note=None, optional=False,
    )
    rule_without_rate = MilestoneResult(
        id="e", stage="s", at_s=100.0, target_s=90.0, target_source="rule",
        target_n=None, hit_rate=None, status="late", ahead_of=(), note=None, optional=False,
    )
    no_target_but_stat = MilestoneResult(
        id="b", stage="s", at_s=None, target_s=None, target_source=None,
        target_n=0, hit_rate=0.0, status="missed", ahead_of=(), note=None, optional=False,
    )
    no_stat_at_all = MilestoneResult(
        id="c", stage="s", at_s=None, target_s=None, target_source=None,
        target_n=None, hit_rate=None, status="missed", ahead_of=(), note=None, optional=False,
    )
    data_target = MilestoneResult(
        id="d", stage="s", at_s=100.0, target_s=150.0, target_source="data",
        target_n=40, hit_rate=0.8, status="on time", ahead_of=(), note=None, optional=False,
    )
    assert _source(rule_with_rate) == "rule 90%"
    # a rule target never depends on history data, so a missing hit rate must not fall through to "-".
    assert _source(rule_without_rate) == "rule"
    assert _source(no_target_but_stat) == "- n=0 0%"
    assert _source(no_stat_at_all) == "-"
    assert _source(data_target) == "data n=40 80%"


def test_secs_rounds_up_so_late_status_cannot_show_equal_times():
    from barcoach.report import _secs

    assert _secs(240.5) == "4:01"
    assert _secs(240.0) == "4:00"
    assert _secs(None) == "-"
    # the motivating case: at_s just over the target must not print the same m:ss as the target
    assert _secs(240.5) != _secs(240.0)
    # this is display rounding only, not the status authority: two fractional values that both
    # round up to the same second (e.g. a 150.2s data median against a 150.6s hit) can still
    # print an equal 'mine' and 'target' on a 'late' row -- `status` is what to trust, not the text.
    assert _secs(150.2) == _secs(150.6) == "2:31"


def test_header_shows_in_game_duration(tmp_path):
    a = _one_cohort(tmp_path)
    a.match_info["duration_frames"] = 34_479          # 1149.3 s
    first = render_text(a).split("\n")[0]
    assert "19:09" in first and "wall" not in first


def test_header_duration_unknown_without_frames(tmp_path):
    a = _one_cohort(tmp_path)
    a.match_info["duration_frames"] = None
    first = render_text(a).split("\n")[0]
    assert "  ?  " in first and "wall" not in first


def test_findings_carry_signal_in_json_and_tag_in_text(tmp_path):
    import json

    from barcoach.explore import Signal
    from barcoach.report import render_text, to_json

    a = _one_cohort(tmp_path)
    b, fs = a.cohorts[0]
    assert fs, "fixture must yield at least one finding"
    f0 = fs[0]
    a.signals = {(f0.checkpoint_s, f0.name): Signal("M", "geo", f0.checkpoint_s, f0.name, 40, 0.68, 0.52, 0.8,
                                                    0.02, 0.05, 40, 0.6, 0.2, 1, "tracks_skill")}
    doc = json.loads(to_json(a))
    got = doc["cohorts"][b.cohort]["findings"]
    assert got[0]["signal"] == {"verdict": "tracks_skill", "concordance": 0.68, "q": 0.05}
    assert all(g["signal"] is None for g in got[1:])
    text = render_text(a)
    assert "[skill 68%]" in text
    assert len(fs) >= 2, "fixture must yield a second finding to exercise the [untested] tag"
    # the footer legend always contains the literal "[untested]" now, so check fs[1]'s
    # own finding line rather than the text as a whole (which could pass on the legend alone).
    assert any(fs[1].name in l and l.rstrip().endswith("[untested]") for l in text.splitlines())


def test_playbook_variant_in_json_and_text(tmp_path):
    a = _with_playbook(_two_cohorts(tmp_path))
    pb = json.loads(to_json(a))["playbook"]
    assert (pb["variant"], pb["variant_note"], pb["variant_n"]) == (None, None, None)   # no variants: as before
    assert not any(l.strip().startswith("line:") for l in render_text(a).split("\n"))
    a.playbook.variant, a.playbook.variant_note, a.playbook.variant_n = "self-tech", "own T2 lab", 34
    pb = json.loads(to_json(a))["playbook"]
    assert (pb["variant"], pb["variant_note"], pb["variant_n"]) == ("self-tech", "own T2 lab", 34)
    lines = render_text(a).split("\n")
    head = next(i for i, l in enumerate(lines) if l.startswith("playbook (playbooks/m/geo.md)"))
    assert lines[head + 1] == "  line: self-tech -- own T2 lab; top-quartile teams on this line: 34"


def test_json_constraints_section(tmp_path):
    doc = json.loads(to_json(_two_cohorts(tmp_path)))
    cs = doc["constraints"]
    assert cs["cohort"] == "spot" and [c["checkpoint_s"] for c in cs["checkpoints"]] == [300, 480, 720]
    assert all(c["binding"] is None for c in cs["checkpoints"])
    cand = cs["checkpoints"][0]["candidates"]
    assert [k["name"] for k in cand] == ["build_power", "metal_income", "energy_waste", "idle_army"]
    assert set(cand[0]) == {"name", "fires", "strength", "reason", "inputs"}
    assert set(cand[0]["inputs"][0]) == {"metric", "value", "n", "median", "pct", "usable"}
    assert cand[0]["fires"] is None and "no value" in cand[0]["reason"]
    assert doc["notes"] == ["example note"]   # no input has any data here: reasons stay in the candidates


def test_json_constraints_binding_and_notes(tmp_path):
    from barcoach.benchmark import top_findings
    from tests.test_constraints import _bench

    b = _bench(tmp_path, {"energy_excess_pct": 100.0, "idle_army_share": None})
    a = Analysis(game_id="me", match_info=dict(INFO), my_team=1, my_role="FRONT", position={"spot": "geo"},
                 won=True, cohorts=[(b, top_findings(b))], notes=["n0"])
    doc = json.loads(to_json(a))
    assert [c["binding"] for c in doc["constraints"]["checkpoints"]] == [None, None, None]
    assert doc["notes"][0] == "n0" and "idle_army_share has no value" in doc["notes"][1]
    b = _bench(tmp_path, {"energy_excess_pct": 100.0})
    a.cohorts = [(b, [])]
    doc = json.loads(to_json(a))
    assert [c["binding"] for c in doc["constraints"]["checkpoints"]] == ["energy_waste"] * 3
    assert doc["notes"] == ["n0"]


def test_json_constraints_without_spot_cohort(tmp_path):
    doc = json.loads(to_json(_one_cohort(tmp_path)))
    assert doc["constraints"]["checkpoints"] == [] and any("no spot cohort" in n for n in doc["notes"])


def test_json_playbook_levers(tmp_path):
    from barcoach.playbook import Lever

    a = _with_playbook(_two_cohorts(tmp_path))
    assert json.loads(to_json(a))["playbook"]["levers"] == []
    a.playbook.levers = (Lever("build_power", "Construction Turret by 7:15"),)
    assert json.loads(to_json(a))["playbook"]["levers"] == [{"constraint": "build_power", "do": "Construction Turret by 7:15"}]
