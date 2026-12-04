import subprocess
import tempfile
import xml.etree.ElementTree as ET

from release_engine import MASTERLOG


def _etops_root():
    return ET.fromstring(
        """
        <OFP>
          <general><is_etops>1</is_etops><release>1.0</release>
            <icao_airline>NAC</icao_airline><flight_number>484</flight_number>
            <cont_rule>5</cont_rule></general>
          <origin><icao_code>KLAX</icao_code></origin>
          <destination><icao_code>PHLI</icao_code></destination>
          <params><time_generated>1791884908</time_generated></params>
          <times><sched_out>1791884908</sched_out></times>
          <etops>
            <rule>180</rule><rule_distance>1169.858242308</rule_distance>
            <scenario_string>1EO AUTO DCP+</scenario_string>
            <suitable_airport><icao_code>KSFO</icao_code>
              <suitability_start>2026-10-13T22:06:00Z</suitability_start>
              <suitability_end>2026-10-14T03:08:00Z</suitability_end>
            </suitable_airport>
            <suitable_airport><icao_code>PHTO</icao_code>
              <suitability_start>2026-10-14T01:08:00Z</suitability_start>
              <suitability_end>2026-10-14T03:08:00Z</suitability_end>
            </suitable_airport>
            <entry><pos_lat_fix>32.4433</pos_lat_fix><pos_long_fix>-127.185</pos_long_fix>
              <fuel_reqd>34521</fuel_reqd><elapsed_time>4080</elapsed_time>
              <div_airport><icao_code>KSFO</icao_code><distance>390</distance><fl>100</fl>
                <avg_wind_comp>-19</avg_wind_comp><avg_temp_dev>14</avg_temp_dev>
                <div_altitude>10000</div_altitude><burn>7224</burn>
                <fuel_reqd>9476</fuel_reqd><eet>4260</eet></div_airport>
            </entry>
            <equal_time_point><pos_lat_fix>28.81</pos_lat_fix><pos_long_fix>-139.1283</pos_long_fix>
              <fuel_reqd>25709</fuel_reqd><elapsed_time>9180</elapsed_time>
              <div_airport><icao_code>KSFO</icao_code><distance>992</distance><fl>100</fl>
                <avg_wind_comp>-9</avg_wind_comp><avg_temp_dev>15</avg_temp_dev>
                <div_altitude>10000</div_altitude><burn>18362</burn>
                <fuel_reqd>20300</fuel_reqd><eet>10020</eet></div_airport>
              <div_airport><icao_code>PHTO</icao_code><distance>1027</distance><fl>100</fl>
                <avg_wind_comp>3</avg_wind_comp><avg_temp_dev>14</avg_temp_dev>
                <div_altitude>10000</div_altitude><burn>18306</burn>
                <fuel_reqd>20239</fuel_reqd><eet>10020</eet></div_airport>
            </equal_time_point>
            <exit><pos_lat_fix>24.2583</pos_lat_fix><pos_long_fix>-150.0317</pos_long_fix>
              <fuel_reqd>17205</fuel_reqd><elapsed_time>14340</elapsed_time>
              <div_airport><icao_code>PHTO</icao_code><distance>390</distance><fl>100</fl>
                <avg_wind_comp>1</avg_wind_comp><avg_temp_dev>13</avg_temp_dev>
                <div_altitude>10000</div_altitude><burn>6506</burn>
                <fuel_reqd>8524</fuel_reqd><eet>4020</eet></div_airport>
            </exit>
          </etops>
          <navlog />
        </OFP>
        """
    )


def test_etops_table_matches_simbrief_columns_and_uses_diversion_values():
    pdf = MASTERLOG._build_etops_oceanic_pdf(_etops_root())
    with tempfile.NamedTemporaryFile(suffix=".pdf") as src:
        src.write(pdf)
        src.flush()
        text = subprocess.run(
            ["pdftotext", "-layout", src.name, "-"],
            check=True, capture_output=True, text=True,
        ).stdout
        bbox = subprocess.run(
            ["pdftotext", "-bbox", src.name, "-"],
            check=True, capture_output=True, text=True,
        ).stdout

    assert "180MIN / 1169.858242308NM" in text
    assert "RELEASE 1.0" in text
    assert "018306 020239" in text

    root = ET.fromstring(bbox)
    first = {}
    for word in root.iter("{http://www.w3.org/1999/xhtml}word"):
        if float(word.attrib["yMin"]) < 100:
            continue
        first.setdefault(word.text, word.attrib)

    # Coordinates are measured from the supplied SimBrief OFP.  The narrow
    # SEQ/TYPE pair must stay separated while all later columns share a grid.
    def x(word, edge="xMin"):
        return float(first[word][edge])

    assert 63 <= x("SEQ") <= 68
    assert 88 <= x("TYPE") <= 93
    assert 178 <= x("LAT/LONG") <= 183
    assert 287 <= x("REMF") <= 292
    assert 424 <= x("SCENARIO") <= 430
    assert x("SEQ", "xMax") < x("TYPE")
