from __future__ import annotations

from pathlib import Path

import pytest

from barcoach.playbook import (
    DATA_TARGET_MIN_N,
    Playbook,
    PlaybookError,
    PlaybookItem,
    evaluate,
    load_playbook,
    parse_playbook,
    playbook_path,
    select_variant,
    slug,
    variant_items,
)
from barcoach.store import MilestoneStat

REPO = Path(__file__).resolve().parents[1]

GOOD = """# Geo

Prose about the line. It may mention `code` and # hashes in prose.

```yaml
milestones:
  - id: t1_geo
    stage: open
  - id: metal_donated
    stage: open
    target_s: 240      # rule: donate before 4:00
    note: 430 M to tech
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


def test_slug_and_path():
    assert slug("Supreme Isthmus v2.1") == "supreme-isthmus-v2-1"
    assert slug("second front") == "second-front"
    assert playbook_path(Path("pb"), "Supreme Isthmus v2.1", "geo sea") == Path("pb/supreme-isthmus-v2-1/geo-sea.md")


def test_slug_rejects_empty_result():
    with pytest.raises(ValueError):
        slug("!!!")
    with pytest.raises(ValueError):
        slug("   ")


def test_parse_good_playbook():
    pb = parse_playbook(GOOD, Path("x.md"))
    assert [i.id for i in pb.items] == ["t1_geo", "metal_donated", "t2_con_received", "t2_mex", "adv_geo", "t2_lab", "commander_selfd"]
    don = pb.items[1]
    assert don == PlaybookItem(id="metal_donated", stage="open", target_s=240.0, note="430 M to tech", optional=False)
    assert pb.items[-1].optional is True
    assert parse_playbook("```yaml\nmilestones:\n  - id: t2_lab\n```\n", Path("y.md")).items[0].stage == "t2_lab"   # stage defaults to id


def test_parse_strips_matching_quotes():
    text = "```yaml\nmilestones:\n  - id: \"t1_geo\"\n    note: 'x'\n```\n"
    pb = parse_playbook(text, Path("q.md"))
    assert pb.items[0].id == "t1_geo"
    assert pb.items[0].note == "x"


def test_parse_empty_note_is_none():
    text = "```yaml\nmilestones:\n  - id: t1_geo\n    note:\n```\n"
    pb = parse_playbook(text, Path("n.md"))
    assert pb.items[0].note is None


def test_parse_zero_blocks_hint():
    with pytest.raises(PlaybookError, match=r"found 0; the block must open with a line that is exactly ```yaml"):
        parse_playbook("no block here", Path("bad.md"))


def test_parse_multiple_blocks_lists_lines():
    text = "```yaml\nmilestones:\n  - id: t1_geo\n```\n```yaml\nmilestones:\n  - id: t2_lab\n```\n"
    with pytest.raises(PlaybookError, match=r"found 2 \(lines 1, 5\)"):
        parse_playbook(text, Path("bad.md"))


def test_parse_stage_grouping_violation():
    text = (
        "```yaml\n"
        "milestones:\n"
        "  - id: t1_geo\n"
        "    stage: open\n"
        "  - id: metal_donated\n"
        "    stage: handoff\n"
        "  - id: t2_con_received\n"
        "    stage: open\n"
        "```\n"
    )
    with pytest.raises(
        PlaybookError,
        match=(
            r"stage 'open' \(first used at line 3\) reappears after "
            r"stage 'handoff' \(line 5\); items of one stage must be listed together"
        ),
    ) as e:
        parse_playbook(text, Path("bad.md"))
    assert str(e.value).startswith("bad.md, line 7:")


def test_parse_no_milestones_header_falls_back_to_fence_line():
    # A block with only comments/blank lines never finds a 'milestones:' header,
    # so header_line is None -- fall back to the line right after the fence.
    text = "```yaml\n# just a comment\n\n```\n"
    with pytest.raises(PlaybookError, match="no milestones") as e:
        parse_playbook(text, Path("bad.md"))
    assert str(e.value).startswith("bad.md, line 1:")


def test_parse_unterminated_quote():
    # ' #' starts a comment even inside quotes, so `note: "build #2 first"` is cut
    # to `"build` before parsing ever sees the closing quote.
    text = "```yaml\nmilestones:\n  - id: t1_geo\n    note: \"build #2 first\"\n```\n"
    with pytest.raises(PlaybookError, match="unterminated quote") as e:
        parse_playbook(text, Path("bad.md"))
    assert str(e.value).startswith("bad.md, line 4:")


def test_parse_mismatched_quote():
    text = "```yaml\nmilestones:\n  - id: t1_geo\n    note: \"hi'\n```\n"
    with pytest.raises(PlaybookError, match="unterminated quote"):
        parse_playbook(text, Path("bad.md"))


def test_parse_lone_quote():
    text = "```yaml\nmilestones:\n  - id: t1_geo\n    note: \"\n```\n"
    with pytest.raises(PlaybookError, match="unterminated quote"):
        parse_playbook(text, Path("bad.md"))


@pytest.mark.parametrize("text, message, line, is_item", [
    ("no block here", "exactly one", None, False),
    ("```yaml\nmilestones:\n  - id: t1_geo\n```\n```yaml\nmilestones:\n  - id: t2_lab\n```\n", "exactly one", None, False),
    ("```yaml\nmilestones:\n  - id: t1_geo\n", "not closed", 1, False),
    ("```yaml\nsteps:\n  - id: t1_geo\n```\n", "expected 'milestones:'", 2, False),
    ("```yaml\nmilestones:\n```\n", "no milestones", 2, False),
    ("```yaml\nmilestones:\n  - id: warp_drive\n```\n", "unknown milestone", 3, False),
    ("```yaml\nmilestones:\n  - id: t1_geo\n  - id: t1_geo\n```\n", "duplicate milestone", 4, False),
    ("```yaml\nmilestones:\n  - id: t1_geo\n    colour: red\n```\n", "unknown key", 4, False),
    ("```yaml\nmilestones:\n  - id: t1_geo\n    target_s: soon\n```\n", "target_s", 3, True),
    ("```yaml\nmilestones:\n  - id: t1_geo\n    target_s: nan\n```\n", "finite", 3, True),
    ("```yaml\nmilestones:\n  - id: t1_geo\n    target_s: inf\n```\n", "finite", 3, True),
    ("```yaml\nmilestones:\n  - id: t1_geo\n    optional: maybe\n```\n", "optional", 3, True),
    ("```yaml\nmilestones:\n  - stage: open\n```\n", "missing 'id'", 3, False),
    ("```yaml\nmilestones:\n  id: t1_geo\n```\n", "line 3", 3, False),
    ("```yaml\nmilestones:\n  - id: t1_geo\n    stage:\n```\n", "stage is empty", 3, True),
])
def test_parse_errors_name_file_and_line(text, message, line, is_item):
    with pytest.raises(PlaybookError, match=message) as e:
        parse_playbook(text, Path("bad.md"))
    assert "bad.md" in str(e.value)
    if line is None:
        assert str(e.value).startswith("bad.md:")
    elif is_item:
        assert str(e.value).startswith(f"bad.md, item at line {line}:")
    else:
        assert str(e.value).startswith(f"bad.md, line {line}:")


def test_load_playbook_missing_file_is_none(tmp_path):
    assert load_playbook(tmp_path, "Supreme Isthmus v2.1", "geo") is None
    p = playbook_path(tmp_path, "Supreme Isthmus v2.1", "geo")
    p.parent.mkdir(parents=True)
    p.write_text(GOOD, encoding="utf-8")
    assert load_playbook(tmp_path, "Supreme Isthmus v2.1", "geo").path == p


def test_load_playbook_bom_and_crlf(tmp_path):
    content = "```yaml\r\nmilestones:\r\n  - id: t1_geo\r\n```\r\n".encode("utf-8-sig")
    p = playbook_path(tmp_path, "Map", "geo")
    p.parent.mkdir(parents=True)
    p.write_bytes(content)
    pb = load_playbook(tmp_path, "Map", "geo")
    assert pb is not None and [i.id for i in pb.items] == ["t1_geo"]


def test_load_playbook_bad_encoding_raises(tmp_path):
    p = playbook_path(tmp_path, "Map", "geo")
    p.parent.mkdir(parents=True)
    content = b"# Geo\n\nProse with a caf\xe9 accent.\n\n```yaml\nmilestones:\n  - id: t1_geo\n```\n"
    p.write_bytes(content)
    with pytest.raises(PlaybookError, match="not UTF-8") as e:
        load_playbook(tmp_path, "Map", "geo")
    assert str(p) in str(e.value)


FIXTURE_PLAYBOOKS = REPO / "tests" / "fixtures" / "playbooks"


def test_fixture_geo_playbook_parses():
    pb = load_playbook(FIXTURE_PLAYBOOKS, "Example Map", "geo")
    assert pb is not None and {"t1_geo", "t2_con_received", "t2_lab"} <= {i.id for i in pb.items}


def test_fixture_geo_playbook_has_both_lines():
    pb = load_playbook(FIXTURE_PLAYBOOKS, "Example Map", "geo")
    assert [v.name for v in pb.variants] == ["self-tech", "eco"]
    st, eco = pb.variants
    assert select_variant(pb, {"t2_lab": 260.0}) == st
    assert select_variant(pb, {"t2_con_received": 310.0, "t2_lab": 470.0}) == eco
    own = {i.id for i in variant_items(pb, st)}
    assert "t2_con_received" not in own and "metal_donated" not in own and "t2_lab" in own
    plays = {"air_plant", "bomber_pack", "stealth_raid", "t2_artillery", "static_defense", "vent_advanced", "vent_safe"}
    assert all(i.optional for i in pb.items if i.id in plays) and plays <= {i.id for i in pb.items}


def test_fixture_tech_playbook_parses():
    pb = load_playbook(FIXTURE_PLAYBOOKS, "Example Map", "tech")
    assert pb is not None and {"t2_lab", "t2_mex"} <= {i.id for i in pb.items}


def test_fixture_hand_off_playbook_parses():
    pb = load_playbook(FIXTURE_PLAYBOOKS, "Example Map", "front")
    assert pb is not None and {"t2_con_received", "t2_mex"} <= {i.id for i in pb.items}


# -- evaluate ------------------------------------------------------------------

PB = parse_playbook(GOOD, Path("x.md"))


def _by_id(results):
    return {r.id: r for r in results}


def test_evaluate_player01_hand_off_line():
    mine = {"t1_geo": 162.3, "metal_donated": 285.0, "t2_con_received": 330.4, "t2_mex": 330.4,
            "adv_geo": 389.3, "t2_lab": 473.4, "commander_selfd": 487.5}
    stats = {"t1_geo": MilestoneStat(150.0, 40, 50), "t2_lab": MilestoneStat(500.0, 45, 50), "adv_geo": MilestoneStat(400.0, 3, 50)}
    r = _by_id(evaluate(PB, mine, stats))
    assert (r["t1_geo"].status, r["t1_geo"].target_source, r["t1_geo"].target_n, r["t1_geo"].hit_rate) == ("late", "data", 40, 0.8)
    assert (r["metal_donated"].status, r["metal_donated"].target_s, r["metal_donated"].target_source) == ("late", 240.0, "rule")
    assert r["t2_lab"].status == "on time"
    assert r["adv_geo"].status == "hit" and r["adv_geo"].target_s is None      # n_hit 3 < 5: no data target
    assert r["t2_con_received"].status == "hit" and r["t2_con_received"].target_source is None
    assert all(x.ahead_of == () for x in r.values())                           # 330.4 == 330.4 is in order


def test_evaluate_self_tech_line_missed_and_out_of_order():
    # Player58's self-tech line against the hand-off playbook: hand-off steps missed,
    # and his own T2 lab came before the eco stage -> out of order (the skill asks which line he meant)
    mine = {"t1_geo": 131.9, "t2_lab": 247.5, "t2_mex": 416.9, "adv_geo": 610.8}
    r = _by_id(evaluate(PB, mine, {}))
    assert r["metal_donated"].status == "missed" and r["t2_con_received"].status == "missed"
    assert r["commander_selfd"].status == "skipped"                              # optional
    assert r["t2_lab"].ahead_of == ("t2_mex", "adv_geo")
    # a missed step alone never makes a later one out of order
    only = _by_id(evaluate(PB, {"t1_geo": 131.9, "t2_lab": 247.5}, {}))
    assert only["t2_lab"].ahead_of == ()
    late_geo = _by_id(evaluate(PB, {"t1_geo": 500.0, "t2_mex": 300.0, "t2_lab": 450.0}, {}))
    assert late_geo["t2_mex"].ahead_of == ("t1_geo",) and late_geo["t2_lab"].ahead_of == ("t1_geo",)
    assert late_geo["t1_geo"].ahead_of == ()


def test_evaluate_free_order_within_a_stage():
    r = _by_id(evaluate(PB, {"t2_mex": 400.0, "adv_geo": 350.0}, {}))
    assert r["t2_mex"].ahead_of == () and r["adv_geo"].ahead_of == ()


def test_evaluate_zero_hit_stat_vs_missing_stat():
    # Approved change to the plan: once the top cohort is non-empty, milestone_stats
    # returns an entry for EVERY milestone id. A milestone no top team reached is a
    # true zero, MilestoneStat(None, 0, n_cohort) -- not absent. That must give no
    # data target, but a known (if zero) hit rate. A milestone absent from `stats`
    # entirely (e.g. empty cohort) must give hit_rate is None, not 0.0.
    stats = {"t2_lab": MilestoneStat(None, 0, 50)}
    r = _by_id(evaluate(PB, {}, stats))
    assert r["t2_lab"].target_s is None and r["t2_lab"].target_source is None
    assert r["t2_lab"].hit_rate == 0.0
    assert r["adv_geo"].hit_rate is None


def test_evaluate_at_equal_target_is_on_time():
    r = _by_id(evaluate(PB, {"metal_donated": 240.0}, {}))
    assert r["metal_donated"].status == "on time"


def test_evaluate_data_target_min_n_boundary():
    stats_hit = {"t1_geo": MilestoneStat(150.0, DATA_TARGET_MIN_N, 50)}
    r = _by_id(evaluate(PB, {"t1_geo": 100.0}, stats_hit))
    assert r["t1_geo"].target_source == "data" and r["t1_geo"].target_s == 150.0

    stats_below = {"t1_geo": MilestoneStat(150.0, DATA_TARGET_MIN_N - 1, 50)}
    r2 = _by_id(evaluate(PB, {"t1_geo": 100.0}, stats_below))
    assert r2["t1_geo"].target_source is None and r2["t1_geo"].target_s is None


def test_evaluate_rule_target_ignores_data_but_keeps_hit_rate():
    stats = {"metal_donated": MilestoneStat(200.0, 30, 50)}
    r = _by_id(evaluate(PB, {"metal_donated": 100.0}, stats))
    res = r["metal_donated"]
    assert res.target_source == "rule" and res.target_s == 240.0
    assert res.target_n is None
    assert res.hit_rate == 0.6


# -- variants (spec playbook-variants sections 3-4) ---------------------------

VARIANTS = """# Geo

