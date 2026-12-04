-- ToLiss Rating Logger v6.0 - all A319/A320/A321, simultaneous N1/EPR.
-- Explicit Start macro changes XP11 sea-level temperature, real-weather flag,
-- and AirbusFBW/FlexTemp. Never changes throttle/bleeds/position/pressure.
-- Stop, completion, timeout and Lua exit restore the captured starting values.
-- Replaces BOTH old scripts; do not run alongside them. Output: X-Plane/Output/Toliss_Rating_*.csv

TOLISS_RATING_CONFIG = TOLISS_RATING_CONFIG or {}
local C = TOLISS_RATING_CONFIG
C.toliss_version = C.toliss_version or "UNCONFIRMED"
C.engine_names = C.engine_names or {
    ["a319_XP11.acf:0"] = "A319 IAE V2524-A5",
    ["a319_XP11.acf:1"] = "A319 CFM56-5B6",
    ["a319_XP11.acf:4"] = "A319 CFM56-5B7",
    ["a320_XP11.acf:0"] = "A320 IAE V2527-A5",
    ["a320_XP11.acf:1"] = "A320 CFM56-5B4",
    ["a320_XP11.acf:2"] = "A320 PW1127G-JM",
    ["a320_XP11.acf:3"] = "A320 LEAP-1A26",
    ["a321_XP11.acf:0"] = "A321 IAE V2533-A5",
    ["a321_XP11.acf:1"] = "A321 CFM56-5B3",
    ["a321_XP11.acf:2"] = "A321 PW1130G-JM",
    ["a321_XP11.acf:3"] = "A321 LEAP-1A33",
}
C.engine_sets = C.engine_sets or {
    -- A319 is deliberately absent: its index can change before the engine
    -- package, so automatic transitions can produce confidently wrong labels.
    ["a320_XP11.acf"] = {0, 1, 2, 3},
    ["a321_XP11.acf"] = {0, 1, 2, 3},
}
C.preferred_engines = C.preferred_engines or {
    -- Start the missing geared-turbofan pass as soon as the switch is proven.
    ["a320_XP11.acf"] = 2,
    ["a321_XP11.acf"] = 2,
}
C.manual_engine_sets = C.manual_engine_sets or {
    ["a320_XP11.acf"] = {0, 1, 2, 3},
    ["a321_XP11.acf"] = {0, 1, 2, 3},
}
C.oats = C.oats or {10, 20, 30, 40}
C.flexes = C.flexes or {0, 40, 45, 50, 55, 60, 66, 70, 75}
C.pressure_altitudes = C.pressure_altitudes or {-1000, 0, 2500, 5000, 7500, 10000}
C.stable_polls = C.stable_polls or 2
C.timeout_sec = C.timeout_sec or 90
C.engine_probe_timeout = C.engine_probe_timeout or 10
C.output_directory = C.output_directory or ((SYSTEM_DIRECTORY or "") .. "Output/")
C.toga_mode = C.toga_mode or 3 -- observed in this user's A319 session
C.flex_mode = C.flex_mode or 4 -- verify independently for another aircraft/version

local R = {
    flex = "AirbusFBW/FlexTemp", rating = "AirbusFBW/THRRatingN1",
    epr = "AirbusFBW/THRRatingEPR",
    mode = "AirbusFBW/THRRatingType", temp = "sim/weather/temperature_sealevel_c",
    oat = "sim/weather/temperature_ambient_c", weather = "sim/weather/use_real_weather_bool",
    pressure = "sim/weather/barometer_current_inhg",
    qnh = "sim/weather/barometer_sealevel_inhg",
    ground = "sim/flightmodel/failures/onground_any", speed = "sim/flightmodel/position/groundspeed",
    throttle = "sim/cockpit2/engine/actuators/throttle_ratio",
    pack1 = "AirbusFBW/Pack1Switch", pack2 = "AirbusFBW/Pack2Switch",
    apu = "AirbusFBW/APUBleedSwitch", bleed1 = "AirbusFBW/ENG1BleedSwitch",
    bleed2 = "AirbusFBW/ENG2BleedSwitch", engine = "AirbusFBW/EngineTypeIndex",
    engine_select = "AirbusFBW/EngineType",
    engine_ai = "sim/cockpit2/ice/ice_inlet_heat_on_per_engine",
    wing_ai = "sim/cockpit2/ice/ice_surface_hot_bleed_air_on",
}
local S = {active = false, refs = {}, count = 0, restore = nil, pending_restore = false,
           message = "Ready: Auto Off"}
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
local function ratings()
    local n1, epr = get(R.rating), get(R.epr)
    if not (n1 and n1 >= 10 and n1 <= 120) then n1 = nil end
    if not (epr and epr >= 0.8 and epr <= 3) then epr = nil end
    return n1, epr
