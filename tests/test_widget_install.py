"""`widget --install`: the only command that writes into the BAR data folder. Temporary folders only."""

from __future__ import annotations

import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

import pytest

from barcoach import cli, widget
from barcoach.widget import InstallError, check_config, config_changes, install_config, parse_lua_data

EXAMPLE = Path(__file__).resolve().parents[1] / "widgets" / "barcoach_checklist.config.example.lua"

OLD = """return {
	position = "front",
	spots = { ["Map One"] = { { x = 1, z = 2, list = "front" } } },
	showSeconds = 20,
	lists = {
		front = {
			{ at = "5:00", text = "Bank metal" },
			{ at = "9:00", text = "Extractor" },
			build = { arm = { { unit = "armmex", count = 2, by = "0:40" }, { unit = "armwin", count = 3, by = "1:30" } } },
		},
		tech = { { at = "4:00", text = "Converter" } },
	},
}
"""
# One reminder added in the middle and one setting changed: nothing of the old lists is lost.
NEW = OLD.replace("showSeconds = 20", "showSeconds = 12").replace(
    '			{ at = "9:00"', '			{ at = "7:00", text = "New" },\n			{ at = "9:00"')
NO_TECH = NEW.replace('		tech = { { at = "4:00", text = "Converter" } },\n', "")


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))     # for the lock file
    live = tmp_path / "Config" / "barcoach_checklist.lua"
    live.parent.mkdir()
    live.write_bytes(OLD.encode())
    source = tmp_path / "new.lua"
    source.write_bytes(NEW.encode())
    return source, live


def folder(live: Path) -> dict[str, str]:
    return {p.name.removeprefix("barcoach_checklist.lua"): p.read_bytes().decode() for p in live.parent.iterdir()}


def run(source, live, *extra) -> int:
    return cli.main(["widget", "--install", str(source), "--to", str(live), *extra])


def test_normal_run_keeps_backups_and_prints_differences(files, capsys):
    source, live = files
    live.with_name(live.name + ".bak3").write_text("older")
    assert run(source, live) == 0
    assert folder(live) == {"": NEW, ".bak3": "older", ".bak4": OLD, ".bak5": OLD}
    out = capsys.readouterr().out
    assert "~ showSeconds: 20 -> 12" in out
    assert '+ lists.front: { at = "7:00", text = "New" }' in out
    assert out.count("\n") == 3      # two differences and the result


def test_first_install_needs_no_backup(files):
    source, live = files
    live.unlink()
    assert run(source, live) == 0
    assert folder(live) == {"": NEW}


@pytest.mark.parametrize("bad", ["return { lists = { }", "return { a = f() }", "local x = 1\nreturn { }", "", "return 1"])
def test_invalid_source_changes_nothing(files, capsys, bad):
    source, live = files
    source.write_text(bad)
    assert run(source, live, "--accept-changes") == 7
    assert folder(live) == {"": OLD}
    assert "nothing was changed" in capsys.readouterr().err


def test_live_config_that_cannot_be_compared_changes_nothing(files):
    source, live = files
    live.write_text("return dofile('x')")
    assert run(source, live, "--accept-changes") == 7
    assert list(folder(live)) == [""]


def test_leftover_new_file_stops(files, capsys):
    source, live = files
    live.with_name(live.name + ".new").write_text("half")
    assert run(source, live) == 7
    assert folder(live) == {"": OLD, ".new": "half"}
    assert ".new exists" in capsys.readouterr().err


def test_new_file_that_appears_late_leaves_no_backup(files, monkeypatch):
    source, live = files
    # Another program creates a .new after this run has looked for it.
    new = live.with_name(live.name + ".new")
    with pytest.raises(InstallError):
        install_config(source, live, say=lambda _: new.write_text("other run"))
    assert folder(live) == {"": OLD, ".new": "other run"}


def test_missing_live_with_a_backup_stops(files, capsys):
    source, live = files
    live.rename(live.with_name(live.name + ".bak02"))
    assert run(source, live) == 7
    assert folder(live) == {".bak02": OLD}
    assert "barcoach_checklist.lua.bak02" in capsys.readouterr().err


