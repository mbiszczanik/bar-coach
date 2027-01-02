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
local BEEP = "sounds/ui/beep4.wav"

local config, checks = nil, {}
local shown = {} -- by reminder text, kept across list switches: a shared reminder shows once
-- Reminder and energy warning keep separate lines, so one never hides the other.
local banners = { reminder = { y = 0.72 }, warning = { y = 0.66 } }
local fullCount = 0
local spectator = false
local vsx, vsy = 0, 0
local font
-- Build order: units started per unit def (never decreases), the player's faction, the active list's steps.
local counts, faction, activeList = {}, nil, nil
local build = { steps = {} }
local reached = {} -- reached[defID][n]: game time the n-th unit of that def was started
-- The first factory names the opening; a list may hold one build variant per opening.
local OPENINGS = { armlab = "bots", corlab = "bots", leglab = "bots", armvp = "veh", corvp = "veh", legvp = "veh" }
local opening = nil
local header -- the drawn button's rectangle and the list a click on it selects, if any
local FACTIONS = { arm = true, cor = true, leg = true }

local function openingOf(defID)
	return UnitDefs[defID] and OPENINGS[UnitDefs[defID].name]
end

local function parseTime(text)
	local m, s = string.match(text or "", "^(%d+):(%d%d)$")
	if m then
		return tonumber(m) * 60 + tonumber(s)
	end
end

local MISSED_AFTER = 30 -- seconds late after which a step no longer holds the panel once a later step is done

-- Marks reached steps done and moves to the first unfinished one that is not missed.
local function advance()
	local now = spGetGameSeconds()
	local cur, lastDone = nil, 0
	for i, step in ipairs(build.steps) do
		step.doneAt = step.doneAt or (reached[step.defID] or {})[step.count]
		if step.doneAt then
			lastDone = i
		end
	end
	for i, step in ipairs(build.steps) do
		if not step.doneAt and (i > lastDone or now < step.by + MISSED_AFTER) then
			cur = i
			break
		end
	end
	if cur and cur ~= build.current and now >= build.steps[cur].by then
		build.steps[cur].beeped = true -- already late when it became current: no sound, so misses never chain
	end
	if not cur and #build.steps > 0 then
		build.allDoneAt = build.allDoneAt or now
	end
	build.current = cur
end

local function buildEntryError(e)
	if type(e) ~= "table" then
		return "not a table"
	elseif type(e.unit) ~= "string" or not UnitDefNames[e.unit] then
		return "unknown unit " .. tostring(e.unit)
	elseif type(e.count) ~= "number" or e.count < 1 or e.count % 1 ~= 0 then
		return "count must be a whole number of at least 1"
	elseif type(e.by) ~= "string" or not parseTime(e.by) then
		return "by must be m:ss"
	end
end

-- A list's build steps for the player's faction (nil without any), and the opening they belong to.
local function buildEntries(list)
	local blocks, variant = list.build, nil
	if blocks.veh or blocks.bots then
		variant = opening or (blocks.veh and "veh" or "bots")
		blocks = blocks[variant]
	end
	local entries = type(blocks) == "table" and blocks[faction]
	return type(entries) == "table" and entries or nil, variant
end

