from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

WIDGETS = Path(__file__).resolve().parents[1] / "widgets"


def test_widget_is_display_only() -> None:
    lua = (WIDGETS / "barcoach_checklist.lua").read_text(encoding="utf-8")
    assert "function widget:GetInfo()" in lua
    # A widget that gives orders is blocked where lobbies disable unit control.
    assert "GiveOrder" not in lua
    assert "control = true" not in lua


def test_example_config_reminders() -> None:
    cfg = (WIDGETS / "barcoach_checklist.config.example.lua").read_text(encoding="utf-8")
    position = re.search(r'position = "(\w+)"', cfg)
    assert position and f"{position.group(1)} = {{" in cfg, "position must name a list"
    lists = re.findall(r"\n\t\t\w+ = \{\n(.*?)\n\t\t\},", cfg, re.S)
    assert lists
    for body in lists:
        times = re.findall(r'at = "([^"]*)"', body)
        assert 1 <= len(times) <= 3
        assert all(re.fullmatch(r"\d{1,2}:\d{2}", t) for t in times)


def test_reminder_and_energy_warning_use_separate_lines() -> None:
    lua = (WIDGETS / "barcoach_checklist.lua").read_text(encoding="utf-8")
    # One shared banner let the energy warning overwrite a reminder before it was drawn.
    assert 'show("reminder",' in lua and 'show("warning",' in lua
    assert re.search(r"banners = \{ reminder = \{ y = [\d.]+ \}, warning = \{ y = [\d.]+ \} \}", lua)


def test_widget_avoids_handler_calls_user_widgets_lack() -> None:
    lua = (WIDGETS / "barcoach_checklist.lua").read_text(encoding="utf-8")
    # BAR logs "widgetHandler.<name> is not available to user widgets" for these.
    for call in ("RemoveWidget(", "DisableWidget(", "EnableWidget("):
        assert f"widgetHandler:{call}" not in lua and f"widgetHandler.{call}" not in lua


def test_reminders_due_together_are_joined() -> None:
    lua = (WIDGETS / "barcoach_checklist.lua").read_text(encoding="utf-8")
    # Two reminders at the same time used to replace each other; the later one now appends.
    assert re.search(r'if kind == "reminder" and b\.text and now < b\.untilS then\n\t\ttext = b\.text \.\. ', lua)


def test_example_spots_name_existing_lists() -> None:
    cfg = (WIDGETS / "barcoach_checklist.config.example.lua").read_text(encoding="utf-8")
    spot_lists = re.findall(r'\{ x = \d+, z = \d+, list = "(\w+)" \}', cfg)
    assert spot_lists
    for name in spot_lists:
        assert f"\n\t\t{name} = {{" in cfg, f"spot list {name} is not defined"


@pytest.mark.skipif(not shutil.which("luajit"), reason="luajit not installed")
def test_widget_runs_against_stubbed_game() -> None:
    # Runs the widget code itself: spot choice, fallbacks, "where" and the manual switch.
    script = Path(__file__).parent / "lua" / "checklist_widget_test.lua"
    r = subprocess.run(["luajit", str(script), str(WIDGETS / "barcoach_checklist.lua"),
                        str(WIDGETS / "barcoach_checklist.config.example.lua")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_example_config_build_order() -> None:
    cfg = (WIDGETS / "barcoach_checklist.config.example.lua").read_text(encoding="utf-8")
    block = re.search(r"\n\t\t\tbuild = \{\n\t\t\t\tarm = \{\n(.*?)\n\t\t\t\t\},", cfg, re.S)
    assert block, "the example front list needs a build.arm block"
    steps = re.findall(r'\{ unit = "(\w+)", count = (\d+), by = "([^"]*)" \}', block.group(1))
    assert len(steps) >= 2
    for unit, count, by in steps:
        assert re.fullmatch(r"(arm|cor|leg)\w+", unit) and int(count) >= 1
        assert re.fullmatch(r"\d{1,2}:\d{2}", by)