@pytest.mark.parametrize("new, lost", [
    (NO_TECH, "- lists.tech"),
    (NEW.replace("Extractor", "Other"), '- lists.front: { at = "9:00", text = "Extractor" }'),
    (NEW.replace("count = 3", "count = 4"), '- lists.front.build.arm: { by = "1:30", count = 3, unit = "armwin" }'),
    (NEW.replace("x = 1,", "x = 5,"), '- spots["Map One"]: { list = "front", x = 1, z = 2 }'),
])
def test_lost_entries_need_accept_changes(files, capsys, new, lost):
    source, live = files
    source.write_bytes(new.encode())
    assert run(source, live) == 7
    assert folder(live) == {"": OLD}
    assert lost in capsys.readouterr().err
    assert run(source, live, "--accept-changes") == 0
    assert folder(live) == {"": new, ".bak1": OLD, ".bak2": OLD}


def _fail_move(monkeypatch, before):
    """Run `before(n, src, dst)` ahead of the n-th rename."""
    real, calls = widget._move, []

    def move(src, dst):
        calls.append(dst)
        before(len(calls), src, dst)
        real(src, dst)

    monkeypatch.setattr(widget, "_move", move)


def test_target_that_appears_during_the_installation_is_kept(files, monkeypatch, capsys):
    source, live = files
    _fail_move(monkeypatch, lambda n, src, dst: live.write_text("editor") if n == 2 else None)
    assert run(source, live) == 7
    # The rollback may not overwrite the new file either, so it names the backup.
    assert folder(live) == {"": "editor", ".bak1": OLD, ".bak2": OLD, ".new": NEW}
    assert "barcoach_checklist.lua.bak2" in capsys.readouterr().err


def test_failure_between_the_renames_rolls_back(files, monkeypatch, capsys):
    source, live = files

    def before(n, src, dst):
        if n == 2:
            raise OSError("disk trouble")

    _fail_move(monkeypatch, before)
    assert run(source, live) == 7
    assert folder(live) == {"": OLD, ".bak1": OLD, ".new": NEW}
    err = capsys.readouterr().err
    assert "disk trouble" in err and "back in place" in err


def test_failed_rollback_names_the_backup(files, monkeypatch, capsys):
    source, live = files

    def before(n, src, dst):
        if n >= 2:
            raise OSError("disk trouble")

    _fail_move(monkeypatch, before)
    assert run(source, live) == 7
    assert folder(live) == {".bak1": OLD, ".bak2": OLD, ".new": NEW}
    assert "rename it back" in capsys.readouterr().err


def test_interrupt_between_the_renames_rolls_back(files, monkeypatch):
    source, live = files

    def before(n, src, dst):
        if n == 2:
            raise KeyboardInterrupt

    _fail_move(monkeypatch, before)
    assert run(source, live) == 130
    assert folder(live) == {"": OLD, ".bak1": OLD, ".new": NEW}


def test_ctrl_c_during_the_swap_does_not_split_it(files, monkeypatch):
    source, live = files
    real, handler = widget._move, signal.getsignal(signal.SIGINT)

    def move(src, dst):
        real(src, dst)
        signal.raise_signal(signal.SIGINT)      # right after the rename, before it is recorded

    monkeypatch.setattr(widget, "_move", move)
    assert run(source, live) == 0
    assert folder(live) == {"": NEW, ".bak1": OLD, ".bak2": OLD}
    assert signal.getsignal(signal.SIGINT) is handler


def test_staged_file_changed_before_the_swap_does_not_stay_live(files, monkeypatch, capsys):
    source, live = files
    new = live.with_name(live.name + ".new")
    _fail_move(monkeypatch, lambda n, src, dst: new.write_text("broken {") if n == 2 else None)
    assert run(source, live) == 7
    assert folder(live) == {"": OLD, ".bak1": OLD, ".new": "broken {"}
    err = capsys.readouterr().err
    assert "back in place" in err and "barcoach_checklist.lua.new is left over" in err


def test_second_run_during_the_check_is_refused(files, monkeypatch):
    source, live = files
    real, second = widget._move, []

    def move(src, dst):
        real(src, dst)
        if dst == live:
            with pytest.raises(InstallError, match="another installation may be running"):
                install_config(source, live, say=second.append)
            second.append("refused")

    monkeypatch.setattr(widget, "_move", move)
    assert run(source, live) == 0
    assert second == ["refused"]
    assert folder(live) == {"": NEW, ".bak1": OLD, ".bak2": OLD}
    monkeypatch.undo()
    assert run(source, live) == 0       # the lock is free again


