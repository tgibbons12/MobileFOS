-- Offline SDK mock: lua tests/lua/test_toliss_rating.lua /tmp/output-directory/
local output = assert(arg[1], "output directory required")
local original_time = os.time
local clock = 1000
os.time = function() return clock end
local values, writes, messages = {}, {}, {}
local blocked, blocked_engine, stuck_mode = false, false, false
local delayed_weather, pending_temp = false, nil
local flex = "AirbusFBW/FlexTemp"
local temp = "sim/weather/temperature_sealevel_c"
local oat = "sim/weather/temperature_ambient_c"
local weather = "sim/weather/use_real_weather_bool"
local rating = "AirbusFBW/THRRatingN1"
local epr = "AirbusFBW/THRRatingEPR"
local mode = "AirbusFBW/THRRatingType"
local engine_select = "AirbusFBW/EngineType"
local engine_index = "AirbusFBW/EngineTypeIndex"
local qnh = "sim/weather/barometer_sealevel_inhg"
local station_pressure = "sim/weather/barometer_current_inhg"
local throttle = "sim/cockpit2/engine/actuators/throttle_ratio"
function XPLMFindDataRef(path) return values[path] ~= nil and path or nil end
function XPLMGetDataRefTypes(path) return type(values[path]) == "table" and 8 or 2 end
function XPLMGetDataf(path) return values[path] end
function XPLMGetDatavf(path, offset) return {[offset] = values[path][offset]} end
function XPLMSetDataf(path, value)
    assert(path == flex or path == temp or path == weather or path == engine_select or path == qnh,
        "unexpected write: " .. path)
    writes[#writes + 1] = path
    if path == flex and blocked then return end
    if path == engine_select and blocked_engine then return end
    if path == temp and delayed_weather then pending_temp = value; return end
    values[path] = value
    if path == engine_select then values[engine_index] = value end
    if path == qnh then values[station_pressure] = value end
    if path == temp then values[oat] = value end
    if path == flex and not stuck_mode then values[mode] = value == 0 and 3 or 4 end
    values[rating] = 90 + values[oat] * .1 - values[flex] * .02
end
function logMsg(s) messages[#messages + 1] = s end
function add_macro() end
function create_command() end
function do_often() end
function do_every_draw() end
function do_on_exit() end
AIRCRAFT_FILENAME = "a321_XP11.acf"
TOLISS_RATING_CONFIG = {oats = {10, 30}, flexes = {0, 50, 66},
    pressure_altitudes = {0},
    engine_sets = {["a319_XP11.acf"] = {0}, ["a320_XP11.acf"] = {0},
        ["a321_XP11.acf"] = {0}},
    manual_engine_sets = {},
    stable_polls = 2, timeout_sec = 10, output_directory = output}
local function reset()
    values = {[flex] = 45, [temp] = 18, [oat] = 18, [weather] = 1,
        [rating] = 87, [mode] = 4, [throttle] = {[0] = 0, [1] = 0},
        [engine_index] = 0, [engine_select] = 0,
        [station_pressure] = 29.92126, [qnh] = 29.92126,
        ["sim/flightmodel/failures/onground_any"] = 1,
        ["sim/flightmodel/position/groundspeed"] = 0}
    blocked = false; blocked_engine = false; stuck_mode = false; writes = {}; messages = {}
end
local function restored()
    assert(values[flex] == 45 and values[temp] == 18 and values[weather] == 1,
        "starting settings not restored: flex=" .. tostring(values[flex]) ..
        " temp=" .. tostring(values[temp]) .. " weather=" .. tostring(values[weather]))
    assert(math.abs(values[qnh] - 29.92126) < 0.001, "starting pressure not restored")
end
reset()
dofile("scripts/flywithlua/Toliss_Rating_Logger.lua")
toliss_rating_start()
for i = 1, 60 do clock = clock + 1; toliss_rating_tick() end
restored()
assert(messages[#messages]:find("Complete: 6 samples"), messages[#messages])
local name = assert(messages[#messages]:match("saved to (.-); restored"))
local f = assert(io.open(name)); local rows = 0
for row in f:lines() do
    rows = rows + 1
    local commas = select(2, row:gsub(",", ""))
    assert(commas == 5, "wrong CSV column count")
end
f:close(); assert(rows == 7, "expected header plus six captures")
reset(); toliss_rating_start(); toliss_rating_tick(); toliss_rating_stop(); restored()
reset(); values[throttle][0] = .5; toliss_rating_start()
assert(#writes == 0, "non-idle start wrote datarefs")
reset(); stuck_mode = true; toliss_rating_start()
for i = 1, 20 do clock = clock + 1; toliss_rating_tick() end
restored(); assert(messages[#messages]:find("timed out"))
reset(); blocked = true; toliss_rating_start()
for i = 1, 4 do clock = clock + 1; toliss_rating_tick() end
restored()
assert(messages[#messages]:find("FLEX write did not stick"))
reset(); toliss_rating_start(); values[throttle][1] = .2
toliss_rating_tick(); restored()
assert(messages[#messages]:find("Throttle left idle"))
-- A setter whose readback does not change until the following flight-loop tick.
reset(); delayed_weather = true
TOLISS_RATING_CONFIG.oats = {10}; TOLISS_RATING_CONFIG.flexes = {0}
toliss_rating_start()
for i = 1, 9 do
    if pending_temp then values[temp] = pending_temp; values[oat] = pending_temp; pending_temp = nil end
    clock = clock + 1; toliss_rating_tick()
end
-- Restore may itself be asynchronous: retry Auto Off after the provider applies it.
if pending_temp then values[temp] = pending_temp; values[oat] = pending_temp; pending_temp = nil end
delayed_weather = false; toliss_rating_stop(); restored()
-- Direct EPR must be used, even when the N1-named ref holds normalized 100.
reset()
values[epr] = 1.601; values[rating] = 100; toliss_rating_start()
for i = 1, 10 do clock = clock + 1; toliss_rating_tick(); values[rating] = 100 end
local normalized_name
for _, msg in ipairs(messages) do normalized_name = msg:match("saved to (.-); restored") or normalized_name end
local norm = assert(io.open(assert(normalized_name)))
local header = norm:read("*l"); local captured = assert(norm:read("*l")); norm:close()
assert(header == '"alt_ft","temp_c","engine","n1_ref","epr","flex_c"')
assert(captured == '"0","10.0","A321 IAE V2533-A5","100.0","1.601","TOGA"', captured)
-- Missing or wrong-scale EPR is blank while a valid N1 ref is retained.
reset(); values[epr] = 100; toliss_rating_start()
for i = 1, 10 do clock = clock + 1; toliss_rating_tick() end
local n1_name
for _, msg in ipairs(messages) do n1_name = msg:match("saved to (.-); restored") or n1_name end
local n1_file = assert(io.open(assert(n1_name))); n1_file:read("*l")
local n1_row = assert(n1_file:read("*l")); n1_file:close()
assert(n1_row == '"0","10.0","A321 IAE V2533-A5","91.0","","TOGA"', n1_row)
-- Supported aircraft-specific engine mappings are exact; shared-code slots stay raw.
local expected_names = {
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
for key, expected in pairs(expected_names) do assert(TOLISS_RATING_CONFIG.engine_names[key] == expected) end
assert(TOLISS_RATING_CONFIG.engine_names["a319_XP11.acf:2"] == nil)
assert(TOLISS_RATING_CONFIG.manual_engine_sets["a319_XP11.acf"] == nil)
assert(TOLISS_RATING_CONFIG.preferred_engines["a320_XP11.acf"] == 2)
assert(TOLISS_RATING_CONFIG.preferred_engines["a321_XP11.acf"] == 2)
-- One Auto On cycles configured engines, labels every row and restores the starting engine.
reset(); AIRCRAFT_FILENAME = "a321_XP11.acf"
TOLISS_RATING_CONFIG.oats = {10}; TOLISS_RATING_CONFIG.flexes = {0}
TOLISS_RATING_CONFIG.engine_sets["a321_XP11.acf"] = {0, 1, 2, 3}
toliss_rating_start()
for i = 1, 40 do clock = clock + 1; toliss_rating_tick() end
restored(); assert(values[engine_index] == 0, "starting engine not restored")
local cycled_name
for _, msg in ipairs(messages) do cycled_name = msg:match("saved to (.-); restored") or cycled_name end
local cycled = assert(io.open(assert(cycled_name))); cycled:read("*l")
local labels = {}; for row in cycled:lines() do labels[row:match('^"[^"]+","[^"]+","([^"]+)"')] = true end
cycled:close()
assert(labels["A321 IAE V2533-A5"] and labels["A321 CFM56-5B3"] and
    labels["A321 PW1130G-JM"] and labels["A321 LEAP-1A33"])
-- PA offsets are measured, logged and restored rather than inferred from the target.
reset(); TOLISS_RATING_CONFIG.engine_sets["a321_XP11.acf"] = {0}
TOLISS_RATING_CONFIG.pressure_altitudes = {0, 5000}; toliss_rating_start()
for i = 1, 40 do clock = clock + 1; toliss_rating_tick() end
restored()
local altitude_name
for _, msg in ipairs(messages) do altitude_name = msg:match("saved to (.-); restored") or altitude_name end
local altitude_file = assert(io.open(assert(altitude_name))); altitude_file:read("*l")
local altitudes = {}; for row in altitude_file:lines() do altitudes[row:match('^"([^"]+)"')] = true end
altitude_file:close(); assert(altitudes["0"] and altitudes["5000"])
-- A failed startup probe still begins the selected engine at -1000.
reset(); AIRCRAFT_FILENAME = "a319_XP11.acf"; blocked_engine = true
TOLISS_RATING_CONFIG.pressure_altitudes = {-1000}
TOLISS_RATING_CONFIG.manual_engine_sets["a319_XP11.acf"] = {0, 1}
toliss_rating_start()
for i = 1, 12 do clock = clock + 1; toliss_rating_tick() end
local scan_finished = false
for _, msg in ipairs(messages) do if msg:find("scan finished") then scan_finished = true end end
assert(scan_finished, messages[#messages])
toliss_rating_stop(); restored()
-- All A319/A320/A321 filenames are accepted, unrelated aircraft are refused.
reset(); AIRCRAFT_FILENAME = "a319_XP11.acf"; toliss_rating_start(); toliss_rating_stop(); restored()
reset(); AIRCRAFT_FILENAME = "a320_XP11.acf"; toliss_rating_start(); toliss_rating_stop(); restored()
reset(); AIRCRAFT_FILENAME = "b738.acf"; toliss_rating_start(); assert(#writes == 0)
assert(messages[#messages]:find("Load a ToLiss A319, A320 or A321"))
os.time = original_time
print("PASS: six-column simultaneous N1/EPR, full supported engine mapping, dense grid, fast capture and restoration")

