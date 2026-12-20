# In-game build order panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. This file is deleted in the PR's last commit.

**Goal:** The checklist widget shows the player's build order for the active list and ticks steps by itself; `buildorder --lua` drafts that build order.

**Architecture:** Python: one pure renderer `render_lua(bo)` next to `render_text`/`to_json` in `barcoach/buildorder.py`, wired to a `--lua` flag. Lua: build-order state (counters, faction, steps, current step, sound) added to `widgets/barcoach_checklist.lua` as local functions driven by `UnitCreated`/`UnitGiven`/`GameFrame`, drawn by a panel function called from `DrawScreen`.

**Tech Stack:** Python 3.12 stdlib, pytest; Lua 5.1 (BAR LuaUI), luajit test harness `tests/lua/checklist_widget_test.lua`.

**Spec:** GitHub issue #8 (mbiszczanik/bar-coach), "In-game build order panel with automatic progress".

## Global Constraints

- Display only: no `GiveOrder`, no `control = true` (`test_widget_is_display_only`).
- No new runtime Python dependency; everything committed in English.
- Config field names fixed: `lists.<name>.build.<faction>` = array of `{ unit = "<defName>", count = <int>, by = "M:SS" }`; top-level `showBuild` (default 4).
- Factions: `arm`, `cor`, `leg`, taken from the first three letters of a unit definition name.
- Sound file: `sounds/ui/beep4.wav`. Panel: left edge, below the resource bar.
- Every engine call added needs a stub in `tests/lua/checklist_widget_test.lua` (`Spring`, `gl`, `UnitDefs`, `UnitDefNames`), or CI's luajit test crashes.
- luajit is not installed on this workstation: the Lua test skips locally and runs in CI (`.github/workflows/ci.yml`). Lua steps verify on the PR's CI run unless luajit is installed with the maintainer's yes.
- `selectList(name)` must not reset build counters; `/luaui barcoach where` stays reserved.
- Before each commit: `python tools/check_no_personal_data.py --staged` exits 0.

## Review Focus

1. The player plays a faction the list has no `build` key for: panel hidden, one console line, no sounds. Test in Task 2.
2. A step finished out of order (step 3 done before step 2): step 2 stays current, step 3 shows done when reached. Test in Task 2.
3. Several steps of one definition (`armmex` 2, later `armmex` 4): counts are cumulative, the second step completes at the 4th start. Test in Task 2.
4. Switching list mid-game (`/luaui barcoach tech`): new list's steps take progress from the same counters, already-reached steps are done at once with no sound. Test in Task 2.
5. Widget enabled mid-game: counters seeded from `Spring.GetTeamUnitsCounts`, steps already reached are done without sound. Test in Task 2.

---

### Task 1: `buildorder --lua` draft

**Files:**
- Modify: `barcoach/buildorder.py` (add `render_lua` after `render_text`)
- Modify: `barcoach/cli.py` (`cmd_buildorder`, `build_parser` buildorder subparser)
- Test: `tests/test_buildorder.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: `render_lua(bo: BuildOrder, *, today: str) -> str` (today as `YYYY-MM-DD`, injected for tests).

- [ ] **Step 1: Write failing tests** in `tests/test_buildorder.py`:

```python
def test_render_lua_merges_neighbouring_rows_of_one_definition():
    rows = [ItemRow("Metal Extractor", "armmex", 1, 1.0, 10.0, 1.0, 10.0, False),
            ItemRow("Metal Extractor", "armmex", 2, 1.0, 35.0, 1.0, 40.0, False),
            ItemRow("Wind Turbine", "armwin", 1, 1.0, 60.0, 1.0, 100.0, True),
            ItemRow("Metal Extractor", "armmex", 3, 0.9, 95.0, 0.5, 120.0, True)]
    bo = BuildOrder("Example Map v1.0", "geo", "arm", 480, None, 30.0, 10, 20, 12, 0.1, 10,
                    {}, {}, rows, [], [], [])
    out = render_lua(bo, today="2026-12-19")
    assert out.splitlines()[0].startswith("-- buildorder geo on Example Map v1.0, arm, 20 reference games, 2026-12-19")
    assert "-- paste into lists.geo.build" in out
    assert 'arm = {' in out
    assert out.index('{ unit = "armmex", count = 2, by = "0:35" },') < out.index('{ unit = "armwin", count = 1, by = "1:00" },') \
        < out.index('{ unit = "armmex", count = 3, by = "1:35" },')
    assert 'count = 1, by = "0:10"' not in out
