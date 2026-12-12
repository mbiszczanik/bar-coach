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
	checks, shown = {}, {}
	local list = config and config.lists and config.lists[name]
	if type(list) ~= "table" then
		Spring.Echo("bar-coach checklist: no list named " .. tostring(name))
		return
	end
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
	else
		Spring.Echo("bar-coach checklist: no " .. CONFIG_PATH .. "; only the energy warning runs")
		config = {}
	end
	widget:ViewResize()
end

-- "/luaui barcoach <list>" switches to another list, e.g. "/luaui barcoach tech".
function widget:TextCommand(command)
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

local function drawBanner(text, y, size)
	local x = vsx * 0.5
	if font then
		font:Begin()
		font:SetTextColor(1, 0.8, 0.2, 1)
		font:SetOutlineColor(0, 0, 0, 1)
		font:Print(text, x, y, size, "co")
		font:End()
	else
		gl.Color(1, 0.8, 0.2, 1)
		gl.Text(text, x, y, size, "oc")
		gl.Color(1, 1, 1, 1)
	end
end

function widget:DrawScreen()
	local now = spGetGameSeconds()
	local size = math.floor(vsy / 32)
	for _, b in pairs(banners) do
		if b.text and now < b.untilS then
			drawBanner(b.text, vsy * b.y, size)
		end
	end
end
