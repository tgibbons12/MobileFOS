-- Offline SDK mock: lua tests/lua/test_toliss_n1_sweep.lua /tmp/output-directory/
local output = assert(arg[1], "output directory required")
local original_time = os.time
local clock = 1000
os.time = function() return clock end
local values, writes, messages = {}, {}, {}
local blocked, stuck_mode = false, false
local flex = "AirbusFBW/FlexTemp"
local temp = "sim/weather/temperature_sealevel_c"
local oat = "sim/weather/temperature_ambient_c"
local weather = "sim/weather/use_real_weather_bool"
local rating = "AirbusFBW/THRRatingN1"
local mode = "AirbusFBW/THRRatingType"
local throttle = "sim/cockpit2/engine/actuators/throttle_ratio"
function XPLMFindDataRef(path) return values[path] ~= nil and path or nil end
function XPLMGetDataRefTypes(path) return type(values[path]) == "table" and 8 or 2 end
function XPLMGetDataf(path) return values[path] end
function XPLMGetDatavf(path, offset) return {[offset] = values[path][offset]} end
function XPLMSetDataf(path, value)
    assert(path == flex or path == temp or path == weather, "unexpected write: " .. path)
    writes[#writes + 1] = path
    if path == flex and blocked then return end
    values[path] = value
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
AIRCRAFT_FILENAME = "a319_XP11.acf"
TOLISS_N1_SWEEP_CONFIG = {oats = {10, 30}, flexes = {0, 50, 66},
    stable_polls = 3, timeout_sec = 10, output_directory = output}
local function reset()
    values = {[flex] = 45, [temp] = 18, [oat] = 18, [weather] = 1,
        [rating] = 87, [mode] = 4, [throttle] = {[0] = 0, [1] = 0},
        ["sim/weather/barometer_current_inhg"] = 29.92126,
        ["sim/flightmodel/failures/onground_any"] = 1,
        ["sim/flightmodel/position/groundspeed"] = 0}
    blocked = false; stuck_mode = false; writes = {}; messages = {}
end
local function restored()
    assert(values[flex] == 45 and values[temp] == 18 and values[weather] == 1,
        "starting settings not restored")
end
reset()
dofile("scripts/flywithlua/Toliss_N1_Sweep.lua")
toliss_n1_sweep_start()
for i = 1, 60 do clock = clock + 1; toliss_n1_sweep_tick() end
restored()
assert(messages[#messages]:find("Complete: 6 samples"), messages[#messages])
local name = assert(messages[#messages]:match("saved to (.-); restored"))
local f = assert(io.open(name)); local rows = 0
for row in f:lines() do
    rows = rows + 1
    local commas = select(2, row:gsub(",", ""))
    assert(commas == 22, "wrong CSV column count")
end
f:close(); assert(rows == 7, "expected header plus six captures")
reset(); toliss_n1_sweep_start(); toliss_n1_sweep_tick(); toliss_n1_sweep_stop(); restored()
reset(); values[throttle][0] = .5; toliss_n1_sweep_start()
assert(#writes == 0, "non-idle start wrote datarefs")
reset(); stuck_mode = true; toliss_n1_sweep_start()
for i = 1, 20 do clock = clock + 1; toliss_n1_sweep_tick() end
restored(); assert(messages[#messages]:find("timed out"))
reset(); blocked = true; toliss_n1_sweep_start(); restored()
assert(messages[#messages]:find("FLEX write did not stick"))
reset(); toliss_n1_sweep_start(); values[throttle][1] = .2
toliss_n1_sweep_tick(); restored()
assert(messages[#messages]:find("Throttle left idle"))
os.time = original_time
print("PASS: six-point capture, CSV shape, restoration, stop, idle guard, timeout, rejected FLEX and throttle abort")
