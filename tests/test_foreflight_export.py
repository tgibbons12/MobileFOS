"""ForeFlight export carries planning data without selecting an aircraft."""
from pathlib import Path
from unittest.mock import patch

import simbrief_ofp


class Response:
    text = """<OFP><params><units>lbs</units></params>
      <general><flight_number>1657</flight_number><route>DCT DAG J100 TCC DCT</route>
        <stepclimb_string>KLAX/0320/DAG/0340/ABC/0350/TCC/0360</stepclimb_string>
        <cruise_tas>461</cruise_tas><initial_altitude>32000</initial_altitude></general>
      <origin><icao_code>KLAX</icao_code></origin>
      <destination><icao_code>KDFW</icao_code></destination>
      <aircraft><reg>N104NC</reg></aircraft>
      <fuel><avg_fuel_flow>6281</avg_fuel_flow></fuel>
      <times><est_out>1791842700</est_out><sched_out>1791840000</sched_out></times>
      <navlog>
        <fix><ident>DAG</ident><via_airway>DCT</via_airway></fix>
        <fix><ident>ABC</ident><via_airway>J100</via_airway></fix>
        <fix><ident>TCC</ident><via_airway>J100</via_airway></fix>
      </navlog>
    </OFP>"""

    def raise_for_status(self):
        return None


with patch.object(simbrief_ofp.requests, "get", return_value=Response()):
    fields = simbrief_ofp.fetch_ofp_leg_fields("pilot")

assert fields["route"] == "DCT DAG J100 TCC DCT"
assert fields["foreflight_route"] == "DCT DAG/F340 J100 ABC/F350 J100 TCC/F360 DCT"
assert fields["cruise_tas"] == "461"
assert fields["avg_fuel_flow"] == "6281"
assert fields["fuel_flow_units"] == "pph"
assert fields["cruise_altitude"] == "32000"
assert fields["tail_number"] == "N104NC"
assert fields["etd_zulu"] == "20261012T22:05:00Z"

source = (Path(__file__).parents[1] / "server.py").read_text()
assert "[LEG_ORIGIN, LEG_FORE_FLIGHT_ROUTE || LEG_ROUTE, LEG_DESTINATION]" in source
expected = (
    "if(numeric(LEG_CRUISE_TAS)) parts.push(String(LEG_CRUISE_TAS).trim() + 'kts');",
    "if(numeric(LEG_AVG_FUEL_FLOW)) parts.push(String(LEG_AVG_FUEL_FLOW).trim() + flowUnits);",
    "if(numeric(LEG_CRUISE_ALTITUDE)) parts.push(String(LEG_CRUISE_ALTITUDE).trim() + 'ft');",
    "if(/^\\d{8}T\\d{2}:\\d{2}:\\d{2}Z$/.test(etd)) parts.push(etd);",
)
positions = [source.index(line) for line in expected]
assert positions == sorted(positions)
export_function = source[source.index("function exportToForeFlight(){"):source.index("// ---------------------------------------------------------------------------", source.index("function exportToForeFlight(){"))]
assert "parts.push(tail)" not in export_function
print("ForeFlight export includes route, performance and ETD without registration.")
