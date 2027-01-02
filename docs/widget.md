# In-game checklist widget

`widgets/barcoach_checklist.lua` is a BAR user widget (a LuaUI script the game loads
from your data folder). It shows your own reminders at set game times, for example
"5:00 Keep 400 metal banked", and a warning when your energy storage is full. It only
reads your team's resources and the game clock and gives no orders.

The widget is shared; the reminders are yours. They live in your playbooks
(`playbooks/<map-slug>/<spot-slug>.md`, keys `map`, `alternative_to`, `spots`, `reminders` and
`build`; see `docs/playbooks.md`), and `python -m barcoach widget` generates the config file from them.
You edit the playbook, never the config.

## Generate the config

```
python -m barcoach widget [--map M] [--out FILE]
```

It writes `build/barcoach_checklist.lua` (or `--out`), a complete config: `spots` per map,
one list per playbook that has `reminders` or `build` (named after the spot, or
`<map-slug>-<spot>` where two maps share a spot), and the settings at their defaults.
`--out` replaces the whole file, settings included, and a failed write keeps the old
file. `--map` takes the in-game map name or the folder slug and exports that map only.
`position`, used on a map without `spots`, is the first list. The command exits 6 when no
playbook has any of the keys and 7 when a playbook is malformed; it writes no file then.
Only `widget --install` writes into your BAR data folder (see [Update](#update-the-config)).

## Install

1. Find your BAR data folder: the `data` folder inside the BAR install folder, the one
   that holds `LuaUI/Config/BYAR.lua` (the game creates it on first start).
2. Copy `widgets/barcoach_checklist.lua` to `<data folder>/LuaUI/Widgets/`.
3. Generate the config (see above) and copy `build/barcoach_checklist.lua` to
   `<data folder>/LuaUI/Config/barcoach_checklist.lua`. To write one by hand instead,
   copy `widgets/barcoach_checklist.config.example.lua` there and replace the example
   lists with your own, at most three reminders per list.
4. Start a skirmish against AI, press F11 and enable "bar-coach checklist". The console
   prints which list it loaded, or that the config file is missing.

## Update the config

```
python -m barcoach widget --install build/barcoach_checklist.lua --to "<data folder>/LuaUI/Config/barcoach_checklist.lua"
```

It prints what changes, keeps your old config as `barcoach_checklist.lua.bakN` and puts the new
one in place. If the new file would drop or change one of your lists, spots, reminders or build
steps, it stops and names them; add `--accept-changes` when that is what you want. Other settings,
such as `showSeconds` or `buildPanel`, change without that question, so read the printed list.
It is the only command that writes into the BAR data folder, and only at the path you pass.
Details: [cli.md](cli.md#widget).

## Use

- `spots` picks the list from where you start. For each map, list the start positions
  you play with the list each one uses; when the game starts, the widget takes the
  position nearest to yours. To get a line for the config, stand on your start position
  in a game and type `/luaui barcoach where`; the console prints the map name and your
  coordinates. The map name must match exactly, version included, so a new map version
  needs a new entry; when nothing matches, the console says so and the list stays.
- Record each position on both sides of the map. Maps are mirrored, so with only the
  north side recorded, a game in the south picks the nearest northern position, which
  is usually the wrong one.
- `position` names the list used when the map has no `spots` entry. Type
  `/luaui barcoach tech` in the chat to switch to the `tech` list during a game.
- A reminder with `faction = "arm"` (or `cor`, `leg`) shows only when your commander has that
  faction; while the faction is unknown it is held back. Without `faction` it shows to everyone.
- A reminder appears at its time and stays `showSeconds` seconds. Set
  `energyWarning = false` to turn the energy warning off.
- The widget does not run for spectators.

## Build order panel

A list can carry a build order. The widget then shows a small panel with the next steps,
ticks each one by itself and shows how many seconds you are ahead of or behind it.

```lua
front = {
	{ at = "5:00", text = "Keep 400 metal banked" },
	build = {
		arm = {
			{ unit = "armmex", count = 2, by = "0:40" },
			{ unit = "armwin", count = 3, by = "1:30" },
		},
	},
},
```

- `build` has one block per faction (`arm`, `cor`, `leg`). The widget takes your faction
  from your commander; with no block for it, the panel shows only its header and the console says so.
- `unit` is the unit's internal name, `count` how many you have started since the game
  began, `by` the target time. A step is done when the count is reached, even if a later
  step finished first; the first unfinished step is the current one.
- A step you skip does not hold the panel: once it is 30 s late and a later step is done,
  the panel moves on to the next unfinished step and marks the skipped one `missed` while
  it is still in view. Starting it afterwards still counts.
- The panel shows the step before the current one, the current one and the next unfinished
  ones; later steps you have already done are left out.
- Counting starts with construction, so a building you cancel or lose still counts, and
  a unit an ally gives you counts too.
- When the current step's time passes unfinished, one short beep plays, once per step. A
  step that is already late when it becomes current does not beep.
- With the generated config, write the steps under `build` in the playbook; `widget`
  turns them into the blocks below. `python -m barcoach buildorder <spot> --lua` still
  prints a draft from the top quartile's opening on that position, as a manual aid for a
  hand-written config: paste it under `build` of the list named after the spot, then edit
  it to your own plan.
- A position you can open in two ways can hold one build order per opening, and your first
  factory picks it: a Bot Lab selects `bots`, a Vehicle Plant selects `veh`.

  ```lua
  build = {
  	veh = { arm = { ... }, cor = { ... } },
  	bots = { arm = { ... }, cor = { ... } },
  },
  ```

  Until you start a factory the panel shows `veh`, or `bots` if the list has no `veh`.
  Switching keeps what you have built and when. The first factory you start decides for the
  whole game, even if you cancel it; a factory an ally gives you decides nothing. If the
  selected opening has no block for your faction, the panel shows only its header and the console
  says so. Enabled in the middle of a game, the widget goes by the factories you have
  alive, and picks `veh` when you have both kinds.
- A unit name too long for its row is shortened with `..`; the count and the time stay.
- `showBuild` sets how many steps show at once (default 8, so that queued units do not hide the next buildings). `buildPanel = { x, y }` moves
  the panel's top-left corner, as fractions of the screen (default `{ 0.78, 0.9 }`).
- The panel's header is a button and stays on screen for the whole game, also after the last
  step and when the list has no steps for your faction. It shows the list, which build order
  of the position it is and how many there are: `<> TECH   1/2`. A left click shows the next
  one and, after the last, the first again. It is blue when there is another build order and
  grey when there is none; a click then does nothing. Only the header takes clicks; the rest
  of the panel lets them through to the game.
- To add a build order to a position, give the extra playbook `alternative_to: tech` (in a
  hand-written config: `alternativeTo = "tech"` in the extra list). Lists without steps for
  your faction are not counted.
- Switching the list (by the button or `/luaui barcoach tech`) keeps what you have built, and
  a reminder you have already seen does not show again. Enabled in the
  middle of a game, the widget starts from the units you have alive at that moment, and
  steps already reached show the time you enabled it. Without a living commander then, it
  cannot tell your faction and shows no panel.

## Limits

- User widgets load only where the lobby allows them: a game that sets
  `AllowUserWidgets` off disables every user widget, this one included. A setting that
  disables only unit-control widgets does not affect it.
- The energy warning compares stored energy with storage (97 percent for two seconds);
  it does not read the engine's wasted-energy value.
- This first version has been tried in a few local games only. If it fails to load, the
  console line starting with `bar-coach checklist` or the infolog names the error;
  please report it in an issue.
