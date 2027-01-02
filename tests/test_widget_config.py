from __future__ import annotations

from pathlib import Path

import pytest

from barcoach import cli
from barcoach.playbook import PlaybookError, parse_playbook
from barcoach.widget import WidgetError, build_config, collect, lua_str, write_atomic

FIXTURES = Path(__file__).parent / "fixtures" / "playbooks"


def playbook(extra: str, milestones: str = "milestones:\n  - id: t1_geo\n") -> str:
    return f"# Test\n\n```yaml\n{extra}{milestones}```\n"


def write(root: Path, map_slug: str, spot: str, text: str) -> Path:
    path = root / "playbooks" / map_slug / f"{spot}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


SPOTS = "map: Map One\nspots:\n  - x: 10\n    z: 20\n"
REMINDER = 'reminders:\n  - at: "5:00"\n    text: Bank metal\n'
BUILD = 'build:\n  arm:\n    - unit: armmex\n      count: 2\n      by: "0:40"\n'


def test_fixture_generates_variants_and_spots() -> None:
    entries = collect(FIXTURES)
    text = build_config(entries)
    assert 'position = "geo"' in text
    assert '["Example Map"] = {' in text
    assert '{ x = 1200, z = 3400, list = "geo" },' in text
    assert 'veh = {' in text and 'bots = {' in text
    assert '{ unit = "cormex", count = 2, by = "0:45" },' in text
    assert "showSeconds = 12," in text and "energyWarning = true," in text and "showBuild = 4," in text


def test_plain_build_format(tmp_path: Path) -> None:
    write(tmp_path, "map-one", "geo", playbook(SPOTS + REMINDER + BUILD))
    text = build_config(collect(tmp_path / "playbooks"))
    assert 'build = {\n\t\t\t\tarm = {\n\t\t\t\t\t{ unit = "armmex", count = 2, by = "0:40" },' in text
    assert "veh" not in text


def test_reminder_faction_is_written_only_when_set(tmp_path: Path) -> None:
    write(tmp_path, "map-one", "geo", playbook(REMINDER + '  - at: "6:00"\n    text: Two\n    faction: cor\n'))
    text = build_config(collect(tmp_path / "playbooks"))
    assert '{ at = "5:00", text = "Bank metal" },' in text
    assert '{ at = "6:00", text = "Two", faction = "cor" },' in text


def test_alternative_to_names_the_exported_list(tmp_path: Path) -> None:
    alt = "alternative_to: tech\n"
    write(tmp_path, "map-one", "tech", playbook(BUILD))
    write(tmp_path, "map-one", "tech_fast", playbook(alt + BUILD))
    text = build_config(collect(tmp_path / "playbooks"))
    assert text.count("alternativeTo") == 1
    assert '["tech_fast"] = {\n\t\t\talternativeTo = "tech",' in text
    write(tmp_path, "map-two", "tech", playbook(BUILD))
    assert 'alternativeTo = "map-one-tech",' in build_config(collect(tmp_path / "playbooks"))


@pytest.mark.parametrize("base, alt", [
    (None, "alternative_to: tech\n" + BUILD),                         # no such playbook
    (REMINDER, "alternative_to: tech\n" + BUILD),                     # the other one has no build
    (BUILD, "alternative_to: tech\n" + REMINDER),                     # this one has no build
    (BUILD, "alternative_to: tech_fast\n" + BUILD),                   # itself
    ("alternative_to: tech_fast\n" + BUILD, "alternative_to: tech\n" + BUILD),
])
def test_unusable_alternative_is_refused(tmp_path: Path, base: str | None, alt: str) -> None:
    if base:
        write(tmp_path, "map-one", "tech", playbook(base))
    write(tmp_path, "map-one", "tech_fast", playbook(alt))
    with pytest.raises(WidgetError, match="alternative_to"):
        collect(tmp_path / "playbooks")


def test_empty_alternative_to_is_malformed(tmp_path: Path) -> None:
    write(tmp_path, "map-one", "tech", playbook("alternative_to:\n" + BUILD))
    with pytest.raises(PlaybookError, match="alternative_to needs"):
        collect(tmp_path / "playbooks")


def test_spots_only_playbook_gets_an_empty_list(tmp_path: Path) -> None:
    write(tmp_path, "map-one", "geo", playbook(SPOTS))
    text = build_config(collect(tmp_path / "playbooks"))
    assert '["geo"] = {\n\t\t},' in text
    assert 'list = "geo"' in text