@pytest.mark.parametrize("stuck", [False, True])
def test_new_config_that_cannot_be_read_back(files, monkeypatch, capsys, stuck):
    source, live = files
    new, real_move, real_read, swapped = live.with_name(live.name + ".new"), widget._move, Path.read_bytes, []

    def move(src, dst):
        if stuck and src == live and swapped:
            raise PermissionError("still in use")
        real_move(src, dst)
        if src == new:
            swapped.append(1)

    def read(path):
        if swapped and path == live:
            raise PermissionError("sharing violation")
        return real_read(path)

    monkeypatch.setattr(widget, "_move", move)
    monkeypatch.setattr(Path, "read_bytes", read)
    assert run(source, live) == 7
    monkeypatch.undo()
    err = capsys.readouterr().err
    if stuck:
        assert folder(live) == {"": NEW, ".bak1": OLD, ".bak2": OLD}
        assert "not verified" in err and "not installed" not in err and "barcoach_checklist.lua.bak2" in err
    else:
        assert folder(live) == {"": OLD, ".bak1": OLD, ".new": NEW}
        assert "not installed" in err and "back in place" in err and "barcoach_checklist.lua.new is left over" in err


def test_save_into_the_staged_file_before_its_check_is_kept(files, monkeypatch, capsys):
    source, live = files
    new, real_read = live.with_name(live.name + ".new"), Path.read_bytes

    def read(path):
        if path == new:
            new.write_text("editor")
        return real_read(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    assert run(source, live) == 7
    monkeypatch.undo()
    assert folder(live) == {"": OLD, ".new": "editor"}
    assert "barcoach_checklist.lua.new" in capsys.readouterr().err


@pytest.mark.parametrize("nth, left", [(1, {".new": "editor"}), (2, {".new": NEW, ".bak1": "editor"})])
def test_failed_write_deletes_nothing(files, monkeypatch, capsys, nth, left):
    source, live = files
    calls = []

    def full(fd):
        calls.append(fd)
        if len(calls) == nth:
            live.with_name(live.name + list(left)[-1]).write_text("editor")
            raise OSError("disk full")

    monkeypatch.setattr(widget.os, "fsync", full)
    assert run(source, live) == 7
    assert folder(live) == {"": OLD, **left}
    err = capsys.readouterr().err
    assert "barcoach_checklist.lua.new is left over" in err
    assert ("do not restore it" in err) == (nth == 2)


def test_late_save_of_the_old_config_is_not_lost(files, monkeypatch, capsys):
    source, live = files
    # An editor saves right before the live config is renamed away.
    _fail_move(monkeypatch, lambda n, src, dst: live.write_text("edited") if n == 1 else None)
    assert run(source, live) == 7
    assert folder(live) == {"": "edited", ".bak1": OLD, ".new": NEW}
    assert "another program" in capsys.readouterr().err


def test_save_into_the_backup_after_the_swap_is_reported(files, monkeypatch, capsys):
    source, live = files
    _fail_move(monkeypatch, lambda n, src, dst: live.with_name(live.name + ".bak2").write_text("late") if n == 2 else None)
    assert run(source, live) == 7
    assert folder(live) == {"": "late", ".bak1": OLD, ".new": NEW}
    out, err = capsys.readouterr()
    assert "another program saved the old config" in err and "installed" not in out


def test_file_another_program_puts_at_the_live_name_stays(files, monkeypatch, capsys):
    source, live = files
    real = widget._move

    def move(src, dst):
        real(src, dst)
        if src.suffix == ".new":        # an editor that saves by replacing the file
            saved = live.with_name("editor.tmp")
            saved.write_text("editor")
            saved.replace(live)

    monkeypatch.setattr(widget, "_move", move)
    assert run(source, live) == 7
    assert folder(live) == {"": "editor", ".bak1": OLD, ".bak2": OLD}
    err = capsys.readouterr().err
    assert "not verified" in err and "the old config is in" in err and "rename it back" not in err


@pytest.mark.parametrize("name", ["barcoach_checklist.lua.", "barcoach_checklist.lua ", "other.lua"])
def test_another_name_for_the_live_config_is_refused(files, capsys, name):
    source, live = files
    live.rename(live.with_name(live.name + ".bak2"))        # an interrupted installation
    assert run(source, str(live.parent / name)) == 7
    assert folder(live) == {".bak2": OLD}
    assert "the file name must be" in capsys.readouterr().err


def test_old_config_returns_when_the_new_one_vanishes(files, monkeypatch, capsys):
    source, live = files
    real = widget._move

    def move(src, dst):
        real(src, dst)
        if src.suffix == ".new":
            live.rename(live.with_name("elsewhere"))

    monkeypatch.setattr(widget, "_move", move)
    assert run(source, live) == 7
    assert folder(live) == {"": OLD, ".bak1": OLD, "elsewhere": NEW}
    err = capsys.readouterr().err
    assert "not installed" in err and "back in place" in err


@pytest.mark.parametrize("old, new, where", [
    ('{ at = "7:00", text = "New" }', "false", "lists.front[2] must be a table"),
    ('at = "7:00"', "at = { 7 }", "lists.front[2].at"),
    ('text = "New"', "text = true", "lists.front[2].text"),
    ("showSeconds = 12", "showSeconds = true", "showSeconds must be a number"),
    ("tech = { {", "extra = 5, tech = { {", "lists.extra must be a table"),
    ('by = "1:30"', "by = 90", "lists.front.build.arm[2].by"),
    ("count = 3", "count = 0", "lists.front.build.arm[2].count"),
    ("build = { arm", "build = { veh = {}, arm", "lists.front.build must be either factions or the openings"),
    ("x = 1,", "", 'spots["Map One"][1]'),
])
def test_config_the_widget_cannot_use_is_refused(files, capsys, old, new, where):
    source, live = files
    assert NEW.count(old) == 1
    source.write_bytes(NEW.replace(old, new).encode())
    assert run(source, live, "--accept-changes") == 7
    assert folder(live) == {"": OLD}
    assert where in capsys.readouterr().err


def test_valid_configs_pass_the_check():
    check_config(parse_lua_data(EXAMPLE.read_bytes()))
    check_config(parse_lua_data(b"return {}"))
    steps = b'{ arm = { { unit = "armmex", count = 2, by = "0:40" } } }'
    check_config(parse_lua_data(b"return { lists = { a = { build = { veh = " + steps + b", bots = " + steps + b" } } } }"))
    with pytest.raises(ValueError, match=r"lists.a.build.veh.arm\[1\]"):
        check_config(parse_lua_data(b"return { lists = { a = { build = { veh = { arm = { 1 } } } } } }"))


def test_move_and_create_never_overwrite(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("a")
    b.write_text("b")
    with pytest.raises(FileExistsError):
        widget._move(a, b)
    with pytest.raises(FileExistsError):
        widget._create(b, b"x")
    assert (a.read_text(), b.read_text()) == ("a", "b")


@pytest.mark.parametrize("argv", [
    ["--install", "a"], ["--to", "b"], ["--accept-changes"],
    ["--install", "a", "--to", "b", "--out", "c"], ["--install", "a", "--to", "b", "--map", "c"],
])
def test_options_that_do_not_fit_exit_2(argv):
    assert cli.main(["widget", *argv]) == 2


def test_missing_folder_is_not_created(files, tmp_path):
    source, _ = files
    with pytest.raises(InstallError):
        install_config(source, tmp_path / "nowhere" / "x.lua")
    assert not (tmp_path / "nowhere").exists()


# --- the reader of Lua data ------------------------------------------------------------------

def test_reads_the_example_config():
    t = parse_lua_data(EXAMPLE.read_bytes())
    assert t[b"position"] == b"front" and t[b"energyWarning"] is True
    assert t[b"lists"][b"front"][1] == {b"at": b"5:00", b"text": b"Keep 400 metal banked; at most 4 constructors"}


VALID = {
    r"""return { "a\"b\\c\065\n", 'x', [[long]], [==[a]]b]==] };""": {1: b'a"b\\cA\n', 2: b"x", 3: b"long", 4: b"a]]b"},
    "--[[ block\n]] return { a = -1.5, [2] = 0x10; b = 1e2, -- end\n}": {b"a": -1.5, 2: 16, b"b": 100},
    "--[==[ x ]] y ]==]\nreturn{}": {},
    "-- cr\rreturn { [[\r\na\r\nb]] } -- crlf\r\n": {1: b"a\nb"},
}
INVALID = ["return { 1 2 }", "return { end = 1 }", "return { a = 1, a = 2 }", "return { \"a\nb\" }", "return { 1a }",
           "return { , }", "return { } x", "return { \"\\400\" }", "return { a = nil }", "\ufeffreturn { }",
           "return { 'a }", "return { [true] = 1 }", "--[[ open\nreturn { }", "return " + "{" * 300 + "}" * 300,
           "return {} -- c\runexpected", "return { [[a [[ b]] }", "--[[ a [[ b ]] return {}", "return { \"\0\" }",
           "return { [{}] = 1 }", "return { \"\\q\" }", "return { 1e999 }", "return { \"a\\999\" }"]


@pytest.mark.parametrize("text", VALID)
def test_lua_data_accepted(text):
    assert parse_lua_data(text.encode()) == VALID[text]


@pytest.mark.parametrize("text", INVALID)
def test_lua_data_rejected(text):
    with pytest.raises(ValueError):
        parse_lua_data(text.encode())


def _many(n: int) -> str:
    """`n` names and values, each a constant of its own for the Lua compiler."""
    return "return {" + ",".join(f"{i}.5" for i in range(n - 2)) + "}"      # 2: return and the table


def test_nesting_that_exceeds_the_registers_of_lua_5_1_is_rejected():
    def nested(tables, before):
        return ("return " + ("{" + "0," * before) * tables + "0" + "}" * tables).encode()

    assert parse_lua_data(nested(3, 49))
    with pytest.raises(ValueError, match="nested too deeply"):
        parse_lua_data(nested(6, 49))


def test_config_too_large_for_lua_is_rejected():
    assert len(parse_lua_data(_many(widget._MAX_VALUES).encode())) == widget._MAX_VALUES - 2
    with pytest.raises(ValueError, match="too many"):
        parse_lua_data(_many(widget._MAX_VALUES + 1).encode())


@pytest.mark.skipif(not shutil.which("luajit"), reason="luajit not installed")
def test_everything_accepted_is_valid_lua(tmp_path):
    for i, text in enumerate([*VALID, OLD, NEW, EXAMPLE.read_text(encoding="utf-8"), _many(widget._MAX_VALUES),
                              "return {" + ",".join(f"{{'{i}'}}" for i in range(widget._MAX_VALUES // 2 - 1)) + "}"]):
        f = tmp_path / f"{i}.lua"
        f.write_bytes(text.encode())
        r = subprocess.run(["luajit", "-", str(f)], input="assert(loadfile(arg[1]))", capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_addition_among_repeated_entries_loses_nothing():
    a, b = parse_lua_data(b"return { 1, 1, 1 }"), parse_lua_data(b"return { 1, 2, 1, 1 }")
    assert config_changes(a, b) == (["+ : 2"], [])
    assert config_changes(b, a)[1]


def test_changes_tell_types_apart():
    def both(a, b):
        return config_changes(parse_lua_data(a), parse_lua_data(b))[0]

    assert both(b"return { a = 1 }", b"return { a = true }") == ["~ a: 1 -> true"]
    assert both(b"return { a = '1' }", b"return { a = 1 }") == ['~ a: "1" -> 1']
    assert both(b"return { { 1 }, { 1 } }", b"return { { 1 } }") == ["- : { 1 }"]
    assert both(b"return { [5] = 1 }", b"return { 1 }") == ["- [5]: 1", "+ : 1"]
    assert both(b"return { a = { { [2] = 1 } } }", b"return { a = { { 1 } } }") == ["- a: { [2] = 1 }", "+ a: { 1 }"]
    # A key that spells out other fields is not those fields.
    assert both(b"return { { at = '1:00', text = 'x' } }", b"return { { ['at = \"1:00\", text'] = 'x' } }") == [
        '- : { at = "1:00", text = "x" }', r'+ : { ["at = \"1:00\", text"] = "x" }']
    assert both(b"return { a = {} }", b"return { a = 1 }") == ["~ a: {  } -> 1"]
