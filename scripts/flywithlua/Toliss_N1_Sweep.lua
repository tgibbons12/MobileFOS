-- ToLiss N1 Sweep v1.0 - FlyWithLua NG / Lua 5.1.
-- Explicit Start macro changes XP11 sea-level temperature, real-weather flag,
-- and AirbusFBW/FlexTemp. Never changes throttle/bleeds/position/pressure.
-- Stop, completion, timeout and Lua exit restore the captured starting values.
-- Install beside the original logger. Output: X-Plane/Output/Toliss_N1_Sweep_*.csv

TOLISS_N1_SWEEP_CONFIG = TOLISS_N1_SWEEP_CONFIG or {}
local C = TOLISS_N1_SWEEP_CONFIG
C.oats = C.oats or {10, 20, 30, 40}
C.flexes = C.flexes or {0, 40, 45, 50, 55, 60, 66, 70, 75}
C.stable_polls = C.stable_polls or 5
C.timeout_sec = C.timeout_sec or 90
C.output_directory = C.output_directory or ((SYSTEM_DIRECTORY or "") .. "Output/")
C.toga_mode = C.toga_mode or 3 -- observed in this user's A319 session
C.flex_mode = C.flex_mode or 4 -- verify independently for another aircraft/version

local R = {
    flex = "AirbusFBW/FlexTemp", rating = "AirbusFBW/THRRatingN1",
    mode = "AirbusFBW/THRRatingType", temp = "sim/weather/temperature_sealevel_c",
    oat = "sim/weather/temperature_ambient_c", weather = "sim/weather/use_real_weather_bool",
    pressure = "sim/weather/barometer_current_inhg",
    ground = "sim/flightmodel/failures/onground_any", speed = "sim/flightmodel/position/groundspeed",
    throttle = "sim/cockpit2/engine/actuators/throttle_ratio",
    pack1 = "AirbusFBW/Pack1Switch", pack2 = "AirbusFBW/Pack2Switch",
    apu = "AirbusFBW/APUBleedSwitch", bleed1 = "AirbusFBW/ENG1BleedSwitch",
    bleed2 = "AirbusFBW/ENG2BleedSwitch", engine = "AirbusFBW/EngineTypeIndex",
    engine_ai = "sim/cockpit2/ice/ice_inlet_heat_on_per_engine",
    wing_ai = "sim/cockpit2/ice/ice_surface_hot_bleed_air_on",
}
local S = {active = false, refs = {}, count = 0, restore = nil, pending_restore = false,
           message = "Ready: use ToLiss N1 Sweep: Start"}
local function bit(mask, flag) return math.floor(mask / flag) % 2 == 1 end
local function finite(n) return type(n) == "number" and n == n and math.abs(n) < math.huge end
local function ref(path)
    if not S.refs[path] then
        local ok, handle = pcall(XPLMFindDataRef, path)
        if ok and handle then
            local good, kind = pcall(XPLMGetDataRefTypes, handle)
            if good and type(kind) == "number" then S.refs[path] = {h = handle, t = kind} end
        end
    end
    return S.refs[path]
end
local function get(path, index)
    local r = ref(path); if not r then return nil end
    local fn, array
    if bit(r.t, 4) then fn = XPLMGetDatad
    elseif bit(r.t, 2) then fn = XPLMGetDataf
    elseif bit(r.t, 1) then fn = XPLMGetDatai
    elseif bit(r.t, 8) then fn = XPLMGetDatavf; array = true
    elseif bit(r.t, 16) then fn = XPLMGetDatavi; array = true end
    if type(fn) ~= "function" then return nil end
    local ok, value
    if array then
        index = index or 0; ok, value = pcall(fn, r.h, index, 1)
        value = ok and type(value) == "table" and value[index] or nil
    else ok, value = pcall(fn, r.h) end
    return ok and finite(value) and value or nil
end
local function put(path, value)
    local r = ref(path); if not r or not finite(value) then return false end
    local fn
    if bit(r.t, 4) then fn = XPLMSetDatad
    elseif bit(r.t, 2) then fn = XPLMSetDataf
    elseif bit(r.t, 1) then fn = XPLMSetDatai end
    if type(fn) ~= "function" then return false end
    local ok = pcall(fn, r.h, value)
    local actual = get(path)
    return ok and actual ~= nil and math.abs(actual - value) < 0.02
end
local function tell(message)
    S.message = message
    if type(logMsg) == "function" then logMsg("[ToLiss N1 Sweep] " .. message) end
end
local function pa()
    local p = get(R.pressure)
    return p and p > 0 and p < 40 and 145366.45 * (1 - (p / 29.92126) ^ 0.190263) or nil
end
local function values_unchanged(a, b)
    if a == nil or b == nil then return a == b end
    return math.abs(a - b) < 0.01
