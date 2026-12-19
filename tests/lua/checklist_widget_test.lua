-- Runs the checklist widget against a stubbed Spring API: luajit tests/lua/checklist_widget_test.lua <widget> <config>
local widgetPath, configPath = arg[1], arg[2]

local echoes, state = {}, {}
local function reset(opts)
	echoes = {}
	state = { frame = opts.frame or 0, start = opts.start, config = opts.config }
	Game = { mapName = opts.map or "Example Map v1.0" }
	Spring = {
		Echo = function(s) echoes[#echoes + 1] = s end,
		GetGameSeconds = function() return state.frame / 30 end,
		GetGameFrame = function() return state.frame end,
		GetTeamResources = function() return 0, 1000 end,
		GetMyTeamID = function() return 0 end,
		GetSpectatingState = function() return false end,
		GetTeamStartPosition = function()
			if state.start then return state.start[1], 0, state.start[2] end
		end,
		GetViewGeometry = function() return 1920, 1080 end,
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

if failures > 0 then
	os.exit(1)
end
print("ok")