def test_position_is_the_first_list_in_order(tmp_path: Path) -> None:
    write(tmp_path, "map-one", "tech", playbook(REMINDER))
    write(tmp_path, "map-one", "front", playbook(REMINDER))
    text = build_config(collect(tmp_path / "playbooks"))
    assert 'position = "front"' in text and "spots = {}," in text


def test_shared_spot_slug_is_prefixed_with_the_map(tmp_path: Path) -> None:
    write(tmp_path, "map-one", "geo", playbook(REMINDER))
    write(tmp_path, "map-two", "geo", playbook(REMINDER))
    write(tmp_path, "map-two", "front", playbook(REMINDER))
    text = build_config(collect(tmp_path / "playbooks"))
    assert '["map-one-geo"] = {' in text and '["map-two-geo"] = {' in text and '["front"] = {' in text
    only = build_config(collect(tmp_path / "playbooks", "map-two"))
    assert '["geo"] = {' in only and "map-one" not in only


def test_map_filter_takes_name_or_slug(tmp_path: Path) -> None:
    write(tmp_path, "map-one", "geo", playbook(SPOTS + REMINDER))
    write(tmp_path, "map-two", "geo", playbook(REMINDER))
    for arg in ("Map One", "map-one"):
        entries = collect(tmp_path / "playbooks", arg)
        assert [e.map_slug for e in entries] == ["map-one"]
    assert collect(tmp_path / "playbooks", "Other") == []


def test_lua_strings_are_escaped(tmp_path: Path) -> None:
    assert lua_str('a"b\\c\nd\x01') == '"a\\"b\\\\c\\nd\\001"'
    nasty = 'reminders:\n  - at: "1:00"\n    text: \'x"]]} -- y\\z\'\n'
    write(tmp_path, "map-one", "geo", playbook(nasty))
    text = build_config(collect(tmp_path / "playbooks"))
    assert r'text = "x\"]]} -- y\\z"' in text


def test_spots_need_the_map_key_matching_the_folder(tmp_path: Path) -> None:
    write(tmp_path, "map-one", "geo", playbook("spots:\n  - x: 1\n    z: 2\n"))
    with pytest.raises(WidgetError, match="map:"):
        collect(tmp_path / "playbooks")
    write(tmp_path, "map-one", "geo", playbook("map: Other Map\nspots:\n  - x: 1\n    z: 2\n"))
    with pytest.raises(WidgetError, match="does not match the folder"):
        collect(tmp_path / "playbooks")


def test_write_atomic_replaces_whole_file_and_keeps_old_on_failure(tmp_path: Path, monkeypatch) -> None:
    out = tmp_path / "sub" / "cfg.lua"
    write_atomic(out, "one")
    write_atomic(out, "two")
    assert out.read_text() == "two" and [p.name for p in out.parent.iterdir()] == ["cfg.lua"]

    def boom(src, dst):
        raise OSError("no")

    monkeypatch.setattr("barcoach.widget.os.replace", boom)
    with pytest.raises(OSError):
        write_atomic(out, "three")
    assert out.read_text() == "two" and [p.name for p in out.parent.iterdir()] == ["cfg.lua"]


# --- parser rejections -----------------------------------------------------------------------

def bad(extra: str) -> str:
    with pytest.raises(PlaybookError) as e:
        parse_playbook(playbook(extra), Path("p.md"))
    return str(e.value)