end
local function context()
    return {get(R.pack1), get(R.pack2), get(R.apu), get(R.bleed1), get(R.bleed2),
            get(R.engine), get(R.engine_ai, 0), get(R.engine_ai, 1), get(R.wing_ai)}
end
local function restore()
    if not S.restore then return true end
    -- Do not apply an old aircraft's FLEX setting to a newly loaded aircraft.
    if tostring(AIRCRAFT_FILENAME or "unknown") ~= S.aircraft then
        tell("Aircraft changed: weather restored; old aircraft FLEX restoration unavailable")
    end
    local ok = true
    if tostring(AIRCRAFT_FILENAME or "unknown") == S.aircraft then ok = put(R.flex, S.restore.flex) and ok end
    ok = put(R.temp, S.restore.temp) and ok
    ok = put(R.weather, S.restore.weather) and ok
    if ok then S.restore = nil; S.pending_restore = false
    else S.pending_restore = true; tell("Restore incomplete: retry Stop; check original values in Log.txt") end
    return ok
end
function toliss_n1_sweep_stop(reason)
    S.active = false
    local restored = restore()
    if restored then tell((type(reason) == "string" and reason or "Stopped") .. "; restored starting values") end
end
local function quoted(v)
    local s = v == nil and "" or tostring(v)
    return '"' .. s:gsub('"', '""') .. '"'
end
local function line(values)
    local out = {}; for i = 1, #values do out[i] = quoted(values[i]) end
    return table.concat(out, ",") .. "\n"
end
local function newfile()
    local base = C.output_directory .. "Toliss_N1_Sweep_" .. os.date("!%Y%m%dT%H%M%SZ")
    for i = 1, 999 do
        local name = base .. "_" .. i .. ".csv"
        local exists = io.open(name, "r")
        if exists then exists:close()
        else
            local f = io.open(name, "w"); if not f then return nil end
            local wrote = f:write(line({"utc", "aircraft_file", "aircraft_label", "engine_label", "toliss_version",
                "requested_oat_c", "actual_oat_c", "requested_flex_c", "actual_flex_c", "rating_n1",
                "rating_type_raw", "pressure_altitude_ft", "engine_index_raw", "pack1_raw", "pack2_raw",
                "apu_bleed_raw", "eng1_bleed_raw", "eng2_bleed_raw", "engine_ai1_raw", "engine_ai2_raw",
                "wing_ai_raw", "stable_polls", "capture_note"}))
            local closed = f:close()
            if wrote and closed then return name end
            return nil
        end
    end
