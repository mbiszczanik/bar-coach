local widget = widget ---@type Widget

-- bar-coach checklist: shows your own timed reminders and warns when energy
-- storage is full. Display only: it reads your team's resources and the game
-- clock and gives no orders. Reminders come from LuaUI/Config/barcoach_checklist.lua
-- (see widgets/barcoach_checklist.config.example.lua in bar-coach).

function widget:GetInfo()
	return {
		name = "bar-coach checklist",
		desc = "Timed build reminders from LuaUI/Config/barcoach_checklist.lua and a full-energy warning",
		author = "bar-coach",
		date = "2026",
		license = "MIT",
		layer = 0,
		enabled = true,
	}
end

local CONFIG_PATH = "LuaUI/Config/barcoach_checklist.lua"
local ENERGY_FULL_SHARE = 0.97 -- storage share treated as full
local ENERGY_FULL_CHECKS = 2 -- consecutive one-second checks before warning

local spGetGameSeconds = Spring.GetGameSeconds
local spGetTeamResources = Spring.GetTeamResources
local spGetMyTeamID = Spring.GetMyTeamID
local spGetSpectatingState = Spring.GetSpectatingState
local spGetTeamStartPosition = Spring.GetTeamStartPosition

local config, checks, shown = nil, {}, {}
-- Reminder and energy warning keep separate lines, so one never hides the other.
local banners = { reminder = { y = 0.72 }, warning = { y = 0.66 } }
local fullCount = 0
local spectator = false
local vsx, vsy = 0, 0
local font

local function parseTime(text)
	local m, s = string.match(text or "", "^(%d+):(%d%d)$")
	if m then
		return tonumber(m) * 60 + tonumber(s)
	end
end

local function selectList(name)
	local list = config and config.lists and config.lists[name]
	if type(list) ~= "table" then
		-- Checked before clearing, so a mistyped name keeps the reminders already running.
		Spring.Echo("bar-coach checklist: no list named " .. tostring(name))
		return
	end
	checks, shown = {}, {}
	for _, item in ipairs(list) do
		local at = parseTime(item.at)
		if at and item.text then
			checks[#checks + 1] = { at = at, text = item.at .. "  " .. item.text }
		end
	end
	Spring.Echo("bar-coach checklist: list " .. name .. ", " .. #checks .. " reminders")
end

local function show(kind, text, seconds)
	local b, now = banners[kind], spGetGameSeconds()
	-- A reminder due while another is on screen joins it instead of replacing it.
	if kind == "reminder" and b.text and now < b.untilS then
		text = b.text .. "   |   " .. text
	end
	b.text, b.untilS = text, now + seconds
end

local function startPosition()
	local x, _, z = spGetTeamStartPosition(spGetMyTeamID())
	return x, z
end

-- Picks the list of the configured spot nearest to this game's start position.
local function selectSpotList()
	if type(config.spots) ~= "table" then
		return
	end
	local spots = config.spots[Game.mapName]
	local x, z = startPosition()
	local best, bestD
	if type(spots) == "table" and x and x >= 0 then
		for _, spot in ipairs(spots) do
			if type(spot) == "table" and spot.list and type(spot.x) == "number" and type(spot.z) == "number" then
				local d = (spot.x - x) ^ 2 + (spot.z - z) ^ 2
				if not bestD or d < bestD then
					best, bestD = spot.list, d
				end
			end
		end
	end
	if best then
		selectList(best)
	else
		-- Said out loud: a new map version or a malformed entry would otherwise fail silently.
		Spring.Echo("bar-coach checklist: no spot for " .. Game.mapName .. ", keeping the current list")
	end
end

function widget:GameStart()
	selectSpotList()
end

function widget:ViewResize()
	vsx, vsy = Spring.GetViewGeometry()
	font = WG.fonts and WG.fonts.getFont()
end

function widget:Initialize()
	-- widgetHandler:RemoveWidget is not available to user widgets, so spectators only go idle.
	spectator = spGetSpectatingState()
	local ok, loaded = pcall(VFS.Include, CONFIG_PATH, {})
	if ok and type(loaded) == "table" then
		config = loaded
		selectList(config.position)
		if Spring.GetGameFrame() > 0 then
			selectSpotList() -- widget enabled mid-game
		end
	else
		Spring.Echo("bar-coach checklist: no " .. CONFIG_PATH .. "; only the energy warning runs")
		config = {}
	end
	widget:ViewResize()
end

-- "/luaui barcoach <list>" switches to another list, e.g. "/luaui barcoach tech".
-- "/luaui barcoach where" prints a spots line for this map and start position.
function widget:TextCommand(command)
	if command == "barcoach where" then
		local x, z = startPosition()
		Spring.Echo(string.format('bar-coach checklist: ["%s"] = { { x = %d, z = %d, list = "?" } }',
			Game.mapName, math.floor(x or -1), math.floor(z or -1)))
		return true
	end
	local name = string.match(command, "^barcoach%s+(%S+)$")
	if name then
		selectList(name)
		return true
	end
end

function widget:GameFrame(frame)
	if spectator or frame % 30 ~= 15 then
		return
	end
	local now = spGetGameSeconds()
	local showSeconds = config.showSeconds or 12
	for i, check in ipairs(checks) do
		if not shown[i] and now >= check.at then
			shown[i] = true
			if now < check.at + showSeconds then
				show("reminder", check.text, showSeconds)
			end
		end
	end
	if config.energyWarning == false then
		return
	end
	local current, storage = spGetTeamResources(spGetMyTeamID(), "energy")
	if current and storage and storage > 0 and current >= storage * ENERGY_FULL_SHARE then
		fullCount = fullCount + 1
		if fullCount == ENERGY_FULL_CHECKS then
			show("warning", "ENERGY FULL: build converters or spend it", 4)
		end
	else
		fullCount = 0
	end
end

-- Reminder: gold text, warning: red text; each on a dark strip with a coloured edge.
local COLORS = { reminder = { 1, 0.82, 0.25 }, warning = { 1, 0.35, 0.3 } }
local FADE_SECONDS = 1

local function drawBanner(kind, text, y, size, alpha)
	local c = COLORS[kind]
	local x = vsx * 0.5
	local width = (font and font:GetTextWidth(text) or gl.GetTextWidth(text)) * size
	local padX, padY = size * 0.8, size * 0.45
	local x1, x2 = x - width / 2 - padX, x + width / 2 + padX
	local y1, y2 = y - size / 2 - padY, y + size / 2 + padY
	gl.Color(0, 0, 0, 0.6 * alpha)
	gl.Rect(x1, y1, x2, y2)
	gl.Color(c[1], c[2], c[3], 0.9 * alpha)
	gl.Rect(x1, y1, x1 + size * 0.2, y2)
	if font then
		font:Begin()
		font:SetTextColor(c[1], c[2], c[3], alpha)
		font:SetOutlineColor(0, 0, 0, alpha)
		font:Print(text, x, y, size, "cvo")
		font:End()
	else
		gl.Color(c[1], c[2], c[3], alpha)
		gl.Text(text, x, y, size, "cvo")
	end
	gl.Color(1, 1, 1, 1)
end

function widget:DrawScreen()
	local now = spGetGameSeconds()
	local size = math.floor(vsy / 40)
	for kind, b in pairs(banners) do
		if b.text and now < b.untilS then
			local alpha = math.min(1, (b.untilS - now) / FADE_SECONDS)
			drawBanner(kind, b.text, vsy * b.y, size, alpha)
		end
	end
end
