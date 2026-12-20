# In-game checklist widget

`widgets/barcoach_checklist.lua` is a BAR user widget (a LuaUI script the game loads
from your data folder). It shows your own reminders at set game times, for example
"5:00 Keep 400 metal banked", and a warning when your energy storage is full. It only
reads your team's resources and the game clock and gives no orders.

The widget is shared; the reminders are yours. They live in a config file in your BAR
data folder, not in this repository.

## Install

1. Find your BAR data folder: the `data` folder inside the BAR install folder, the one
   that holds `LuaUI/Config/BYAR.lua` (the game creates it on first start).
2. Copy `widgets/barcoach_checklist.lua` to `<data folder>/LuaUI/Widgets/`.
3. Copy `widgets/barcoach_checklist.config.example.lua` to
   `<data folder>/LuaUI/Config/barcoach_checklist.lua` and replace the example lists
   with your own, at most three reminders per list.
4. Start a skirmish against AI, press F11 and enable "bar-coach checklist". The console
   prints which list it loaded, or that the config file is missing.

## Generate the config from your playbooks

Instead of editing the config by hand, keep the plan in your playbooks (the `map`,
`spots`, `reminders` and `build` keys, see `docs/playbooks.md`) and run:

```
python -m barcoach widget --out "<data folder>/LuaUI/Config/barcoach_checklist.lua"
```

Without `--out` the file goes to `build/barcoach_checklist.lua`, to copy yourself. The
command replaces the whole output file: hand edits, changed settings and lists without a
playbook are lost, and `--map` writes that one map only.

- Each playbook gives one list named after its spot (`geo`). Two maps with the same spot
  get `<map folder>-geo`.
- `position`, the list for a map without `spots`, is the first list name in order.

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
  from your commander; with no block for it, the panel stays hidden and the console says so.
- `unit` is the unit's internal name, `count` how many you have started since the game
  began, `by` the target time. A step is done when the count is reached, even if a later
  step finished first; the first unfinished step is the current one.
- Counting starts with construction, so a building you cancel or lose still counts, and
  a unit an ally gives you counts too.
- When the current step's time passes unfinished, one short beep plays, once per step. A
  step that is already late when it becomes current does not beep.
- `python -m barcoach buildorder <spot> --lua` prints a draft from the top quartile's
  opening on that position. Paste it under `build` of the list named after the spot
  (`front`, `geo`, `second-front`), then edit it to your own plan.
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
  selected opening has no block for your faction, the panel stays hidden and the console
  says so. Enabled in the middle of a game, the widget goes by the factories you have
  alive, and picks `veh` when you have both kinds.
- `showBuild` sets how many steps show at once (default 4). `buildPanel = { x, y }` moves
  the panel's top-left corner, as fractions of the screen (default `{ 0.78, 0.9 }`).
- Switching the list (`/luaui barcoach tech`) keeps what you have built. Enabled in the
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
