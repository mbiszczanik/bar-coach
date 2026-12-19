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
   with your own, at most three reminders per list (the same points as your cheat card).
4. Start a skirmish against AI, press F11 and enable "bar-coach checklist". The console
   prints which list it loaded, or that the config file is missing.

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

## Limits

- User widgets load only where the lobby allows them: a game that sets
  `AllowUserWidgets` off disables every user widget, this one included. A setting that
  disables only unit-control widgets does not affect it.
- The energy warning compares stored energy with storage (97 percent for two seconds);
  it does not read the engine's wasted-energy value.
- This first version has been tried in a few local games only. If it fails to load, the
  console line starting with `bar-coach checklist` or the infolog names the error;
  please report it in an issue.
