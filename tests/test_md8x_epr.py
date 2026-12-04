from SPEEDOTHER import get_speed_other
from masterlog_core import (MD80_CARGO_ZONE_LIMITS_LB,
                            MD80_DISPATCH_COMPARTMENT_LIMITS_LB,
                            distribute_md80_cargo)
from write_tps_section import (format_md8x_tow_cg_block,
                               format_md8x_station_header,
                               format_md8x_tps_header, format_md8x_tps_row)


def test_md8x_flex_uses_max_rating_table_at_assumed_temperature():
    for icao in ("MD80", "MD83", "MD88", "S80"):
        result = get_speed_other(icao, oat=12, altitude=600, assumed_temp=50)

        assert result["name"] == "Takeoff EPR"
        assert result["epr"] == 1.86
        assert result["actual_oat"] == 12.0
        assert result["assumed_temp"] == 50


def test_md8x_max_rating_interpolates_and_honors_12_and_below_row():
    interpolated = get_speed_other("MD88", oat=31, altitude=600)
    cold = get_speed_other("MD88", oat=-20, altitude=600)

    assert interpolated["epr"] == 2.02
    assert cold["epr"] == 2.05


def test_md8x_normal_and_reserve_ratings_remain_distinct():
    normal = get_speed_other("MD83", oat=27, altitude=550, md8x_rating="normal")
    reserve = get_speed_other("MD83", oat=27, altitude=550, md8x_rating="max")
    flex = get_speed_other("MD83", oat=27, altitude=550, assumed_temp=48,
                           md8x_rating="normal")

    assert normal["epr"] == 2.00
    assert reserve["epr"] == 2.05
    assert flex["epr"] == 1.88
    assert flex["rating"] == "max"


def test_md80_cargo_distribution_uses_four_aft_biased_zones():
    zones, overflow = distribute_md80_cargo(4220)

    assert list(zones) == ["F1", "F2", "A1", "A2"]
    assert MD80_DISPATCH_COMPARTMENT_LIMITS_LB == {
        "F1": 3950, "F2": 2124, "MB": 6075, "A1": 4320, "A2": 2324,
    }
    assert MD80_CARGO_ZONE_LIMITS_LB == {
        "F1": 5837, "F2": 3139, "A1": 6383, "A2": 3434,
    }
    assert sum(MD80_CARGO_ZONE_LIMITS_LB.values()) == 18793
    assert MD80_CARGO_ZONE_LIMITS_LB["F2"] != MD80_CARGO_ZONE_LIMITS_LB["A1"]
    assert zones == {"F1": 1311, "F2": 705, "A1": 1433, "A2": 771}
    assert sum(zones.values()) == 4220
    assert overflow == 0
    assert all(zones[label] <= MD80_CARGO_ZONE_LIMITS_LB[label] for label in zones)


def test_md80_cargo_capacity_and_overflow_match_dispatch_total():
    zones, overflow = distribute_md80_cargo(20000)

    assert zones == MD80_CARGO_ZONE_LIMITS_LB
    assert sum(zones.values()) == 18793
    assert overflow == 1207


def test_md8x_runway_grid_omits_stab_and_uses_open_column_spacing():
    header = format_md8x_tps_header()
    row = format_md8x_tps_row(
        "08R", "11", "ON", "1.86", "133", "136", "142", "147",
        "50C", "149.5S")

    assert header == "RWY   FLP   A/C   EPR    V1  VR  V2  EXT   AT      MTOW"
    assert row == "08R   11    ON    1.86   133 136 142 147   50C     149.5S"
    assert "STAB" not in header
    assert "X.X" not in row


def test_md8x_tow_cg_block_uses_separate_open_columns():
    block = format_md8x_tow_cg_block("XX.X", 187, 232)

    assert block == ("      TOW CG        O/RET       MM\n"
                     "       XX.X         187         232")


def test_md8x_station_header_protects_flight_date_from_pressure_altitude():
    block = format_md8x_station_header(
        "PSP", "-123", "1597/13", "9MK", "14/1759Z")
    header, values = block.splitlines()

    assert header == "STA   PRES ALT  FLT/DTE        AIRPL    DTE/TIME"
    assert header.index("PRES ALT") == 6
    assert values == "PSP     -123    1597/13        9MK      14/1759Z"
    assert header.index("FLT/DTE") == 16
    assert values.index("1597/13") == 16
    assert values[12:16] == "    "
