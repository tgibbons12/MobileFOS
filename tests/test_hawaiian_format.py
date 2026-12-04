import tempfile
from pathlib import Path

from pypdf import PdfReader

import MASTERLOG_Hawaiian
import release_engine


SAMPLE_XML = """<OFP>
<params><time_generated>1701349140</time_generated></params>
<general><release>1</release><icao_airline>HAL</icao_airline><flight_number>105</flight_number><initial_altitude>14000</initial_altitude><cruise_tas>391</cruise_tas><route>MAUI5 OGG DCT LNY JULLE5</route><costindex>40</costindex><avg_wind_dir>236</avg_wind_dir><avg_wind_spd>35</avg_wind_spd><avg_wind_comp>-20</avg_wind_comp><avg_temp_dev>11</avg_temp_dev><route_distance>105</route_distance><dx_rmk>OGG DEP GATE 17</dx_rmk><dx_phone>808-555-0100</dx_phone></general>
<origin><icao_code>PHOG</icao_code><iata_code>OGG</iata_code><metar>PHOG METAR SAMPLE</metar><taf>PHOG TAF SAMPLE</taf></origin>
<destination><icao_code>PHNL</icao_code><iata_code>HNL</iata_code><metar>PHNL METAR SAMPLE</metar><taf>PHNL TAF SAMPLE</taf></destination>
<alternate><icao_code>PHKO</icao_code><route>PHNL PALAY3 LNY VECKI9 PHKO</route><metar>PHKO METAR SAMPLE</metar><taf>PHKO TAF SAMPLE</taf></alternate>
<aircraft><icaocode>B712</icaocode><reg>N494HA</reg><fin>494</fin><equip>SDE1E2E3GIRWYZ/LB1</equip></aircraft>
<atc><section18>PBN/A1B1C1D1O1S1 DOF/231130 REG/N494HA</section18></atc>
<fuel><taxi>200</taxi><enroute_burn>2149</enroute_burn><contingency>0</contingency><alternate_burn>2601</alternate_burn><reserve>4473</reserve><extra>1060</extra><min_takeoff>9223</min_takeoff><plan_ramp>10600</plan_ramp><plan_landing>8251</plan_landing></fuel>
<times><sched_out>1701360000</sched_out><sched_in>1701364980</sched_in><est_time_enroute>1380</est_time_enroute><taxi_out>480</taxi_out><taxi_in>600</taxi_in><reserve_time>2700</reserve_time><contfuel_time>0</contfuel_time><extrafuel_time>1320</extrafuel_time><endurance>4920</endurance></times>
<weights><est_zfw>100500</est_zfw><est_tow>110783</est_tow><est_ramp>111100</est_ramp><payload>31420</payload></weights>
<crew><cpt>JANE CAPTAIN</cpt><fo>JOHN FIRST</fo><dx>DANA DISPATCH</dx></crew>
</OFP>"""


def test_hawaiian_format_is_selectable_and_has_brief_furniture():
    assert release_engine.OFP_FORMATS["hawaiian"] == "MASTERLOG_Hawaiian"
    assert release_engine.OFP_FORMAT_LABELS["hawaiian"] == "Hawaiian"

    with tempfile.TemporaryDirectory() as tmpdir:
        output = Path(tmpdir) / "hawaiian-release.pdf"
        lines = ["RELEASE CREATED AT: 1459Z/30NOV23"] + [
            f"LINE {number:02d} SAMPLE RELEASE DATA" for number in range(70)
        ]
        MASTERLOG_Hawaiian.save_as_pdf(str(output), "\n".join(lines))
        reader = PdfReader(str(output))
        assert len(reader.pages) == 2
        first = reader.pages[0].extract_text() or ""
        second = reader.pages[1].extract_text() or ""
        assert "HAWAIIAN AIRLINES BRIEF PAGE 1 OF 2" in first
        assert "PAGE 1 OF 2" in first
        assert "HAWAIIAN AIRLINES BRIEF PAGE 2 OF 2" in second
        assert "LINE 69 SAMPLE RELEASE DATA" in second
        assert float(reader.pages[0].mediabox.height) > float(reader.pages[0].mediabox.width)


def test_hawaiian_release_uses_hawaiian_packet_structure():
    text = MASTERLOG_Hawaiian.build_hawaiian_release_text(
        SAMPLE_XML,
        "[TPS_START]\nRWY FLP A/C EPR V1 VR V2 EXT AT MTOW\n"
        "02 13 ON 1.40 133 137 142 147 37C 111.8A",
    )
    assert "RELEASE CREATED AT:" in text
    assert "VER 1" in text
    assert "-IFR HAL0105 /30 494/N494HA     OGG  HNL" in text
    assert "RAMP FUEL            10600" in text
    assert "WIND AND COMPONENT SUMMARY" in text
    assert "DELAY/CONT FUEL BREAK DOWN" in text
    assert "AERODATA REMARKS:" in text
    assert "[PERFORMANCE_INSERT]" in text
    assert "TLR-2 SEQ-SIMBRIEF" not in text
    assert "AVG      236/035" in text
    assert "GND08/10" in text
    assert "SKD1600/1723" in text
    assert "DIR/COMP 236/M020 AVG TD P11" in text
    assert "TAKEOFF RUNWAY CONDITION DRY" in text
    assert "DISPATCHER: DANA DISPATCH" in text
    assert "PHONE: 808-555-0100" in text
    assert "CAPT: JANE CAPTAIN" in text
    assert "F/O: JOHN FIRST" in text
    assert "DEPARTURE WEATHER" in text
    assert "NOTAMS PHOG" in text


if __name__ == "__main__":
    test_hawaiian_format_is_selectable_and_has_brief_furniture()
    test_hawaiian_release_uses_hawaiian_packet_structure()
    print("Hawaiian release format renders fixed-width portrait brief pages.")