end
local function supported_aircraft(name)
    local lower = tostring(name or ""):lower()
    return lower:find("a319", 1, true) or lower:find("a320", 1, true)
        or lower:find("a321", 1, true)
end
local function engine_name(aircraft, index)
    local key = aircraft .. ":" .. tostring(index)
    return C.engine_names[key] or (aircraft:gsub("%.acf$", "") .. ":engine_" .. tostring(index))
end
local function put(path, value, deferred)
    local r = ref(path); if not r or not finite(value) then return false end
    local fn
    if bit(r.t, 4) then fn = XPLMSetDatad
    elseif bit(r.t, 2) then fn = XPLMSetDataf
    elseif bit(r.t, 1) then fn = XPLMSetDatai end
    if type(fn) ~= "function" then return false end
    local ok, err = pcall(fn, r.h, value)
    -- Weather providers can update asynchronously; validate local OAT in tick.
    if deferred then return ok end
    local actual = get(path)
    return ok and actual ~= nil and math.abs(actual - value) < 0.02
end
local function tell(message)
    S.message = message
    if type(logMsg) == "function" then logMsg("[ToLiss Rating Logger] " .. message) end
end
local function pa()
    local p = get(R.pressure)
    return p and p > 0 and p < 40 and 145366.45 * (1 - (p / 29.92126) ^ 0.190263) or nil
end
local function pressure_for_pa(altitude_ft)
    return 29.92126 * (1 - altitude_ft / 145366.45) ^ (1 / 0.190263)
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
    if tostring(AIRCRAFT_FILENAME or "unknown") == S.aircraft then
        ok = put(R.flex, S.restore.flex) and ok
        if not S.manual_engine_mode then
            local selected = put(R.engine_select, S.restore.engine, true)
            local restored_engine = get(R.engine)
            ok = selected and restored_engine ~= nil and math.abs(restored_engine - S.restore.engine) < 0.01 and ok
        end
    end
    ok = put(R.temp, S.restore.temp) and ok
    ok = put(R.qnh, S.restore.qnh, true) and ok
    ok = put(R.weather, S.restore.weather) and ok
    local restored_qnh = get(R.qnh)
    ok = restored_qnh ~= nil and math.abs(restored_qnh - S.restore.qnh) < 0.01 and ok
    if ok then S.restore = nil; S.pending_restore = false
    else S.pending_restore = true; tell("Restore incomplete: retry Stop; check original values in Log.txt") end
    return ok
end
function toliss_rating_stop(reason)
    S.active = false
    S.restore_deadline = os.time() + 30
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
    local base = C.output_directory .. "Toliss_Rating_" .. os.date("!%Y%m%dT%H%M%SZ")
    for i = 1, 999 do
        local name = base .. "_" .. i .. ".csv"
        local exists = io.open(name, "r")
        if exists then exists:close()
        else
            local f = io.open(name, "w"); if not f then return nil end
            local wrote = f:write(line({"alt_ft", "temp_c", "engine", "n1_ref", "epr", "flex_c"}))
            local closed = f:close()
            if wrote and closed then return name end
            return nil
        end
    end
end
local next_point
local function start_engine_pass(index)
    S.engine_index = index; S.engine_label = engine_name(S.aircraft, index)
    S.waiting_engine = false; S.probing = false; S.altitude_pos = 0; S.index = #S.plan
    S.start_context = context()
    tell("Starting full altitude pass for " .. S.engine_label .. " at PA -1000")
    next_point()
end
local function next_engine_probe()
    S.probe_pos = S.probe_pos + 1
    if S.probe_pos > #S.probe_candidates then
        S.probing = false
        if S.probe_startup then
            tell("Startup engine scan finished; running selected engine regardless of probe result")
            start_engine_pass(S.engine_index)
            return
        end
        S.waiting_engine = true; S.wait_engine_baseline = get(R.engine)
        S.switch_stable = 0; S.switch_last_n1 = nil; S.switch_last_epr = nil
        tell("No remaining engine auto-swapped; manually change to an uncaptured engine")
        return
    end
    S.target_engine = S.probe_candidates[S.probe_pos]
    local edge = tostring(S.engine_index) .. ">" .. tostring(S.target_engine)
    S.probe_attempts[edge] = true
    S.probe_baseline_n1, S.probe_baseline_epr = ratings()
    S.switch_stable = 0; S.switch_last_n1 = nil; S.switch_last_epr = nil
    S.deadline = os.time() + C.engine_probe_timeout; S.probing = true
    if not put(R.engine_select, S.target_engine, true) then
        tell("Skipping " .. engine_name(S.aircraft, S.target_engine) .. ": selector write failed")
        next_engine_probe(); return
    end
    tell("Testing engine change to " .. engine_name(S.aircraft, S.target_engine))
