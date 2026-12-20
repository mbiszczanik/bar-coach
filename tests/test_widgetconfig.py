from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from barcoach.cli import main
from barcoach.playbook import PlaybookError, parse_playbook

REPO = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures" / "playbooks" / "example-map"
MILESTONES = "milestones:\n  - id: t2_lab\n"


def md(extra: str) -> str:
    return f"```yaml\n{extra}{MILESTONES}```\n"


def write(root: Path, folder: str, spot: str, extra: str) -> None:
    f = root / "playbooks" / folder / f"{spot}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(md(extra), encoding="utf-8")


def export(root: Path, *args: str) -> int:
    return main(["widget", "--root", str(root), *args])


def fixtures_root(tmp_path: Path) -> Path:
    # The fixtures' map is "Example Map v1.0", the harness's map: its folder is the slug of that name.
    shutil.copytree(FIXTURES, tmp_path / "playbooks" / "example-map-v1-0")
    return tmp_path


def test_generates_config_from_playbooks(tmp_path: Path, capsys) -> None:
    root = fixtures_root(tmp_path)
    assert export(root) == 0
    out = root / "build" / "barcoach_checklist.lua"
    assert capsys.readouterr().out.strip() == str(out)
    cfg = out.read_text(encoding="utf-8")
    assert 'position = "front"' in cfg
    assert '["Example Map v1.0"] = {\n\t\t\t{ x = 1200, z = 3400, list = "front" },' in cfg
    assert "showSeconds = 12" in cfg and "energyWarning = true" in cfg and "showBuild = 4" in cfg
    assert "veh = {\n\t\t\t\t\tarm = {" in cfg and "bots = {" in cfg      # geo: two openings
    assert "build = {\n\t\t\t\tarm = {\n\t\t\t\t\t{ unit = " in cfg      # front: plain faction blocks
    assert sorted(p.name for p in out.parent.iterdir()) == [out.name]     # no temporary file left


@pytest.mark.skipif(not shutil.which("luajit"), reason="luajit not installed")
def test_generated_config_runs_in_the_widget_harness(tmp_path: Path) -> None:
    root = fixtures_root(tmp_path)
    out = tmp_path / "cfg.lua"
    assert export(root, "--out", str(out)) == 0
    r = subprocess.run(["luajit", str(REPO / "tests" / "lua" / "checklist_widget_test.lua"),
                        str(REPO / "widgets" / "barcoach_checklist.lua"), str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_shared_spot_names_escaping_and_map_filter(tmp_path: Path) -> None:
    spot = "spots:\n  - x: 1\n    z: 2\n"
    write(tmp_path, "a-map", "geo", "map: A Map\n" + spot)
    write(tmp_path, "b-map", "geo", "map: B Map\n" + spot)
    write(tmp_path, "b-map", "front", "reminders:\n  - at: 1:00\n    text: 'say \"go\" \\ now'\n")
    write(tmp_path, "b-map", "prose-only", "")
    out = tmp_path / "c.lua"
    assert export(tmp_path, "--out", str(out)) == 0
    cfg = out.read_text(encoding="utf-8")
    assert '["a-map-geo"] = {' in cfg and '["b-map-geo"] = {' in cfg and "prose-only" not in cfg
    assert 'text = "say \\"go\\" \\\\ now"' in cfg
    assert export(tmp_path, "--map", "B Map", "--out", str(out)) == 0
    cfg = out.read_text(encoding="utf-8")
    assert '["geo"] = {' in cfg and "A Map" not in cfg


@pytest.mark.parametrize("extra", ["", "map: A Map\n"])
def test_nothing_to_write_exits_6(tmp_path: Path, extra: str, capsys) -> None:
    write(tmp_path, "a-map", "geo", extra)
    assert export(tmp_path) == 6
    assert "no playbook" in capsys.readouterr().err
    assert not (tmp_path / "build").exists()


@pytest.mark.parametrize("extra, message", [
    ("spots:\n  - x: 1\n    z: 2\n", "needs 'map:'"),
    ("map: Other\nspots:\n  - x: 1\n    z: 2\n", "does not belong"),
    ("build:\n  arm:\n    - unit: cormex\n      count: 1\n      by: 1:00\n", "line 4"),
])
def test_bad_playbook_exits_7_and_keeps_the_old_file(tmp_path: Path, extra: str, message: str, capsys) -> None:
    write(tmp_path, "a-map", "geo", extra)
    out = tmp_path / "c.lua"
    out.write_text("old", encoding="utf-8")
    assert export(tmp_path, "--out", str(out)) == 7
    assert message in capsys.readouterr().err
    assert out.read_text(encoding="utf-8") == "old"


STEP = "build:\n  arm:\n    - unit: armmex\n      count: 1\n      by: 1:00\n"


@pytest.mark.parametrize("extra, message", [
    ("spots:\n  - x: 1\n    z: 2\n    name: a\n", "unknown key 'name'"),
    ("spots:\n  - x: -1\n    z: 2\n", "x must be"),
    ("spots:\n  - x: nan\n    z: 2\n", "x must be"),
    ("spots:\n  - x: 1\n", "missing 'z'"),
    ("reminders:\n  - at: 1:75\n    text: a\n", "at must be m:ss"),
    ("reminders:\n  - at: 1:00\n    text: ''\n", "text is empty"),
    ("reminders:\n", "no entries"),
    (STEP.replace("count: 1", "count: 0"), "count must be"),
    (STEP.replace("count: 1", "count: 1.5"), "count must be"),
    (STEP.replace("by: 1:00", "by: soon"), "by must be m:ss"),
    (STEP.replace("armmex", "cormex"), "does not start with 'arm'"),
    (STEP.replace("  arm:", "  hover:"), "unknown key 'hover'"),
    (STEP + "  veh:\n    arm:\n      - unit: armmex\n        count: 1\n        by: 1:00\n", "mixes"),
    (STEP + STEP, "duplicate key 'build'"),
    ("build:\n  veh:\n    hover:\n      - unit: armmex\n", "unknown key 'hover'"),
    ("map:\n", "map is empty"),
])
def test_parser_rejects(extra: str, message: str) -> None:
    with pytest.raises(PlaybookError, match="line") as e:
        parse_playbook(md(extra), Path("bad.md"))
    assert message in str(e.value)


def test_new_keys_may_follow_the_milestones() -> None:
    pb = parse_playbook(f"```yaml\n{MILESTONES}variants:\n  - name: d\nreminders:\n- at: 1:00\n  text: a\n```\n",
                        Path("g.md"))
    assert pb.reminders == (("1:00", "a"),) and [v.name for v in pb.variants] == ["d"] and len(pb.items) == 1