-- Resolves the active list's build order for the player's faction; waits until the faction is known.
local function selectBuild()
	build = { steps = {} }
	local list = activeList and config.lists[activeList]
	if type(list) ~= "table" or type(list.build) ~= "table" or not faction then
		return
	end
	local entries, variant = buildEntries(list)
	local label = variant and activeList .. " (" .. variant .. ")" or activeList
	build.opening = variant
	if not entries then
		Spring.Echo("bar-coach checklist: no build order for " .. faction .. " in list " .. label)
		return
	end
	for i, e in ipairs(entries) do
		local err = buildEntryError(e)
		if err then
			Spring.Echo("bar-coach checklist: list " .. label .. ", build entry " .. i .. ": " .. err)
		else
			build.steps[#build.steps + 1] = { defID = UnitDefNames[e.unit].id, count = e.count, by = parseTime(e.by) }
		end
	end
	advance()
end

local function countUnit(defID, n)
	local had = counts[defID] or 0
	counts[defID] = had + (n or 1)
	reached[defID] = reached[defID] or {}
	for i = had + 1, counts[defID] do
		reached[defID][i] = spGetGameSeconds()
	end
	if not faction then
		-- Only the commander names the faction: a unit an ally gave may be of another one.
		local prefix = UnitDefs[defID] and string.match(UnitDefs[defID].name or "", "^(%a%a%a)com$")
		if prefix == "arm" or prefix == "cor" or prefix == "leg" then
			faction = prefix
			selectBuild()
			return
		end
	end
	advance()
end

local function selectList(name)
	local list = config and config.lists and config.lists[name]
	if type(list) ~= "table" then
		-- Checked before clearing, so a mistyped name keeps the reminders already running.
		Spring.Echo("bar-coach checklist: no list named " .. tostring(name))
		return
	end
	checks = {}
	for _, item in ipairs(list) do
		local at = parseTime(item.at)
		if at and item.text then
			checks[#checks + 1] = { at = at, text = item.at .. "  " .. item.text, faction = item.faction }
			if item.faction ~= nil and not FACTIONS[item.faction] then
				Spring.Echo("bar-coach checklist: list " .. name .. ", reminder " .. item.at
					.. ": faction must be arm, cor or leg; it will not show")
			end
		end
	end
	Spring.Echo("bar-coach checklist: list " .. name .. ", " .. #checks .. " reminders")
	activeList = name
	selectBuild()
end

-- The build orders of this position with steps for the player's faction: the active one's place among them (0 when
-- it has none), how many there are, and the list a click selects (nil without another one).
local function alternatives()
	local base = config.lists[activeList].alternativeTo or activeList
	local names, place = {}, 0
	for name, list in pairs(config.lists) do
		if type(name) == "string" and type(list) == "table" and (name == base or list.alternativeTo == base)
			and type(list.build) == "table" and buildEntries(list) then
			names[#names + 1] = name
		end
	end
	table.sort(names)
	for i, name in ipairs(names) do
		if name == activeList then
			place = i
		end
	end
	local other = names[place % math.max(#names, 1) + 1]
	return place, #names, other ~= activeList and other or nil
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
		if Spring.GetGameFrame() > 0 and not spectator then
			-- Enabled mid-game: start from the units alive now (a lost unit is not counted).
			local alive = {}
			for defID, n in pairs(Spring.GetTeamUnitsCounts(spGetMyTeamID()) or {}) do
				if type(defID) == "number" and type(n) == "number" then
					countUnit(defID, n)
					if n > 0 and openingOf(defID) then
						alive[openingOf(defID)] = true
					end
				end
			end
			-- Which came first is unknown with both kinds alive: keep the default, veh.
			opening = (alive.veh and "veh") or (alive.bots and "bots") or nil
		end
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

function widget:UnitCreated(unitID, unitDefID, unitTeam)
	if not spectator and unitTeam == spGetMyTeamID() then
		countUnit(unitDefID)
		-- Only a factory the player starts selects the opening, not one an ally gives.
		if not opening then
			opening = openingOf(unitDefID)
			if opening and build.opening and build.opening ~= opening then
				selectBuild()
			end
		end
	end
end

-- Only UnitGiven: UnitTaken reports the same transfer from the old team's side.
function widget:UnitGiven(unitID, unitDefID, newTeam)
	if not spectator and newTeam == spGetMyTeamID() then
		countUnit(unitDefID)
	end
end

function widget:GameFrame(frame)
	if spectator or frame % 30 ~= 15 then
		return
	end
	local now = spGetGameSeconds()
	local showSeconds = config.showSeconds or 12
	for _, check in ipairs(checks) do
		if not shown[check.text] and now >= check.at then
			if now >= check.at + showSeconds then
				shown[check.text] = true
			elseif check.faction == nil or check.faction == faction then
				-- Another faction's reminder waits here: the faction may become known while it is due.
				shown[check.text] = true
				show("reminder", check.text, showSeconds)
			end
		end
	end
	advance() -- a step can become missed without a new unit
	local step = build.current and build.steps[build.current]
	if step and not step.beeped and now >= step.by then
		step.beeped = true
		Spring.PlaySoundFile(BEEP, 1, "ui")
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

-- Width of text drawn at size 1; multiply by the drawn size.
local function textWidth(text)
	return font and font:GetTextWidth(text) or gl.GetTextWidth(text)
end

local function drawBanner(kind, text, y, size, alpha)
	local c = COLORS[kind]
	local x = vsx * 0.5
	local width = textWidth(text) * size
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

-- Build order panel: done steps green (red if late), the current step highlighted, later ones grey.
local GREEN, RED, WHITE, GREY = { 0.45, 1, 0.45 }, { 1, 0.35, 0.3 }, { 1, 1, 1 }, { 0.65, 0.65, 0.65 }
local HIDE_AFTER_DONE = 10

local function panelText(text, x, y, size, c)
	if font then
		font:Begin()
		font:SetTextColor(c[1], c[2], c[3], 1)
		font:SetOutlineColor(0, 0, 0, 1)
		font:Print(text, x, y, size, "vo")
		font:End()
	else
		gl.Color(c[1], c[2], c[3], 1)
		gl.Text(text, x, y, size, "vo")
	end
end

local function clock(seconds)
	return string.format("%d:%02d", math.floor(seconds / 60), math.floor(seconds % 60))
end

-- Shortens name (by whole UTF-8 characters) so that name .. suffix fits maxWidth at size.
local function fitName(name, suffix, maxWidth, size)
	if textWidth(name .. suffix) * size <= maxWidth then
		return name .. suffix
	end
	while name ~= "" and textWidth(name .. ".." .. suffix) * size > maxWidth do
		local shorter = name:gsub("[%z\1-\127\194-\244][\128-\191]*$", "")
		-- A byte that is not valid UTF-8 matches nothing; drop it alone so the loop ends.
		name = shorter ~= name and shorter or name:sub(1, -2)
	end
	return name .. ".." .. suffix
end

local function drawBuildPanel(now, size)
	header = nil
	local steps = build.steps
	if spectator or not activeList or not faction then
		return
	end
	local cur = build.current
	local rows, maxRows = {}, config.showBuild or 4
	if #steps > 0 and (cur or now <= (build.allDoneAt or now) + HIDE_AFTER_DONE) then
		-- The step before the current one, the current one, then the unfinished ones after it.
		rows[1] = math.max(1, (cur or #steps + 1) - 1)
		for i = rows[1] + 1, #steps do
			if #rows >= maxRows then
				break
			end
			if not steps[i].doneAt then
				rows[#rows + 1] = i
			end
		end
	end
	-- Fractions of the screen; buildPanel = { x, y } in the config moves the panel's top-left corner.
	local pos = type(config.buildPanel) == "table" and config.buildPanel or {}
	local x, y = vsx * (tonumber(pos[1]) or 0.78), vsy * (tonumber(pos[2]) or 0.9)
	local rowH, width = size * 1.5, size * 17
	gl.Color(0, 0, 0, 0.55)
	gl.Rect(x, y - rowH * (#rows + 1), x + width, y)
	-- The button stays when the steps are gone or there is nothing to switch to (then grey).
	local place, total, other = alternatives()
	header = { x1 = x, y1 = y - rowH, x2 = x + width, y2 = y, list = other }
	if other then
		gl.Color(0.3, 0.6, 1, 0.35)
	else
		gl.Color(1, 1, 1, 0.12)
	end
	gl.Rect(x, y - rowH, x + width, y)
	local title = fitName("<> " .. string.upper(activeList), "   " .. place .. "/" .. total .. "   " .. clock(now),
		width - size * 0.8, size)
	panelText(title, x + size * 0.4, y - rowH * 0.5, size, other and WHITE or GREY)
	for row, i in ipairs(rows) do
		local step = steps[i]
		local def = UnitDefs[step.defID] or {}
		local have = math.min(counts[step.defID] or 0, step.count)
		local rowY = y - rowH * (row + 0.5)
		local color, diff = GREY, ""
		if step.doneAt then
			color = step.doneAt <= step.by and GREEN or RED
			diff = string.format("%+d s", math.floor(step.doneAt - step.by + 0.5))
		elseif i == cur then
			color = WHITE
			gl.Color(1, 1, 1, 0.12)
			gl.Rect(x, rowY - rowH / 2, x + width, rowY + rowH / 2)
			gl.Color(0.45, 1, 0.45, 0.6)
			gl.Rect(x, rowY - rowH / 2, x + width * have / step.count, rowY - rowH / 2 + size * 0.15)
			if now > step.by then
				color, diff = RED, string.format("%+d s", math.floor(now - step.by + 0.5))
			end
		elseif not cur or i < cur then
			color, diff = RED, "missed"
		end
		gl.Color(1, 1, 1, 1)
		gl.Texture("#" .. step.defID)
		gl.TexRect(x + size * 0.3, rowY - size * 0.6, x + size * 1.5, rowY + size * 0.6)
		gl.Texture(false)
		local amount = (i == cur) and (have .. "/" .. step.count) or tostring(step.count)
		-- The name gives way to the count and the time column: a long name overlapped them.
		local label = fitName(def.translatedHumanName or def.name or "?", "  " .. amount, size * 9.6, size)
		panelText(label, x + size * 1.9, rowY, size, color)
		panelText(clock(step.by) .. "  " .. diff, x + size * 12, rowY, size, color)
	end
	gl.Color(1, 1, 1, 1)
end

-- A left click on the button shows the position's next build order; clicks beside it go to the game.
function widget:MousePress(mx, my, button)
	if button ~= 1 or not header or Spring.IsGUIHidden()
		or mx < header.x1 or mx > header.x2 or my < header.y1 or my > header.y2 then
		return false
	end
	if header.list then
		selectList(header.list)
	end
	return true -- also with nothing to switch to, so the click gives no order on the map behind
end

function widget:DrawScreen()
	local now = spGetGameSeconds()
	local size = math.floor(vsy / 40)
	drawBuildPanel(now, size * 0.7)
	for kind, b in pairs(banners) do
		if b.text and now < b.untilS then
			local alpha = math.min(1, (b.untilS - now) / FADE_SECONDS)
			drawBanner(kind, b.text, vsy * b.y, size, alpha)
		end
	end
end
