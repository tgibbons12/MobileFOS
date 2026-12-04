-- Run: lua test_toliss_n1_logger.lua LOGGER_PATH TEMP_OUTPUT_DIRECTORY
local logger, output = arg[1], arg[2]
local function expect(test, message) if not test then error(message or "assertion failed") end end
SYSTEM_DIRECTORY = output .. "/"
AIRCRAFT_FILENAME = 'ToLiss,"A319".acf'
SCREEN_HEIGHT = 900
local database = {
    ["AirbusFBW/FlexTemp"] = {kind = 2, value = 50},
    ["AirbusFBW/THRRatingN1"] = {kind = 8, value = {[0] = 93.2, [1] = 93.4}},
    ["AirbusFBW/ENGTLASettingN1"] = {kind = 2, value = 93.2},
    ["AirbusFBW/THRRatingType"] = {kind = 1, value = 3},
    ["AirbusFBW/EngineType"] = {kind = 1, value = 0},
    ["sim/weather/aircraft/temperature_ambient_deg_c"] = {kind = 2, value = 20},
    ["sim/weather/temperature_ambient_c"] = {kind = 2, value = 21},
    ["sim/weather/barometer_current_inhg"] = {kind = 2, value = 29.92126},
    ["sim/flightmodel/position/elevation"] = {kind = 4, value = 123},
    ["sim/cockpit2/ice/ice_inlet_heat_on_per_engine"] = {kind = 16, value = {[0] = 1, [1] = 0}},
    ["sim/flightmodel/engine/ENGN_N1_"] = {kind = 8, value = {[0] = 22, [1] = 23}},
}
local captures, logs = {}, {}
TOLISS_N1_CONFIG = {output_directory = output .. "/", aircraft_label = "A319",
    engine_label = "CFM56-5B6", toliss_version = "test", stable_ticks = 3}
function XPLMFindDataRef(name) return database[name] end
function XPLMGetDataRefTypes(ref) return ref.kind end
function XPLMGetDataf(ref) expect(ref.kind == 2, "wrong float getter"); return ref.value end
function XPLMGetDatad(ref) expect(ref.kind == 4, "wrong double getter"); return ref.value end
function XPLMGetDatai(ref) expect(ref.kind == 1, "wrong int getter"); return ref.value end
function XPLMGetDatavf(ref, offset, count)
    expect(ref.kind == 8 and count == 1, "wrong float array API")
    return {[offset] = ref.value[offset]}
end
function XPLMGetDatavi(ref, offset, count)
    expect(ref.kind == 16 and count == 1, "wrong int array API")
    return {[offset] = ref.value[offset]}
end
function logMsg(message) logs[#logs + 1] = message end
function add_macro(name, command) captures[name] = command end
function create_command(name, description, begin_command) captures[name] = begin_command end
function do_often(command) expect(command == "toliss_n1_tick()") end
function do_every_draw(command) expect(command == "toliss_n1_draw()") end
function draw_string() end
-- Any simulator setter use would fail this read-only mock.
dofile(logger)
expect(captures["FlyWithLua/TolissN1/capture"] ~= nil)
toliss_n1_tick()
toliss_n1_capture() -- manual captures before stability are retained as unsettled
toliss_n1_toggle_auto()
toliss_n1_tick(); toliss_n1_tick(); toliss_n1_tick()
toliss_n1_tick() -- identical state must not be saved twice
database["AirbusFBW/FlexTemp"].value = 55
toliss_n1_tick(); toliss_n1_tick(); toliss_n1_tick()
TOLISS_N1_CONFIG.verified_limit_ref = "AirbusFBW/THRRatingN1"
TOLISS_N1_CONFIG.verified_limit_index = 1
toliss_n1_capture()
database["sim/weather/aircraft/temperature_ambient_deg_c"] = nil
-- Force cache refresh and verify fallback without poisoning simulator state.
toliss_n1_diagnostics()
database["AirbusFBW/FlexTemp"].value = 60
toliss_n1_capture() -- changed state must not inherit stale stability
-- Discovery should retry missing refs if they register after the script loads.
database["toliss_airbus/performance/flextemp"] = {kind = 2, value = 60}
toliss_n1_capture()
AIRCRAFT_FILENAME = "OtherAircraft.acf"
toliss_n1_tick() -- stops auto and clears manually confirmed identities
toliss_n1_capture()
toliss_n1_draw()
TOLISS_N1_CONFIG.output_directory = output .. "/nonexistent/"
AIRCRAFT_FILENAME = "ThirdAircraft.acf"
toliss_n1_tick()
toliss_n1_capture() -- output failure is reported instead of stopping Lua
expect(logs[#logs]:find("Cannot create CSV", 1, true) ~= nil)
print("Lua logger mock passed")