```

and in `tests/test_cli.py`:

```python
def test_buildorder_lua_and_json_are_exclusive(capsys, monkeypatch, tmp_path, user_matches):
    # same setup as test_buildorder_json_and_text
    assert cli.main(["buildorder", "geo", "--root", str(tmp_path), "--lua"]) == 0
    assert "-- paste into lists.geo.build" in capsys.readouterr().out
    with pytest.raises(SystemExit) as e:
        cli.main(["buildorder", "geo", "--root", str(tmp_path), "--lua", "--json"])
    assert e.value.code == 2
```

and extend `test_buildorder_not_enough_data_and_map_resolution` with one `--lua` call that exits 6 and asserts `capsys.readouterr().out == ""`.

- [ ] **Step 2:** `python -m pytest -q tests/test_buildorder.py tests/test_cli.py -k "lua"` fails (no `render_lua`, unknown flag).
- [ ] **Step 3: Implement.** `render_lua` walks `bo.consensus` (already ordered by `ref_median_s`), merges a run of consecutive rows with the same `definition` into one step with the last row's `k` as `count` and its `ref_median_s` (via `_clock`) as `by`. Output: header comment (map, spot, faction, `reference_n`, today), `-- paste into lists.<spot>.build`, then `<faction> = {`, one tab-indented line per step, `},`. CLI: put `--json` and `--lua` in `add_mutually_exclusive_group()`; print `render_lua(bo, today=date.today().isoformat())` when `args.lua`.
- [ ] **Step 4:** the same pytest command passes; then `python -m pytest -q` passes.
- [ ] **Step 5:** `docs/cli.md` gets the `--lua` flag in the buildorder entry; `skills/buildorder/SKILL.md` step 7 gets one line: on request for an in-game panel, run with `--lua` and tell the user to paste it into their BAR config under `lists.<spot>.build`. Commit: `Draft the widget build order with buildorder --lua`.

### Task 2: Build order state in the widget

**Files:**
- Modify: `widgets/barcoach_checklist.lua`
- Test: `tests/lua/checklist_widget_test.lua`, `tests/test_checklist_widget.py`

**Interfaces:**
- Consumes: config shape from Global Constraints.
- Produces (locals in the widget, used by Task 3): `build` = `{ steps = { {defID, name, count, by, doneAt, beeped}... }, current = <index or nil>, faction = <string or nil> }`; `counts[defID]` cumulative; `function selectBuild()` called at the end of a successful `selectList`; `function countUnit(defID)`.

- [ ] **Step 1: Write failing Lua cases** in `tests/lua/checklist_widget_test.lua`. Extend `reset` stubs: `UnitDefNames = { armmex = {id=1}, armwin = {id=2}, armlab = {id=3}, armcom = {id=9}, cormex = {id=11}, corcom = {id=19} }`, `UnitDefs` keyed by id with `name` and `translatedHumanName`, `Spring.GetTeamUnitsCounts = function() return state.counts or {} end`, `Spring.PlaySoundFile = function(p) sounds[#sounds+1] = p end`. Use a temp config with `front.build.arm = { {unit="armmex",count=2,by="0:35"}, {unit="armwin",count=2,by="1:20"}, {unit="armlab",count=1,by="2:10"}, {unit="armmex",count=4,by="3:00"} }` and checks:
  - `UnitCreated(u, 9, 0)` (commander) sets faction `arm`; two `UnitCreated(_, 1, 0)` mark step 1 done with `doneAt` = current seconds; a unit of team 1 does not count.
  - `UnitGiven(u, 3, 0, 1)` counts toward step 3; `UnitTaken` alone does not.
  - armlab before armwin: step 3 done, `current` stays 2.
  - Four `armmex` starts complete step 4 only after the 4th.
  - `GameFrame` past 1:20 with step 2 current and unfinished: one `beep4.wav`; further frames add none.
  - Step that becomes current already late gets no sound.
  - Commander `corcom`: panel state hidden (`build.steps` empty) and one echo containing `no build order for cor`.
  - Entry `{ unit = "armnope", count = 1, by = "1:00" }` and `{ unit = "armmex", count = 0, by = "x" }`: each one echo naming the list, steps skipped, no error.
  - `TextCommand("barcoach tech")` keeps `counts`; Initialize with `frame = 900` and `state.counts = { [1] = 2 }` marks step 1 done, no sound.
  - Spectator (`GetSpectatingState` returns true): `UnitCreated` changes nothing.
  Expose state for the test only through echoes and `sounds`, plus a draw check in Task 3; add `widget._build = function() return build end` only if the cases cannot be written otherwise.
- [ ] **Step 2:** without luajit the case cannot run locally; read the cases against the requirements list in issue #8 (1-10, 6a, 6b) and note any requirement without a case.
- [ ] **Step 3: Implement** in the widget: `parseTime` reused for `by`; `selectBuild()` resolves `UnitDefNames[unit].id`, validates `count` (positive integer) and `by`, echoes `bar-coach checklist: list <name>, build entry <i>: <reason>` once per bad entry; faction from the first counted unit whose name starts with `arm`, `cor` or `leg`; `widget:UnitCreated(unitID, unitDefID, unitTeam)` and `widget:UnitGiven(unitID, unitDefID, newTeam)` call `countUnit` when the team is `spGetMyTeamID()` and not spectator; `countUnit` increments and marks every unfinished step whose `count` is reached; `current` = first unfinished index; in `GameFrame` (the existing once-per-second branch) beep once when `current` is unchanged since the last check and `now` crossed its `by`. Seed counters in `Initialize` from `Spring.GetTeamUnitsCounts(myTeam)` when `GetGameFrame() > 0`.
- [ ] **Step 4:** `python -m pytest -q tests/test_checklist_widget.py` passes (Lua test skipped locally); `test_widget_is_display_only` still passes.
- [ ] **Step 5:** Commit: `Track the build order of the active list in the checklist widget`.

### Task 3: Panel, example config, docs

**Files:**
- Modify: `widgets/barcoach_checklist.lua` (draw), `widgets/barcoach_checklist.config.example.lua`, `docs/widget.md`, `CHANGELOG.md`
- Test: `tests/lua/checklist_widget_test.lua`, `tests/test_checklist_widget.py`

**Interfaces:**
- Consumes: `build`, `counts` from Task 2.

- [ ] **Step 1: Failing tests.** Lua: extend the `gl` stub with `Texture`, `TexRect`, recording texture names; after creating two `armmex`, `DrawScreen` draws texture `#1` and text containing `Metal Extractor`; with all steps done and 10 s later, nothing of the panel is drawn; spectator draws no panel. Python: `test_example_config_build_order` asserts the example config has `build = {`, an `arm = {` block, every `unit = "<name>"` matches `^(arm|cor|leg)\w+$`, `count` positive integer, `by` matches `\d{1,2}:\d{2}`; `test_example_config_reminders` still passes unchanged.
- [ ] **Step 2:** `python -m pytest -q tests/test_checklist_widget.py -k build` fails.
- [ ] **Step 3: Implement** `drawBuildPanel()` called from `DrawScreen` when `build.steps` is non-empty and not spectator: title `<LIST> · opening` and game clock; rows from the done step before `current` through `showBuild - 1` steps after it; each row icon (`gl.Texture("#" .. defID)`, `gl.TexRect`, then `gl.Texture(false)`), name (`UnitDefs[defID].translatedHumanName` or `.name`), `have/count` on the current row, `by`, difference in seconds (green when done at or before `by`, red after); a thin progress bar on the current row for `have/count`. Hide when all done for 10 s. Example config: add `build = { arm = { ... } }` with three invented steps to `front`. Docs: a "Build order panel" section in `docs/widget.md` (config shape, faction key, counting rules incl. gifts and lost units, `buildorder --lua`, list naming after the spot slug, sound, mid-game seeding limit); `CHANGELOG.md` Added line.
- [ ] **Step 4:** `python -m pytest -q` passes; `python tools/check_no_personal_data.py --staged` exits 0.
- [ ] **Step 5:** Commit: `Draw the build order panel and document it`.

### Task 4: Verify and open the PR

- [ ] `mise run check` exits 0 inside the project venv (create `.venv` in the worktree per AGENTS.md Setup).
- [ ] Second-model review (`second-model-review` skill) of the branch; fix findings.
- [ ] Ask the maintainer to run one skirmish against AI with a pasted `--lua` draft: confirm the panel does not cover the build menu, steps tick, one beep per late step, and whether `GetTeamUnitsCounts` counts units under construction (enable the widget mid-game right after starting a building). Record the result as a `Live-verified:` line in the PR.
- [ ] Delete `PLAN.md`, push, open the PR to `main` with `Closes #8`; CI's luajit test must pass.

## Status (end of first session)

- Tasks 1-3 done (commits 0a63424..5bc0969); `mise run check` exit 0, 609 passed with luajit on PATH
  (luajit lives at `%LOCALAPPDATA%\Programs\LuaJIT\bin`, not on PATH: prepend it per command).
- Second-model branch review: 1 round, 5 medium findings, 4 fixed with failing tests first, 1 rejected
  (no beep when a step finishes within the one-second check after its deadline). Rulings are in the
  ledger `.superpowers/sdd/PLAN/progress.md` (ignored).
- Open: Task 4 in-game check. Option under discussion: a headless run with `spring-headless.exe`
  (present in the BAR engine folders) to verify the engine side (callin arguments, faction from the
  commander, `GetTeamUnitsCounts` and units under construction) before the maintainer's skirmish,
  which still checks the panel's look, position and sound.
- Headless probe, run 1 (engine 2026.09.03 Headless, `spring-headless.exe --write-dir <scratch>` with
  `SPRING_DATADIR` set to the BAR data folder, two BARb bots on Supreme Isthmus v2.1, a probe copy of the
  widget with its team fixed to 0 and the spectator guard off, 5 game minutes, exit 0):
  - Held: `UnitCreated(unitID, unitDefID, unitTeam)` order; commanders are `armcom` and `corcom`
    (start units created at second 0, before `GameStart`); the widget loads from the user folder and reads
    its config; faction arm detected; a step counts when construction starts (one extractor: step done at
    5.0 s, unit finished at 11.0 s); steps finish out of order; one beep at 180.5 s for a missed step.
  - Not covered: `UnitGiven` (no transfer between bots), `legcom`, `GetTeamUnitsCounts` on units under
    construction (the probe's log limit was used up by map critters).
  - Blocker: the BAR data folder's `springsettings.cfg` was modified at engine start although the engine
    listed it as a read-only config source. A second run needs the maintainer's yes; candidate fix:
    `--config <scratch file>`.
- In-game check by the maintainer (online 8v8, Cortex, `front` list with 13 draft steps from `--lua`):
  the panel draws top right below the resource bar; faction cor detected; a finished step shows green
  with its lead (-7 s); the current step is highlighted, red when late (+16 s), with have/count (1/2);
  the next steps are grey. Not yet confirmed: the beep, and a player who joins mid-game as a substitute
  (the spectator state is read once at load).
- Then: delete this file, push, PR to main with `Closes #8` (maintainer's yes needed).
