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
local banner, bannerUntil = nil, 0
local fullCount = 0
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

local function show(text, seconds)
	banner, bannerUntil = text, spGetGameSeconds() + seconds
end

function widget:ViewResize()
	vsx, vsy = Spring.GetViewGeometry()
	font = WG.fonts and WG.fonts.getFont()
end

function widget:Initialize()
	if spGetSpectatingState() then
		widgetHandler:RemoveWidget()
		return
	end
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
	if frame % 30 ~= 15 then
		return
	end
	local now = spGetGameSeconds()
	local showSeconds = config.showSeconds or 12
	for i, check in ipairs(checks) do
		if not shown[i] and now >= check.at then
			shown[i] = true
			if now < check.at + showSeconds then
				show(check.text, showSeconds)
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
			show("ENERGY FULL: build converters or spend it", 4)
		end
	else
		fullCount = 0
	end
end

function widget:DrawScreen()
	if not banner or spGetGameSeconds() >= bannerUntil then
		return
	end
	local size = math.floor(vsy / 32)
	local x, y = vsx * 0.5, vsy * 0.72
	if font then
		font:Begin()
		font:SetTextColor(1, 0.8, 0.2, 1)
		font:SetOutlineColor(0, 0, 0, 1)
		font:Print(banner, x - font:GetTextWidth(banner) * size / 2, y, size, "o")
		font:End()
	else
		gl.Color(1, 0.8, 0.2, 1)
		gl.Text(banner, x, y, size, "oc")
		gl.Color(1, 1, 1, 1)
	end
end