end
local function next_point()
    S.index = S.index + 1
    if S.index > #S.plan then toliss_n1_sweep_stop("Complete: " .. S.count .. " samples saved to " .. S.filename); return end
    S.point = S.plan[S.index]; S.stable = 0; S.last_n1 = nil
    S.deadline = os.time() + C.timeout_sec; S.adjustments = 0
    if not put(R.flex, S.point.flex) then toliss_n1_sweep_stop("FLEX write did not stick; no further points attempted"); return end
    tell("Point " .. S.index .. "/" .. #S.plan .. ": OAT " .. S.point.oat .. " / FLEX " .. S.point.flex)
end
function toliss_n1_sweep_start()
    if S.active then tell("Already running"); return end
    if S.restore then tell("Previous restore pending: use Stop before restarting"); return end
    S.refs = {}
    -- Legacy weather writes are intentionally limited to XP11 installations.
    if ref("sim/weather/aircraft/temperature_ambient_deg_c") then
        tell("XP12 weather detected: this first sweep controller supports XP11 weather only"); return
    end
    if get(R.ground) ~= 1 or not get(R.speed) or get(R.speed) > 0.5 then tell("Start parked on the ground"); return end
    for engine = 0, 1 do
        local throttle = get(R.throttle, engine)
        if not throttle or throttle > 0.05 then tell("Put both throttles at idle before Start"); return end
    end
    for _, path in ipairs({R.flex, R.rating, R.mode, R.temp, R.weather, R.oat}) do
        if get(path) == nil then tell("Required dataref unavailable: " .. path); return end
    end
    S.start_pa = pa(); if not S.start_pa then tell("Local static pressure unavailable"); return end
    S.aircraft = tostring(AIRCRAFT_FILENAME or "unknown"); S.start_context = context()
    S.filename = newfile(); if not S.filename then tell("Cannot create sweep CSV"); return end
    S.restore = {flex = get(R.flex), temp = get(R.temp), weather = get(R.weather)}
    tell("Original FLEX=" .. S.restore.flex .. " sea-level temp=" .. S.restore.temp .. " real-weather=" .. S.restore.weather)
    if not put(R.weather, 0) then toliss_n1_sweep_stop("Cannot disable real weather"); return end
    S.plan = {}
    for _, oat in ipairs(C.oats) do
        if not finite(oat) or oat < -30 or oat > 54 then toliss_n1_sweep_stop("OAT plan outside -30..54C"); return end
        for _, flex in ipairs(C.flexes) do
            if not finite(flex) or flex < 0 or flex > 80 then toliss_n1_sweep_stop("Invalid FLEX plan"); return end
            if flex == 0 or flex > oat + 2 then S.plan[#S.plan + 1] = {oat = oat, flex = flex} end
        end
    end
    S.active = true; S.index = 0; S.count = 0
    next_point()
end
function toliss_n1_sweep_tick()
    if not S.active then return end
    if tostring(AIRCRAFT_FILENAME or "unknown") ~= S.aircraft then toliss_n1_sweep_stop("Aircraft changed"); return end
    if get(R.ground) ~= 1 or not get(R.speed) or get(R.speed) > 0.5 then toliss_n1_sweep_stop("Aircraft moved"); return end
    for i = 0, 1 do
        local throttle = get(R.throttle, i)
        if not throttle or throttle > 0.05 then toliss_n1_sweep_stop("Throttle left idle"); return end
    end
    local now_context = context()
    for i = 1, 9 do
        if not values_unchanged(now_context[i], S.start_context[i]) then toliss_n1_sweep_stop("Engine/bleed/anti-ice settings changed"); return end
    end
    local current_pa = pa()
    if not current_pa or math.abs(current_pa - S.start_pa) > 20 then toliss_n1_sweep_stop("Pressure altitude changed"); return end
    if os.time() > S.deadline then toliss_n1_sweep_stop("Point timed out: OAT/FLEX/mode did not settle"); return end
    local oat, flex, n1, mode = get(R.oat), get(R.flex), get(R.rating), get(R.mode)
    if not oat or not flex or not n1 or not mode then toliss_n1_sweep_stop("Required live reading unavailable"); return end
    if math.abs(oat - S.point.oat) > 0.1 then
        S.stable = 0; S.adjustments = S.adjustments + 1
        -- Offset the sea-level temperature by the measured local OAT error;
        -- wait three polls between corrections for X-Plane weather to respond.
        if S.adjustments % 3 == 1 then
            local sl = get(R.temp)
            if not sl or not put(R.temp, sl + S.point.oat - oat) then toliss_n1_sweep_stop("Weather write did not stick"); return end
        end
        return
    end
    local expected_mode = S.point.flex == 0 and C.toga_mode or C.flex_mode
    if math.abs(flex - S.point.flex) > 0.1 or mode ~= expected_mode then S.stable = 0; return end
    if S.last_n1 and math.abs(n1 - S.last_n1) <= 0.02 then S.stable = S.stable + 1 else S.stable = 1 end
    S.last_n1 = n1
    if S.stable < C.stable_polls then return end
    local labels = TOLISS_N1_CONFIG or {}
    local row = {os.date("!%Y-%m-%dT%H:%M:%SZ"), S.aircraft, labels.aircraft_label or "UNCONFIRMED",
        labels.engine_label or "UNCONFIRMED", labels.toliss_version or "UNCONFIRMED",
        S.point.oat, oat, S.point.flex, flex, n1, mode, current_pa}
    -- Explicit order avoids nil holes in a Lua table used as a CSV sequence.
    for _, i in ipairs({6, 1, 2, 3, 4, 5, 7, 8, 9}) do row[#row + 1] = now_context[i] == nil and "" or now_context[i] end
    row[#row + 1] = S.stable; row[#row + 1] = "idle_sweep; THRRatingN1; verify engine labels"
    local f = io.open(S.filename, "a")
    if not f then toliss_n1_sweep_stop("CSV append failed"); return end
    local wrote = f:write(line(row)); local closed = f:close()
    if not wrote or not closed then toliss_n1_sweep_stop("CSV write failed"); return end
    S.count = S.count + 1; next_point()
end
function toliss_n1_sweep_draw()
    if type(draw_string) == "function" then draw_string(20, 100, "N1 Sweep: " .. S.message) end
end
add_macro("ToLiss N1 Sweep: Start OAT + FLEX", "toliss_n1_sweep_start()")
add_macro("ToLiss N1 Sweep: Stop and restore", "toliss_n1_sweep_stop()")
create_command("FlyWithLua/TolissN1Sweep/start", "Start parked idle N1 sweep", "toliss_n1_sweep_start()", "", "")
create_command("FlyWithLua/TolissN1Sweep/stop", "Stop N1 sweep and restore", "toliss_n1_sweep_stop()", "", "")
do_often("toliss_n1_sweep_tick()")
do_every_draw("toliss_n1_sweep_draw()")
do_on_exit("toliss_n1_sweep_stop('Lua exiting')")