end
local function begin_engine_probes(startup)
    S.probe_candidates = {}
    -- Try uncaptured targets first, high-to-low, then captured engines as bridges.
    for i = #S.engines, 1, -1 do
        local candidate = S.engines[i]
        local edge = tostring(S.engine_index) .. ">" .. tostring(candidate)
        if candidate ~= S.engine_index and not S.completed_engines[candidate]
            and not S.probe_attempts[edge] then
            S.probe_candidates[#S.probe_candidates + 1] = candidate
        end
    end
    for i = #S.engines, 1, -1 do
        local candidate = S.engines[i]
        local edge = tostring(S.engine_index) .. ">" .. tostring(candidate)
        if candidate ~= S.engine_index and S.completed_engines[candidate]
            and not S.probe_attempts[edge] then
            S.probe_candidates[#S.probe_candidates + 1] = candidate
        end
    end
    S.probe_pos = 0; S.probe_startup = startup
    next_engine_probe()
end
next_point = function()
    S.index = S.index + 1
    if S.index > #S.plan then
        S.altitude_pos = S.altitude_pos + 1
        if S.altitude_pos <= #C.pressure_altitudes then
            S.target_pa = C.pressure_altitudes[S.altitude_pos]
            S.pressure_settling = true; S.pressure_stable = 0; S.pressure_adjustments = 0
            S.deadline = os.time() + C.timeout_sec
            tell(S.engine_label .. ": setting PA " .. string.format("%.0f", S.target_pa) ..
                " (altitude " .. S.altitude_pos .. "/" .. #C.pressure_altitudes .. ")")
            return
        end
        S.completed_engines[S.engine_index] = true
        if S.manual_engine_mode then
            local remaining = false
            for _, candidate in ipairs(S.engines) do
                if not S.completed_engines[candidate] then remaining = true end
            end
            if not remaining then
                toliss_rating_stop("Complete: " .. S.count .. " samples saved to " .. S.filename); return
            end
            begin_engine_probes(false)
            return
        end
        S.engine_pos = S.engine_pos + 1
        if S.engine_pos > #S.engines then
            toliss_rating_stop("Complete: " .. S.count .. " samples saved to " .. S.filename); return
        end
        S.target_engine = S.engines[S.engine_pos]
        S.switching = true; S.switch_stable = 0; S.switch_last_n1 = nil; S.switch_last_epr = nil
        S.deadline = os.time() + C.timeout_sec
        if not put(R.engine_select, S.target_engine, true) then
            toliss_rating_stop("Engine selector write failed"); return
        end
        tell("Switching to " .. engine_name(S.aircraft, S.target_engine) ..
            " (engine " .. S.engine_pos .. "/" .. #S.engines .. ")")
        return
    end
    S.point = S.plan[S.index]; S.stable = 0; S.last_n1 = nil; S.last_epr = nil
    S.deadline = os.time() + C.timeout_sec; S.adjustments = 0; S.weather_target = nil
    S.not_before = os.time() + 1 -- allow at least one flight-loop update after FLEX write
    if not put(R.flex, S.point.flex) then toliss_rating_stop("FLEX write did not stick; no further points attempted"); return end
    tell("Point " .. S.index .. "/" .. #S.plan .. ": OAT " .. S.point.oat .. " / FLEX " .. S.point.flex)
end
function toliss_rating_start()
    if S.active then tell("Already running"); return end
    if S.restore then tell("Previous restore pending: use Stop before restarting"); return end
    S.refs = {}
    local aircraft = tostring(AIRCRAFT_FILENAME or "")
    if not supported_aircraft(aircraft) then tell("Load a ToLiss A319, A320 or A321"); return end
    local engine_index = get(R.engine)
    if engine_index == nil then tell("Engine identifier unavailable; nothing recorded"); return end
    local first_n1, first_epr = ratings()
    if not first_n1 and not first_epr then tell("N1 and EPR rating references unavailable; nothing recorded"); return end
    -- Legacy weather writes are intentionally limited to XP11 installations.
    if ref("sim/weather/aircraft/temperature_ambient_deg_c") then
        tell("XP12 weather detected: this first sweep controller supports XP11 weather only"); return
    end
    if get(R.ground) ~= 1 or not get(R.speed) or get(R.speed) > 0.5 then tell("Start parked on the ground"); return end
    for engine = 0, 1 do
        local throttle = get(R.throttle, engine)
        if not throttle or throttle > 0.05 then tell("Put both throttles at idle before Start"); return end
    end
    for _, path in ipairs({R.flex, R.mode, R.temp, R.weather, R.oat, R.qnh, R.engine_select}) do
        if get(path) == nil then tell("Required dataref unavailable: " .. path); return end
    end
    S.start_pa = pa(); if not S.start_pa then tell("Local static pressure unavailable"); return end
    S.aircraft = aircraft; S.engine_index = engine_index; S.start_context = context()
    tell("Session starts with " .. engine_name(aircraft, engine_index) .. " sources=" .. R.rating .. "+" .. R.epr ..
        " aircraft=" .. S.aircraft .. " version=" .. C.toliss_version)
    local setup = {}
    for i = 1, 9 do setup[i] = tostring(S.start_context[i] or "unavailable") end
    tell("Context pack1/pack2/APU/bleed1/bleed2/engineIndex/AI1/AI2/wingAI=" ..
        table.concat(setup, "/") .. "; PA=" .. string.format("%.0f", S.start_pa))
    S.filename = newfile(); if not S.filename then tell("Cannot create sweep CSV"); return end
    S.restore = {flex = get(R.flex), temp = get(R.temp), qnh = get(R.qnh),
        weather = get(R.weather), engine = engine_index}
    tell("Original FLEX=" .. S.restore.flex .. " sea-level temp=" .. S.restore.temp .. " real-weather=" .. S.restore.weather)
    if not put(R.weather, 0) then toliss_rating_stop("Cannot disable real weather"); return end
    S.plan = {}
    for _, oat in ipairs(C.oats) do
        if not finite(oat) or oat < -30 or oat > 54 then toliss_rating_stop("OAT plan outside -30..54C"); return end
        for _, flex in ipairs(C.flexes) do
            if not finite(flex) or flex < 0 or flex > 80 then toliss_rating_stop("Invalid FLEX plan"); return end
            if flex == 0 or flex > oat + 2 then S.plan[#S.plan + 1] = {oat = oat, flex = flex} end
        end
    end
    for _, target in ipairs(C.pressure_altitudes) do
        if not finite(target) or target < -2000 or target > 20000 then
            toliss_rating_stop("PA plan outside -2,000..20,000 ft"); return
        end
    end
    local manual = C.manual_engine_sets[aircraft]
    local supported = C.engine_sets[aircraft]
    S.engines = {}
    S.manual_engine_mode = manual ~= nil
    if manual then
        for _, candidate in ipairs(manual) do S.engines[#S.engines + 1] = candidate end
    elseif supported then
        S.engines[1] = engine_index
        for _, candidate in ipairs(supported) do
            if candidate ~= engine_index then S.engines[#S.engines + 1] = candidate end
        end
    else S.engines[1] = engine_index end
    S.active = true; S.index = #S.plan; S.count = 0
    S.completed_engines = {}; S.probe_attempts = {}
    S.engine_index = engine_index; S.engine_label = engine_name(aircraft, engine_index)
    S.engine_pos = 1; S.altitude_pos = 0
    if S.manual_engine_mode then begin_engine_probes(true) else next_point() end
end
function toliss_rating_tick()
    if not S.active then
        if S.pending_restore and os.time() <= (S.restore_deadline or 0) then
            if restore() then tell("Auto Off; restored starting values") end
        end
        return
    end
    if tostring(AIRCRAFT_FILENAME or "unknown") ~= S.aircraft then toliss_rating_stop("Aircraft changed"); return end
    if get(R.ground) ~= 1 or not get(R.speed) or get(R.speed) > 0.5 then toliss_rating_stop("Aircraft moved"); return end
    for i = 0, 1 do
        local throttle = get(R.throttle, i)
        if not throttle or throttle > 0.05 then toliss_rating_stop("Throttle left idle"); return end
    end
    if S.probing then
        if os.time() > S.deadline then
            tell("Skipping " .. engine_name(S.aircraft, S.target_engine) .. ": automatic change timed out")
            next_engine_probe(); return
        end
        local selected = get(R.engine)
        if selected == nil or math.abs(selected - S.target_engine) > 0.01 then return end
        local n1, epr = ratings(); if not n1 and not epr then return end
        local changed = (n1 and S.probe_baseline_n1 and math.abs(n1 - S.probe_baseline_n1) >= 0.05)
            or (epr and S.probe_baseline_epr and math.abs(epr - S.probe_baseline_epr) >= 0.001)
        if not changed then return end
        local n1_stable = n1 == nil or (S.switch_last_n1 ~= nil and math.abs(n1 - S.switch_last_n1) <= 0.02)
        local epr_stable = epr == nil or (S.switch_last_epr ~= nil and math.abs(epr - S.switch_last_epr) <= 0.0005)
        if n1_stable and epr_stable then S.switch_stable = S.switch_stable + 1 else S.switch_stable = 1 end
        S.switch_last_n1, S.switch_last_epr = n1, epr
        if S.switch_stable < C.stable_polls then return end
        tell("Automatic engine change passed: " .. engine_name(S.aircraft, selected))
        S.engine_index = selected; S.engine_label = engine_name(S.aircraft, selected)
        S.start_context = context(); S.probing = false
        if S.probe_startup and C.preferred_engines[S.aircraft] == selected
            and not S.completed_engines[selected] then
            tell("Preferred engine reached; beginning its pass now")
            start_engine_pass(selected)
        elseif S.probe_startup then
            tell("Startup scan reached " .. S.engine_label .. "; continuing scan")
            begin_engine_probes(true)
        elseif S.completed_engines[selected] then
            tell("Using " .. S.engine_label .. " as a bridge to another engine")
            begin_engine_probes(false)
        else start_engine_pass(selected) end
        return
    end
    if S.waiting_engine then
        local selected = get(R.engine)
        if selected == nil or selected == S.wait_engine_baseline or S.completed_engines[selected] then return end
        local allowed = false
        for _, candidate in ipairs(S.engines) do if selected == candidate then allowed = true end end
        if not allowed then tell("Unrecognized A319 engine index " .. tostring(selected)); return end
        local n1, epr = ratings(); if not n1 and not epr then return end
        local n1_stable = n1 == nil or (S.switch_last_n1 ~= nil and math.abs(n1 - S.switch_last_n1) <= 0.02)
        local epr_stable = epr == nil or (S.switch_last_epr ~= nil and math.abs(epr - S.switch_last_epr) <= 0.0005)
        if n1_stable and epr_stable then S.switch_stable = S.switch_stable + 1 else S.switch_stable = 1 end
        S.switch_last_n1, S.switch_last_epr = n1, epr
        if S.switch_stable < C.stable_polls then return end
        S.engine_index = selected; S.engine_label = engine_name(S.aircraft, selected)
        S.waiting_engine = false; S.altitude_pos = 0; S.index = #S.plan; S.start_context = context()
        tell("Detected manual change to " .. S.engine_label)
        start_engine_pass(selected); return
    end
    if S.pressure_settling then
        if os.time() > S.deadline then toliss_rating_stop("Pressure altitude did not settle"); return end
        local current_pa, qnh, station = pa(), get(R.qnh), get(R.pressure)
        if not current_pa or not qnh or not station then toliss_rating_stop("Pressure reading unavailable"); return end
        if math.abs(current_pa - S.target_pa) > 20 then
            S.pressure_stable = 0; S.pressure_adjustments = S.pressure_adjustments + 1
            if S.pressure_adjustments % 3 == 1 then
                local desired_station = pressure_for_pa(S.target_pa)
                if not put(R.qnh, qnh * desired_station / station, true) then
                    toliss_rating_stop("Pressure setter unavailable"); return
                end
            end
            return
        end
        S.pressure_stable = S.pressure_stable + 1
        if S.pressure_stable < C.stable_polls then return end
        S.pressure_settling = false; S.index = 0
        S.start_context = context(); next_point(); return
    end
    if S.switching then
        if os.time() > S.deadline then toliss_rating_stop("Engine selection did not settle"); return end
        local selected = get(R.engine)
        if selected == nil or math.abs(selected - S.target_engine) > 0.01 then return end
        local n1, epr = ratings()
        if not n1 and not epr then return end
        local n1_stable = n1 == nil or (S.switch_last_n1 ~= nil and math.abs(n1 - S.switch_last_n1) <= 0.02)
        local epr_stable = epr == nil or (S.switch_last_epr ~= nil and math.abs(epr - S.switch_last_epr) <= 0.0005)
        if n1_stable and epr_stable then S.switch_stable = S.switch_stable + 1 else S.switch_stable = 1 end
        S.switch_last_n1, S.switch_last_epr = n1, epr
        if S.switch_stable < C.stable_polls then return end
        S.engine_index = selected; S.engine_label = engine_name(S.aircraft, selected)
        S.start_context = context(); S.switching = false; S.altitude_pos = 0; S.index = #S.plan
        tell("Selected " .. S.engine_label)
        next_point(); return
    end
    local now_context = context()
    for i = 1, 9 do
        if not values_unchanged(now_context[i], S.start_context[i]) then toliss_rating_stop("Engine/bleed/anti-ice settings changed"); return end
    end
    local current_pa = pa()
    if not current_pa or math.abs(current_pa - S.target_pa) > 20 then toliss_rating_stop("Pressure altitude changed"); return end
    if os.time() > S.deadline then toliss_rating_stop("Point timed out: OAT/FLEX/mode did not settle"); return end
    local oat, flex, mode = get(R.oat), get(R.flex), get(R.mode)
    local n1, epr = ratings()
    if not oat or not flex or (not n1 and not epr) or not mode then toliss_rating_stop("Required live reading unavailable"); return end
    if math.abs(oat - S.point.oat) > 0.1 then
        S.stable = 0; S.adjustments = S.adjustments + 1
        -- Offset the sea-level temperature by the measured local OAT error;
        -- wait three polls between corrections for X-Plane weather to respond.
        if S.adjustments % 3 == 1 then
            local sl = get(R.temp)
            -- Do not compound corrections while a previous weather write is pending.
            if S.weather_target and sl and math.abs(sl - S.weather_target) > 0.1 then
                return -- timeout reports a provider rejecting or overriding weather
            end
            if not sl then toliss_rating_stop("Weather reading unavailable"); return end
            S.weather_target = sl + S.point.oat - oat
            if not put(R.temp, S.weather_target, true) then
                toliss_rating_stop("Weather setter unavailable"); return
            end
        end
        return
    end
    local expected_mode = S.point.flex == 0 and C.toga_mode or C.flex_mode
    if math.abs(flex - S.point.flex) > 0.1 or mode ~= expected_mode then S.stable = 0; return end
    if os.time() < S.not_before then return end
    local n1_stable = n1 == nil or (S.last_n1 ~= nil and math.abs(n1 - S.last_n1) <= 0.02)
    local epr_stable = epr == nil or (S.last_epr ~= nil and math.abs(epr - S.last_epr) <= 0.0005)
    if n1_stable and epr_stable then S.stable = S.stable + 1 else S.stable = 1 end
    S.last_n1, S.last_epr = n1, epr
    if S.stable < C.stable_polls then return end
    local row = {string.format("%.0f", current_pa), string.format("%.1f", oat), S.engine_label,
        n1 and string.format("%.1f", n1) or "", epr and string.format("%.3f", epr) or "",
        S.point.flex == 0 and "TOGA" or string.format("%.0f", flex)}
    local f = io.open(S.filename, "a")
    if not f then toliss_rating_stop("CSV append failed"); return end
    local wrote = f:write(line(row)); local closed = f:close()
    if not wrote or not closed then toliss_rating_stop("CSV write failed"); return end
    tell("Saved N1ref=" .. row[4] .. " EPR=" .. row[5] .. " at PA " .. row[1] ..
        " OAT " .. row[2] .. " FLEX " .. row[6])
    S.count = S.count + 1; next_point()
end
function toliss_rating_draw()
    if type(draw_string) == "function" then draw_string(20, 100, "Rating Logger: " .. S.message) end
end
add_macro("ToLiss Rating Logger: Auto On", "toliss_rating_start()")
add_macro("ToLiss Rating Logger: Auto Off", "toliss_rating_stop()")
create_command("FlyWithLua/TolissRating/auto_on", "Start parked idle rating sweep", "toliss_rating_start()", "", "")
create_command("FlyWithLua/TolissRating/auto_off", "Stop N1 sweep and restore", "toliss_rating_stop()", "", "")
do_often("toliss_rating_tick()")
do_every_draw("toliss_rating_draw()")
do_on_exit("toliss_rating_stop('Lua exiting')")