```yaml
milestones:
  - id: t1_geo
    stage: open
  - id: metal_donated
    stage: handoff
    variant: eko
  - id: t2_con_received
    stage: handoff
    variant: "eko"
  - id: t2_lab
    stage: army
  - id: bomber_pack
    stage: plays
    optional: true
variants:
  - name: self-tech
    when: t2_lab
    unless: t2_con_received, metal_donated   # either hand-off step rules it out
    note: own T2 lab
  - name: eko
    note: hand-off line
```
"""

PBV = parse_playbook(VARIANTS, Path("v.md"))


def test_parse_variants():
    assert [v.name for v in PBV.variants] == ["self-tech", "eko"]
    st, eko = PBV.variants
    assert st.when == ("t2_lab",) and st.unless == ("t2_con_received", "metal_donated") and st.note == "own T2 lab"
    assert eko.when == () and eko.unless == () and eko.note == "hand-off line"
    by = {i.id: i for i in PBV.items}
    assert by["metal_donated"].variants == ("eko",) and by["t2_con_received"].variants == ("eko",)
    assert by["t1_geo"].variants == ()


def test_playbook_without_variants_has_none():
    assert PB.variants == ()
    assert select_variant(PB, {"t2_lab": 1.0}) is None
    assert variant_items(PB, None) == PB.items


def test_variant_items_keep_shared_and_own_in_file_order():
    st, eko = PBV.variants
    assert [i.id for i in variant_items(PBV, eko)] == ["t1_geo", "metal_donated", "t2_con_received", "t2_lab", "bomber_pack"]
    assert [i.id for i in variant_items(PBV, st)] == ["t1_geo", "t2_lab", "bomber_pack"]


@pytest.mark.parametrize("reached, expected", [
    ({"t2_lab": 250.0}, "self-tech"),
    ({"t2_lab": 470.0, "t2_con_received": 330.0}, "eko"),     # unless rules self-tech out
    ({"t2_lab": 470.0, "metal_donated": 285.0}, "eko"),
    ({"t1_geo": 160.0}, "eko"),                                # when not met: the default
    ({}, "eko"),
])
def test_select_variant_first_match_wins(reached, expected):
    assert select_variant(PBV, reached).name == expected


def test_variant_matches_is_the_selection_rule():
    st, eko = PBV.variants
    assert st.matches({"t2_lab": 1.0}) and not st.matches({"t2_lab": 1.0, "metal_donated": 2.0})
    assert eko.matches({}) and eko.matches({"t2_lab": 1.0})


def test_evaluate_grades_only_the_variant_line():
    st = PBV.variants[0]
    r = _by_id(evaluate(PBV, {"t1_geo": 131.9, "t2_lab": 247.5}, {}, variant=st))
    assert set(r) == {"t1_geo", "t2_lab", "bomber_pack"}
    assert r["bomber_pack"].status == "skipped" and r["t2_lab"].ahead_of == ()


def test_list_values_are_trimmed_and_may_be_quoted():
    text = VARIANTS.replace("    when: t2_lab\n", "    when: ' t2_lab ,t1_geo '\n")
    assert parse_playbook(text, Path("v.md")).variants[0].when == ("t2_lab", "t1_geo")


def _v(milestones: str, variants: str) -> str:
    return f"```yaml\nmilestones:\n{milestones}variants:\n{variants}```\n"


@pytest.mark.parametrize("text, message, line, is_item", [
    # rule 1: `variant` on an item needs a variants section
    ("```yaml\nmilestones:\n  - id: t1_geo\n    variant: eko\n```\n", "no 'variants:'", 3, True),
    # rule 2: exactly one default, listed last
    (_v("  - id: t1_geo\n", "  - name: a\n    when: t2_lab\n"), "default", 4, False),
    (_v("  - id: t1_geo\n", "  - name: eko\n  - name: a\n    when: t2_lab\n"), "last", 5, True),
    (_v("  - id: t1_geo\n", "  - name: a\n  - name: b\n"), "one default", 6, True),
    # rule 4: known ids, no empty entries
    (_v("  - id: t1_geo\n", "  - name: a\n    when: warp_drive\n  - name: b\n"), "unknown milestone", 5, True),
    (_v("  - id: t1_geo\n", "  - name: a\n    unless: t2_lab,\n  - name: b\n"), "empty", 5, True),
    # rule 5: referenced variants exist
    (_v("  - id: t1_geo\n    variant: eko\n", "  - name: b\n"), "unknown variant 'eko'", 3, True),
    # rule 6: every variant has at least one item
    (_v("  - id: t1_geo\n    variant: b\n", "  - name: a\n    when: t2_lab\n  - name: b\n"), "variant 'a' has no milestones", 6, True),
    # names: required, unique; keys: known
    (_v("  - id: t1_geo\n", "  - when: t2_lab\n  - name: b\n"), "missing 'name'", 5, True),
    (_v("  - id: t1_geo\n", "  - name: b\n    when: t2_lab\n  - name: b\n"), "duplicate variant 'b'", 7, False),
    (_v("  - id: t1_geo\n", "  - name: b\n    colour: red\n"), "unknown key 'colour'", 6, False),
    ("```yaml\nmilestones:\n  - id: t1_geo\nvariants:\n```\n", "no variants listed", 4, False),
    (_v("  - id: t1_geo\n", "  - name: a, b\n"), "contains ','", 5, True),
    ("```yaml\nmilestones:\n  - id: t1_geo\nvariants:\n  - name: b\nmilestones:\n```\n", "expected '- name: ...'", 6, False),
])
def test_variant_errors_name_file_and_line(text, message, line, is_item):
    with pytest.raises(PlaybookError, match=message) as e:
        parse_playbook(text, Path("bad.md"))
    prefix = f"bad.md, item at line {line}:" if is_item else f"bad.md, line {line}:"
    assert str(e.value).startswith(prefix)


def test_optional_steps_are_never_out_of_order():
    # a play or choice is graded by its target, not its place in the line: early
    # optional steps are not OUT OF ORDER, and they never make a required step so
    r = _by_id(evaluate(PBV, {"t1_geo": 160.0, "bomber_pack": 100.0, "t2_lab": 470.0}, {}, variant=PBV.variants[1]))
    assert r["bomber_pack"].ahead_of == ()
    late = _by_id(evaluate(PB, {"t1_geo": 160.0, "commander_selfd": 200.0, "t2_mex": 150.0}, {}))
    assert late["t2_mex"].ahead_of == ("t1_geo",)                  # required steps still are
    assert late["commander_selfd"].ahead_of == ()


def test_indented_block_recognises_variants():
    text = "```yaml\n  milestones:\n    - id: t1_geo\n  variants:\n    - name: d\n```\n"
    assert [v.name for v in parse_playbook(text, Path("v.md")).variants] == ["d"]


def test_fixture_playbook_holds_the_widget_keys() -> None:
    path = REPO / "tests" / "fixtures" / "playbooks" / "example-map" / "geo.md"
    pb = parse_playbook(path.read_text(encoding="utf-8"), path)
    assert pb.map_name == "Example Map"
    assert pb.spots == ((1200.0, 3400.0), (6800.0, 4100.0))
    assert [r.at for r in pb.reminders] == ["5:00", "9:00"]
    assert set(pb.build.openings) == {"veh", "bots"} and not pb.build.plain
    assert pb.build.openings["bots"]["cor"][0].unit == "cormex"


# -- levers --------------------------------------------------------------------

LEVERS = """```yaml
milestones:
  - id: t1_geo
variants:
  - name: eco
levers:
  - constraint: build_power
    do: Construction Turret 7 by 7:15, all on assist of the T2 plant
  - constraint: idle_army
    do: "Rally the army to the front lane"
```
"""


def test_parse_levers():
    pb = parse_playbook(LEVERS, Path("l.md"))
    assert [(l.constraint, l.do) for l in pb.levers] == [
        ("build_power", "Construction Turret 7 by 7:15, all on assist of the T2 plant"),
        ("idle_army", "Rally the army to the front lane"),
    ]
    assert parse_playbook("```yaml\nmilestones:\n  - id: t1_geo\n```\n", Path("l.md")).levers == ()
    no_variants = "```yaml\nmilestones:\n  - id: t1_geo\nlevers:\n  - constraint: metal_income\n    do: more mexes\n```\n"
    assert parse_playbook(no_variants, Path("l.md")).levers[0].constraint == "metal_income"


def test_lever_with_unknown_constraint_names_file_and_line():
    text = LEVERS.replace("constraint: build_power", "constraint: army_size", 1)
    with pytest.raises(PlaybookError, match="not one of") as e:
        parse_playbook(text, Path("l.md"))
    assert "l.md, item at line 7" in str(e.value) and "army_size" in str(e.value)


def test_lever_needs_constraint_and_do_and_known_keys():
    for text, msg in [
        (LEVERS.replace("    do: Construction Turret 7 by 7:15, all on assist of the T2 plant\n", ""), "missing 'do'"),
        (LEVERS.replace("constraint: idle_army", "do: x\n    foo: idle_army", 1).replace("    do: \"Rally", "    z: \"Rally"), "unknown key"),
        ("```yaml\nmilestones:\n  - id: t1_geo\nlevers:\n```\n", "no levers listed"),
        ("```yaml\nmilestones:\n  - id: t1_geo\nlevers:\n  - do: x\n```\n", "missing 'constraint'"),
    ]:
        with pytest.raises(PlaybookError, match=msg):
            parse_playbook(text, Path("l.md"))


def test_fixture_geo_playbook_has_levers():
    pb = load_playbook(FIXTURE_PLAYBOOKS, "Example Map", "geo")
    assert {l.constraint for l in pb.levers} == {"build_power", "metal_income"}
