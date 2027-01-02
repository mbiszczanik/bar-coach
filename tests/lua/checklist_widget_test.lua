-- Runs the checklist widget against a stubbed Spring API: luajit tests/lua/checklist_widget_test.lua <widget> <config>
local widgetPath, configPath = arg[1], arg[2]

local echoes, state, sounds = {}, {}, {}
local function reset(opts)
	echoes, sounds = {}, {}
	state = { frame = opts.frame or 0, start = opts.start, config = opts.config, counts = opts.counts }
	UnitDefNames, UnitDefs = {}, {}
	for id, d in pairs({ [1] = { "armmex", "Metal Extractor" }, [2] = { "armwin", "Wind Turbine" },
		[3] = { "armlab", "Bot Lab" }, [4] = { "armvp", "Vehicle Plant" }, [9] = { "armcom", "Armada Commander" },
		[5] = { "armcv", "Construction Vehicle" }, [6] = { "armck", string.rep("\196\133", 20) },
		[7] = { "armrad", string.rep("\255", 30) },
		[11] = { "cormex", "Metal Extractor" }, [19] = { "corcom", "Cortex Commander" } }) do
		UnitDefNames[d[1]] = { id = id }
		UnitDefs[id] = { name = d[1], translatedHumanName = d[2] }
	end
	Game = { mapName = opts.map or "Example Map v1.0" }
	Spring = {
		Echo = function(s) echoes[#echoes + 1] = s end,
		GetGameSeconds = function() return state.frame / 30 end,
		GetGameFrame = function() return state.frame end,
		GetTeamResources = function() return 0, 1000 end,
		GetMyTeamID = function() return 0 end,
		GetSpectatingState = function() return opts.spectator or false end,
		GetTeamUnitsCounts = function() return state.counts or {} end,
		PlaySoundFile = function(path) sounds[#sounds + 1] = path end,
		GetTeamStartPosition = function()
			if state.start then return state.start[1], 0, state.start[2] end
		end,
		GetViewGeometry = function() return 1920, 1080 end,
		IsGUIHidden = function() return state.guiHidden or false end,
	}
	VFS = {
		Include = function()
			if not state.config then error("missing") end
			return dofile(state.config)
		end,
	}
	WG = {}
	widget = {}
	dofile(widgetPath)
	widget:Initialize()
end

local function lastList()
	for i = #echoes, 1, -1 do
		local name = echoes[i]:match("list (%w+),")
		if name then return name end
	end
end

local failures = 0
local function check(name, cond)
	if not cond then
		failures = failures + 1
		print("FAIL " .. name)
	end
end

-- Example config: front at (1200,3400), tech at (600,5200).
reset({ config = configPath, start = { 700, 5000 } })
check("fallback position before start", lastList() == "front")
widget:GameStart()
check("nearest spot picks tech", lastList() == "tech")

reset({ config = configPath, start = { 1300, 3300 } })
widget:GameStart()
check("nearest spot picks front", lastList() == "front")

reset({ config = configPath, start = { 700, 5000 }, frame = 900 })
check("enabled mid-game picks spot", lastList() == "tech")

reset({ config = configPath, start = { 700, 5000 }, map = "Other Map" })
widget:GameStart()
check("unknown map keeps position list", lastList() == "front")
check("unknown map is reported", echoes[#echoes]:find("no spot for Other Map", 1, true) ~= nil)

-- A spot written without its inner braces, and a spot without coordinates.
local bad = os.tmpname()
local f = io.open(bad, "w")
f:write('return { position = "front", lists = { front = {}, tech = {} },\n'
	.. ' spots = { ["Example Map v1.0"] = { x = 1, z = 2, list = "tech", 5, { list = "tech" } } } }\n')
f:close()
reset({ config = bad, start = { 1, 2 } })
widget:GameStart()
os.remove(bad)
check("malformed spots do not fail", lastList() == "front")
check("malformed spots are reported", echoes[#echoes]:find("no spot for", 1, true) ~= nil)

-- A non-numeric coordinate, and a nearest spot naming a list that does not exist.
local typo = os.tmpname()
f = io.open(typo, "w")
f:write('return { position = "front", lists = { front = { { at = "1:00", text = "x" } } },\n'
	.. ' spots = { ["Example Map v1.0"] = { { x = "abc", z = 2, list = "front" }, { x = 1, z = 2, list = "tehc" } } } }\n')
f:close()
reset({ config = typo, start = { 1, 2 } })
local ok = pcall(widget.GameStart, widget)
check("non-numeric coordinate does not fail", ok)
check("unknown list is reported", echoes[#echoes]:find("no list named tehc", 1, true) ~= nil)
state.frame = 60 * 30
widget:GameFrame(state.frame + 15)
local drawn
gl = {
	Color = function() end, Rect = function() end,
	GetTextWidth = function() return 1 end,
	Text = function(t) drawn = t end,
}
widget:DrawScreen()
check("unknown list keeps running reminders", drawn == "1:00  x")
os.remove(typo)

reset({ config = configPath, start = nil })
widget:GameStart()
check("no start position keeps position list", lastList() == "front")

reset({ config = configPath, start = { -100, -100 } })
widget:GameStart()
check("unset start position keeps position list", lastList() == "front")

-- Both sides recorded: a start on the south side picks the south spot.
local mirrored = os.tmpname()
f = io.open(mirrored, "w")
f:write('return { position = "tech", lists = { front = {}, tech = {} },\n'
	.. ' spots = { ["Example Map v1.0"] = {\n'
	.. '  { x = 1000, z = 3000, list = "front" }, { x = 1000, z = 500, list = "tech" },\n'
	.. '  { x = 7000, z = 5000, list = "front" }, { x = 7000, z = 7500, list = "tech" } } } }\n')
f:close()
reset({ config = mirrored, start = { 7100, 5100 } })
widget:GameStart()
os.remove(mirrored)
check("mirrored side picks its own spot", lastList() == "front")

reset({ config = nil, start = { 1, 2 } })
local before = #echoes
widget:GameStart()
check("no spots configured stays quiet", #echoes == before)

reset({ config = nil, start = { 700, 5000 } })
widget:GameStart()
check("no config file does not fail", echoes[1]:find("only the energy warning", 1, true) ~= nil)

reset({ config = configPath, start = { 700.6, 5000.2 } })
check("where is handled", widget:TextCommand("barcoach where") == true)
check("where prints a config line",
	echoes[#echoes] == 'bar-coach checklist: ["Example Map v1.0"] = { { x = 700, z = 5000, list = "?" } }')
widget:TextCommand("barcoach tech")
check("manual switch still works", lastList() == "tech")

reset({ config = configPath, start = nil })
widget:TextCommand("barcoach where")
check("where without start position", echoes[#echoes]:find("x = -1, z = -1", 1, true) ~= nil)

-- Build order: counting, current step, one sound per late step, faction, bad entries.
local buildCfg = os.tmpname()
f = io.open(buildCfg, "w")
f:write('return { position = "front", lists = {\n'
	.. ' front = { build = { arm = {\n'
	.. '  { unit = "armmex", count = 2, by = "0:35" }, { unit = "armwin", count = 2, by = "1:20" },\n'
	.. '  { unit = "armlab", count = 1, by = "2:10" }, { unit = "armmex", count = 4, by = "3:00" } } } },\n'
	.. ' tech = { build = { arm = { { unit = "armmex", count = 2, by = "5:00" } } } },\n'
	.. ' long = { build = { arm = { { unit = "armcv", count = 1, by = "2:00" }, { unit = "armck", count = 1, by = "2:30" },\n'
	.. '  { unit = "armlab", count = 1, by = "3:00" } } } },\n'
	.. ' broken = { build = { arm = { { unit = "armrad", count = 1, by = "1:00" } } } },\n'
	.. ' typo ={ build = { arm = { { unit = "armnope", count = 1, by = "1:00" }, { unit = "armmex", count = 0, by = "x" },\n'
	.. '  { unit = "armmex", count = 1, by = "4:00" } } } },\n'
	.. ' typo2 = { build = { arm = { { unit = "armmex", count = 1, by = true }, { unit = "armmex", count = 1, by = "4:00" } } } } } }\n')
f:close()
local function at(seconds)
	state.frame = seconds * 30 + 15
	widget:GameFrame(state.frame)
end
local function built(defID, n, team)
	for _ = 1, n or 1 do widget:UnitCreated(0, defID, team or 0) end
end
local function echoed(text)
	for _, e in ipairs(echoes) do
		if e:find(text, 1, true) then return true end
	end
end

reset({ config = buildCfg })
built(9)
built(1, 2)
at(36)
check("two extractors finish step 1 before its time", #sounds == 0)
reset({ config = buildCfg })
built(9)
built(1)
built(1, 2, 1)
at(36)
check("late current step beeps once", #sounds == 1 and sounds[1] == "sounds/ui/beep4.wav")
at(40)
check("no second beep for the same step", #sounds == 1)

-- One transfer fires UnitGiven (new team) and UnitTaken (old team): it must count once.
reset({ config = buildCfg })
built(9)
built(1, 2)
widget:UnitGiven(0, 2, 0, 1)
if widget.UnitTaken then widget:UnitTaken(0, 2, 1, 0) end -- (unitID, defID, oldTeam, newTeam)
at(81)
check("a gift counts once, not twice", #sounds == 1)
reset({ config = buildCfg })
built(9)
built(1, 2)
widget:UnitGiven(0, 2, 0, 1)
built(2)
at(81)
check("a gift counts toward the step", #sounds == 0)
reset({ config = buildCfg })
built(9)
built(1, 2)
widget:UnitGiven(0, 2, 1, 0)
built(2)
at(81)
check("a unit I give away does not count", #sounds == 1)

reset({ config = buildCfg })
built(9)
built(1, 2)
built(3)
at(81)
check("out of order: step 2 stays current and beeps", #sounds == 1)
state.frame = 90 * 30
built(2, 2)
at(181)
check("step 3 done early, step 4 beeps at 3:00", #sounds == 2)
reset({ config = buildCfg })
built(9)
built(1, 2)
built(2, 2)
built(3)
built(1, 2)
at(181)
check("fourth extractor finishes the second extractor step", #sounds == 0)

reset({ config = buildCfg })
built(9)
at(36)
state.frame = 100 * 30
built(1, 2)
at(121)
check("a step that becomes current late gets no sound", #sounds == 1)

reset({ config = buildCfg })
built(19)
built(11, 2)
at(36)
check("other faction: no sounds", #sounds == 0)
check("other faction is reported", echoed("no build order for cor"))

reset({ config = buildCfg })
built(9)
widget:TextCommand("barcoach typo")
check("unknown unit is reported", echoed("list typo, build entry 1: unknown unit armnope"))
check("bad count and time are reported", echoed("list typo, build entry 2:"))
at(241)
check("valid entry after bad ones still tracked", #sounds == 1)

reset({ config = buildCfg })
built(9)
local switched = pcall(widget.TextCommand, widget, "barcoach typo2")
check("a non-text deadline does not fail", switched)
check("a non-text deadline is reported", echoed("list typo2, build entry 1: by must be m:ss"))
at(241)
check("entry after a non-text deadline still tracked", #sounds == 1)

reset({ config = buildCfg })
built(9)
built(1, 2)
widget:TextCommand("barcoach tech")
at(301)
check("list switch keeps the counters", #sounds == 0)

reset({ config = buildCfg, frame = 900, counts = { [9] = 1, [1] = 2 } })
at(36)
check("mid-game enable seeds counters from living units", #sounds == 0)
reset({ config = buildCfg, frame = 900, counts = { [9] = 1 } })
at(36)
check("mid-game seed tracks remaining steps", #sounds == 1)

-- The faction comes from the commander, never from a unit an ally gave.
reset({ config = buildCfg, frame = 900, counts = { [11] = 1 } })
check("a gifted unit alone sets no faction", not echoed("no build order for cor"))
reset({ config = buildCfg, frame = 900, counts = { [11] = 1, [9] = 1 } })
at(36)
check("mid-game faction follows the commander", not echoed("no build order for cor") and #sounds == 1)
reset({ config = buildCfg })
built(11)
built(9)
at(36)
check("a gift before the commander does not set the faction", #sounds == 1)

reset({ config = buildCfg, spectator = true })
built(9)
at(36)
check("spectator gets no build sounds", #sounds == 0)
-- Panel: icons, names, progress and differences, hidden when finished or spectating.
local texts, textures
local function draw()
	texts, textures = {}, {}
	gl = {
		Color = function() end, Rect = function() end,
		GetTextWidth = function() return 1 end,
		Text = function(t) texts[#texts + 1] = t end,
		Texture = function(t) if t then textures[#textures + 1] = t end end,
		TexRect = function() end,
	}
	widget:DrawScreen()
	return table.concat(texts, "\n")
end
reset({ config = buildCfg })
built(9)
state.frame = 10 * 30
built(1)
local out = draw()
check("panel shows the current step's icon", textures[1] == "#1")
check("panel shows the unit name", out:find("Metal Extractor", 1, true) ~= nil)
check("panel shows progress of the current step", out:find("1/2", 1, true) ~= nil)
built(1)
out = draw()
check("done step shows how early it was", out:find("-25 s", 1, true) ~= nil)
check("next step's icon is drawn", textures[2] == "#2" or textures[1] == "#2")
state.frame = 90 * 30
out = draw()
check("late current step shows its delay", out:find("+10 s", 1, true) ~= nil)
state.frame = 200 * 30
built(2, 2)
built(3)
built(1, 2)
state.frame = 205 * 30
out = draw()
check("finished build order still shows briefly", out:find("Metal Extractor", 1, true) ~= nil)
state.frame = 211 * 30
out = draw()
check("finished build order hides after 10 s", out:find("Metal Extractor", 1, true) == nil and #textures == 0)
reset({ config = buildCfg })
built(9)
built(1, 4)
built(2, 2)
built(3)
state.frame = 15 * 30
check("hide timer starts when the last step is done, not at the first draw", draw():find("\n") == nil and #textures == 0)

reset({ config = buildCfg, spectator = true })
built(9)
out = draw()
check("spectator sees no panel", out == "" and #textures == 0)
reset({ config = buildCfg })
check("no panel before the faction is known", draw() == "" and #textures == 0)

-- A skipped step: step 2 (1:20) is never finished, step 3 is done.
reset({ config = buildCfg })
built(9)
built(1, 2)
built(2)
built(3)
at(100)
out = draw()
check("a skipped step stays current for 30 s", out:find("1/2", 1, true) ~= nil)
check("a later step already done takes no row", out:find("Bot Lab", 1, true) == nil and out:find("2/4", 1, true) == nil
	and out:find("Metal Extractor  4", 1, true) ~= nil)
at(110)
out = draw()
check("the panel moves past a skipped step without a new unit", out:find("2/4", 1, true) ~= nil)
at(181)
check("the step after a skipped one still beeps", #sounds == 2)
-- Without a later step done the player is only behind, not past it.
reset({ config = buildCfg })
built(9)
built(1)
at(200)
check("a late step stays current while nothing later is done", draw():find("1/2", 1, true) ~= nil)
reset({ config = buildCfg })
built(9)
built(1, 2)
built(3)
at(120)
widget:UnitCreated(0, 1, 0)
widget:UnitCreated(0, 1, 0)
at(121)
check("skipped steps do not keep a finished build open", draw() ~= "")
at(135)
check("the panel hides after the last step although one was skipped", draw():find("\n") == nil)
-- The step right before the current one is the skipped one: shown as missed, done once started.
reset({ config = buildCfg })
built(9)
built(3)
at(70)
out = draw()
check("a missed step right before the current one is marked", out:find("missed", 1, true) ~= nil)
built(1, 2)
check("a missed step started late counts as done", draw():find("missed", 1, true) == nil)

-- Long names: each name row must end before the time column (0.6 em per byte stands in for the font).
reset({ config = buildCfg })
built(9)
widget:TextCommand("barcoach long")
local rows = {}
gl = {
	Color = function() end, Rect = function() end, Texture = function() end, TexRect = function() end,
	GetTextWidth = function(t) return #t * 0.6 end,
	Text = function(t, x, _, s) rows[#rows + 1] = { t = t, x = x, s = s } end,
}
widget:DrawScreen()
local timeX, names = nil, {}
for _, r in ipairs(rows) do
	if r.t:match("^%d+:%d%d  ") then timeX = timeX or r.x else names[#names + 1] = r end
end
local fits = timeX ~= nil and #names == 4
for i = 2, #names do
	fits = fits and names[i].x + #names[i].t * 0.6 * names[i].s <= timeX
end
check("long unit names end before the time column", fits)
check("a shortened name keeps the current step's count", names[2] and names[2].t:find("%.%.  0/1$") ~= nil)
check("a short name is not shortened", names[4] and names[4].t == "Bot Lab  1")
check("a shortened name keeps whole UTF-8 characters", names[3] and names[3].t:gsub("\196\133", "") == "..  1")
rows = {}
widget:TextCommand("barcoach broken")
widget:DrawScreen()
check("a name that is not valid UTF-8 is shortened too", rows[2] and rows[2].t:find("^\255+%.%.  0/1$") ~= nil)
os.remove(buildCfg)

-- Build variants: the first factory picks the veh or bots block of a list.
local variantCfg = os.tmpname()
f = io.open(variantCfg, "w")
local function steps(factory)
	return '{ arm = { { unit = "armmex", count = 2, by = "0:35" }, { unit = "armwin", count = 1, by = "1:20" },'
		.. ' { unit = "' .. factory .. '", count = 2, by = "2:00" } } }' -- 2: a started factory keeps its row
end
f:write('return { position = "front", lists = {\n'
	.. ' front = { build = { veh = ' .. steps("armvp") .. ', bots = ' .. steps("armlab") .. ' } },\n'
	.. ' tech = { build = { veh = ' .. steps("armvp") .. ', bots = ' .. steps("armlab") .. ' } },\n'
	.. ' geo = { build = { bots = ' .. steps("armlab") .. ' } } } }\n')
f:close()
local function shows(name)
	return draw():find(name, 1, true) ~= nil
end

reset({ config = variantCfg })
built(9)
check("veh variant before any factory", shows("Vehicle Plant"))
state.frame = 10 * 30
built(1, 2)
state.frame = 40 * 30
built(3)
check("a bot lab selects the bots variant", not shows("Vehicle Plant"))
check("switching keeps the time a step was reached", shows("-25 s"))
built(4)
check("only the first factory selects", not shows("Vehicle Plant"))
widget:TextCommand("barcoach tech")
check("the opening holds across a list switch", not shows("Vehicle Plant"))

reset({ config = variantCfg })
built(9)
built(4)
built(3)
check("a vehicle plant selects the veh variant", shows("Vehicle Plant") and not shows("Bot Lab"))

reset({ config = variantCfg })
built(9)
widget:UnitGiven(0, 3, 0, 1)
check("a gifted factory selects nothing", shows("Vehicle Plant"))

reset({ config = variantCfg, frame = 900, counts = { [9] = 1, [3] = 1 } })
check("mid-game: a living bot lab selects bots", shows("Bot Lab") and not shows("Vehicle Plant"))
reset({ config = variantCfg, frame = 900, counts = { [9] = 1, [3] = 1, [4] = 1 } })
built(3)
check("mid-game with both factory kinds stays on veh", shows("Vehicle Plant"))

reset({ config = variantCfg })
built(9)
widget:TextCommand("barcoach geo")
check("a list with only bots shows it before any factory", shows("Bot Lab"))
built(4)
check("no block for the selected opening leaves only the button", draw():find("^<> GEO   0/0   [%d:]+$") ~= nil)
check("the missing opening is reported", echoed("no build order for arm in list geo (veh)"))

reset({ config = variantCfg })
local okCor = pcall(built, 19)
check("missing faction block does not fail", okCor and draw():find("^<> FRONT   0/0   [%d:]+$") ~= nil)
check("missing faction block is reported", echoed("no build order for cor in list front (veh)"))
os.remove(variantCfg)

-- A reminder with a faction shows only to that faction; before the faction is known it is held back.
local factionCfg = os.tmpname()
f = io.open(factionCfg, "w")
f:write('return { position = "front", lists = { front = { { at = "1:00", text = "all" },\n'
	.. ' { at = "1:00", text = "armonly", faction = "arm" }, { at = "1:00", text = "coronly", faction = "cor" } },\n'
	.. ' typo = { { at = "1:00", text = "bad", faction = "armada" } } } }\n')
f:close()
reset({ config = factionCfg })
built(9)
at(60)
check("matching and common reminders show", shows("all") and shows("armonly"))
check("another faction's reminder is hidden", not shows("coronly"))
reset({ config = factionCfg })
at(60)
check("unknown faction: only the common reminder shows", shows("all") and not shows("only"))
built(19)
at(65)
check("a held reminder shows once its faction is known", shows("coronly") and not shows("armonly"))
reset({ config = factionCfg })
at(60)
built(9)
at(80)
check("a held reminder does not show after its time", not shows("only"))
widget:TextCommand("barcoach typo")
check("an unknown faction value is reported", echoed("list typo, reminder 1:00: faction must be arm, cor or leg"))
os.remove(factionCfg)

-- A click on the panel header cycles through the alternatives of one position that the player's faction can use.
local altCfg = os.tmpname()
f = io.open(altCfg, "w")
local function armBuild(unit)
	return 'build = { arm = { { unit = "armmex", count = 1, by = "0:30" }, { unit = "' .. unit .. '", count = 1, by = "2:00" } } }'
end
f:write('return { position = "tech", lists = {\n'
	.. ' tech = { { at = "1:00", text = "shared" }, ' .. armBuild("armlab") .. ' },\n'
	.. ' tech_fast = { alternativeTo = "tech", { at = "1:00", text = "shared" }, { at = "1:00", text = "fastonly" }, '
	.. armBuild("armvp") .. ' },\n'
	.. ' tech_wind = { alternativeTo = "tech", ' .. armBuild("armwin") .. ' },\n'
	.. ' tech_cor = { alternativeTo = "tech", build = { cor = { { unit = "cormex", count = 1, by = "0:30" } } } },\n'
	.. ' tech_sea = { ' .. armBuild("armrad") .. ' } } }\n')
f:close()
local hx, hy = 1920 * 0.78 + 50, 1080 * 0.9 - 5 -- inside the header
reset({ config = altCfg })
check("no click before the panel is drawn", widget:MousePress(hx, hy, 1) == false)
built(9)
built(1)
check("the header shows that it can be clicked", shows("<> TECH   1/3") and shows("Bot Lab"))
check("a click beside the header goes to the game", widget:MousePress(hx - 100, hy, 1) == false)
check("a click below the header goes to the game", widget:MousePress(hx, hy - 60, 1) == false)
check("another mouse button goes to the game", widget:MousePress(hx, hy, 3) == false)
state.guiHidden = true
check("a hidden interface takes no click", widget:MousePress(hx, hy, 1) == false)
state.guiHidden = false
check("ignored clicks change nothing", shows("<> TECH   "))
at(60)
check("a click on the header is handled", widget:MousePress(hx, hy, 1) == true)
check("the click shows the alternative", shows("<> TECH_FAST   2/3") and shows("Vehicle Plant"))
check("the click keeps what is built", shows("-30 s"))
at(61)
local _, repeats = draw():gsub("shared", "")
check("a shared reminder does not show twice", repeats == 1)
check("a reminder only the alternative has shows", shows("fastonly"))
widget:MousePress(hx, hy, 1)
check("the next click skips another faction's list", shows("<> TECH_WIND   "))
widget:MousePress(hx, hy, 1)
check("the last alternative returns to the first list", shows("<> TECH   "))
widget:TextCommand("barcoach tech_sea")
check("a list without alternatives keeps the button", shows("<> TECH_SEA   1/1"))
check("its click is taken and changes nothing", widget:MousePress(hx, hy, 1) == true and shows("<> TECH_SEA   1/1"))
widget:TextCommand("barcoach tech")
built(3)
state.frame = 300 * 30
check("the button stays after the last step", shows("<> TECH   1/3") and #textures == 0)
check("and still switches then", widget:MousePress(hx, hy, 1) == true and shows("<> TECH_FAST   2/3"))
reset({ config = altCfg })
built(19)
check("without steps for the faction the button offers the list that has them", shows("<> TECH   0/1"))
widget:MousePress(hx, hy, 1)
check("and the click shows it", shows("<> TECH_COR   1/1"))
reset({ config = altCfg, spectator = true })
built(9)
draw()
check("a spectator's click goes to the game", widget:MousePress(hx, hy, 1) == false)
os.remove(altCfg)

-- Six queued units must not push the next building out of the panel.
local queueCfg = os.tmpname()
f = io.open(queueCfg, "w")
f:write('return { position = "front", lists = { front = { build = { arm = { { unit = "armmex", count = 1, by = "0:10" },\n')
for n = 1, 6 do f:write('{ unit = "armcv", count = ' .. n .. ', by = "0:5' .. n .. '" },\n') end
f:write('{ unit = "armlab", count = 1, by = "1:30" }, { unit = "armwin", count = 1, by = "2:00" } } } } } }\n')
f:close()
reset({ config = queueCfg })
built(9)
built(1)
check("a queue of units does not hide the next building", shows("Bot Lab") and #textures == 8)
os.remove(queueCfg)

if failures > 0 then
	os.exit(1)
end
print("ok")