@pytest.mark.parametrize("extra, n", [
    ("spots:\n  - x: 1\n    y: 2\n", 3),
    ("reminders:\n  - at: \"1:00\"\n    when: 2\n", 3),
    ("build:\n  arm:\n    - unit: armmex\n      qty: 2\n", 4),
    ("build:\n  air:\n    arm:\n", 2),
    ("foo:\n", 1),
    ("build:\n  veh:\n    air:\n", 3),
    ("build:\n  veh:\n    arm:\n      - unit: armmex\n        count: 1\n        by: \"0:40\"\n  arm:\n", 7),
    ("build:\n  arm:\n    - unit: armmex\n      count: 1\n      by: \"0:40\"\n  veh:\n", 6),
    ("build:\n  arm:\n    - unit: cormex\n      count: 1\n      by: \"0:40\"\n", 3),
    ("build:\n  arm:\n    - unit: armmex\n      count: 0\n      by: \"0:40\"\n", 3),
    ("build:\n  arm:\n    - unit: armmex\n      count: 1.5\n      by: \"0:40\"\n", 3),
    ("build:\n  arm:\n    - unit: armmex\n      count: 2\n      by: \"0:60\"\n", 3),
    ("build:\n  arm:\n    - unit: armmex\n      count: 2\n      by: \"40\"\n", 3),
    ("build:\n  arm:\n    - unit: armmex\n      count: 2\n", 3),
    ("build:\n  veh:\n", 2),
    ("build:\n  veh:\n    arm:\n", 3),
    ("build:\n  arm:\n", 2),
    ("build:\n  arm:\n    - unit: armmex\n      count: \u0662\n      by: \"0:40\"\n", 3),
    ("build:\n  arm:\n    - unit: armmex\n      count: 2\n      by: \"\u0660:40\"\n", 3),
    ("map: X\nmap: Y\n", 2),
    ("spots:\n  - x: -1\n    z: 2\n", 2),
    ("spots:\n  - x: nan\n    z: 2\n", 2),
    ("spots:\n  - x: inf\n    z: 2\n", 2),
    ("spots:\n  - x: abc\n    z: 2\n", 2),
    ("spots:\n  - x: 1\n", 2),
    ("reminders:\n  - at: \"1:00\"\n    text: \"\"\n", 2),
    ("reminders:\n  - at: \"1:00\"\n", 2),
    ("reminders:\n  - at: \"1:75\"\n    text: x\n", 2),
    ("reminders:\n  - at: \"1:00\"\n    text: x\n    faction: armada\n", 2),
    ("reminders:\n  - at: \"1:00\"\n    text: x\n    faction:\n", 2),
])
def test_rejections_name_file_and_line(extra: str, n: int) -> None:
    # n: the 1-based line of `extra` that is at fault; the yaml block starts on line 4 of the file
    assert bad(extra).startswith(f"p.md, line {n + 3}: ")


def test_mixing_message() -> None:
    msg = bad("build:\n  veh:\n    arm:\n      - unit: armmex\n        count: 1\n        by: \"0:40\"\n  arm:\n")
    assert "mixes" in msg


def test_new_keys_are_optional_and_milestones_required() -> None:
    pb = parse_playbook(playbook(""), Path("p.md"))
    assert pb.map_name is None and not pb.spots and not pb.reminders and pb.build is None
    with pytest.raises(PlaybookError, match="no milestones"):
        parse_playbook("```yaml\nmap: X\n```\n", Path("p.md"))


# --- the command -----------------------------------------------------------------------------

def run(tmp_path: Path, *argv: str) -> int:
    return cli.main(["widget", "--root", str(tmp_path), *argv])


def test_command_writes_default_out(tmp_path: Path, capsys) -> None:
    write(tmp_path, "map-one", "geo", playbook(SPOTS + REMINDER + BUILD))
    assert run(tmp_path) == 0
    out = tmp_path / "build" / "barcoach_checklist.lua"
    assert out.read_text(encoding="utf-8").startswith("-- Generated")
    assert capsys.readouterr().out.strip() == str(out)


def test_command_nothing_to_export_exits_6(tmp_path: Path) -> None:
    write(tmp_path, "map-one", "geo", playbook(""))
    assert run(tmp_path) == 6
    assert not (tmp_path / "build").exists()
    assert run(tmp_path / "empty") == 6


@pytest.mark.parametrize("text", [
    playbook("spots:\n  - x: 1\n    z: 2\n"),
    playbook("map: Elsewhere\nspots:\n  - x: 1\n    z: 2\n"),
    playbook('build:\n  arm:\n    - unit: cormex\n      count: 1\n      by: "0:40"\n'),
    playbook('build:\n  arm:\n    - unit: armmex\n      count: 0\n      by: "0:40"\n'),
    playbook('reminders:\n  - at: "1:00"\n    text: x\n    faction: armada\n'),
])
def test_command_failure_writes_no_file_and_keeps_old(tmp_path: Path, text: str) -> None:
    write(tmp_path, "map-one", "geo", text)
    out = tmp_path / "mine.lua"
    out.write_text("old")
    assert run(tmp_path, "--out", str(out)) == 7
    assert out.read_text() == "old"
    assert run(tmp_path) == 7 and not (tmp_path / "build").exists()


def test_command_map_filter(tmp_path: Path) -> None:
    write(tmp_path, "map-one", "geo", playbook(SPOTS + REMINDER))
    write(tmp_path, "map-two", "geo", playbook(REMINDER))
    out = tmp_path / "o.lua"
    assert run(tmp_path, "--map", "Map One", "--out", str(out)) == 0
    assert '["geo"]' in out.read_text() and "map-" not in out.read_text()
    assert run(tmp_path, "--map", "Nowhere", "--out", str(out)) == 6
