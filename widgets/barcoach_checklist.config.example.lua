-- Copy to LuaUI/Config/barcoach_checklist.lua in your BAR data folder and edit.
-- Data only: the widget loads it with an empty environment, so no function calls.
-- The numbers below are invented examples; use your own from the cheat cards.
return {
	position = "front", -- list used at game start; "/luaui barcoach <name>" switches
	showSeconds = 12, -- how long a reminder stays on screen
	energyWarning = true, -- warn when energy storage is full
	lists = {
		front = {
			{ at = "5:00", text = "Keep 400 metal banked; at most 4 constructors" },
			{ at = "9:00", text = "T2 constructor arrives: start a T2 extractor" },
			{ at = "12:00", text = "Energy bar not full; metal income near 30/s" },
		},
		tech = {
			{ at = "4:00", text = "One energy converter per 6 wind turbines" },
			{ at = "8:00", text = "4 energy converters" },
			{ at = "12:00", text = "Some army on the field" },
		},
	},
}
