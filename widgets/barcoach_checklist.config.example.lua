-- Copy to LuaUI/Config/barcoach_checklist.lua in your BAR data folder and edit.
-- Data only: the widget loads it with an empty environment, so no function calls.
-- The numbers below are invented examples; use your own from your playbook.
return {
	position = "front", -- list used when no spot below matches; "/luaui barcoach <name>" switches
	-- Per map (exact name, version included): the spot nearest your start position picks
	-- its list. "/luaui barcoach where" in a game prints the line for where you stand.
	-- Maps are mirrored: record each position on both sides, or the other side picks a wrong list.
	spots = {
		["Example Map v1.0"] = {
			{ x = 1200, z = 3400, list = "front" },
			{ x = 600, z = 5200, list = "tech" },
		},
	},
	showSeconds = 12, -- how long a reminder stays on screen
	energyWarning = true, -- warn when energy storage is full
	showBuild = 8, -- build order steps shown at once
	-- buildPanel = { 0.78, 0.9 }, -- top-left corner of the build order panel, as screen fractions
	lists = {
		front = {
			{ at = "5:00", text = "Keep 400 metal banked; at most 4 constructors" },
			-- Optional faction (arm, cor or leg): only a player of that faction sees the reminder.
			{ at = "9:00", text = "T2 constructor arrives: start a T2 extractor", faction = "arm" },
			{ at = "12:00", text = "Energy bar not full; metal income near 30/s" },
			-- Optional build order per faction: a step is done once you have started `count` of
			-- `unit` since game start. "python -m barcoach buildorder <spot> --lua" drafts one.
			-- Two openings for one position: write build = { veh = { arm = ... }, bots = { arm = ... } }
			-- and your first factory (Vehicle Plant or Bot Lab) picks one; before it, veh shows.
			-- Another plan for the same position: add a list with alternativeTo = "front" and its
			-- own build; a click on the panel's header switches between the two.
			build = {
				arm = {
					{ unit = "armmex", count = 2, by = "0:40" },
					{ unit = "armwin", count = 3, by = "1:30" },
					{ unit = "armlab", count = 1, by = "2:20" },
				},
			},
		},
		tech = {
			{ at = "4:00", text = "One energy converter per 6 wind turbines" },
			{ at = "8:00", text = "4 energy converters" },
			{ at = "12:00", text = "Some army on the field" },
		},
	},
}
