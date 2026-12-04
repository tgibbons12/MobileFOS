import math
import logging
import re

if __package__:
    from .boeing_737_thrust_tables import B737_27K_PACK_OFF_ADJ
    from .b737_takeoff_policy import resolve_b737_takeoff
    from .b737_field_climb import analyze_b737_field_climb
    from .b737_speed_policy import lookup_b737_normal_speeds, lookup_b737_fppm_speeds
    from .fleet_thrust_tables import (
        B737_SOURCE_TABLES,
        _B737_OAT_TEMPS,
        _B737_ALTITUDES,
        _B737_PACK_OFF_ADJ,
        BOEING_737_N1_BY_RATING,
        BOEING_737_N1_DATA,
        MD83_EPR_DATA,
        MD83_NORMAL_EPR_DATA,
        BOEING_737_REDUCED_THRUST_27K,
        BOEING_737_REDUCED_THRUST_26K,
        BOEING_737_REDUCED_THRUST_24K,
        BOEING_737_REDUCED_THRUST_22K,
        BOEING_737_REDUCED_THRUST_20K,
        BOEING_737_REDUCED_THRUST_18K,
        REDUCED_THRUST_DATA,
        AIRBUS_TAKEOFF_THRUST,
        BOEING_TAKEOFF_THRUST,
        TAKEOFF_THRUST_TABLES
    )

else:
    from boeing_737_thrust_tables import B737_27K_PACK_OFF_ADJ
    from b737_takeoff_policy import resolve_b737_takeoff
    from b737_field_climb import analyze_b737_field_climb
    from b737_speed_policy import lookup_b737_normal_speeds, lookup_b737_fppm_speeds
    from fleet_thrust_tables import (
        B737_SOURCE_TABLES,
        _B737_OAT_TEMPS,
        _B737_ALTITUDES,
        _B737_PACK_OFF_ADJ,
        BOEING_737_N1_BY_RATING,
        BOEING_737_N1_DATA,
        MD83_EPR_DATA,
        MD83_NORMAL_EPR_DATA,
        BOEING_737_REDUCED_THRUST_27K,
        BOEING_737_REDUCED_THRUST_26K,
        BOEING_737_REDUCED_THRUST_24K,
        BOEING_737_REDUCED_THRUST_22K,
        BOEING_737_REDUCED_THRUST_20K,
        BOEING_737_REDUCED_THRUST_18K,
        REDUCED_THRUST_DATA,
        AIRBUS_TAKEOFF_THRUST,
        BOEING_TAKEOFF_THRUST,
        TAKEOFF_THRUST_TABLES
    )

_TAKEOFF_THRUST = TAKEOFF_THRUST_TABLES

# KLM MD-11 FCOM Vol. 4 Rev. 55, §4.2.2, Take-off Speeds.
# VSR (V3) and VCL in knots, from 145 to 290 metric tonnes in 5-tonne steps.
_MD11_TAKEOFF_SPEEDS = {
    'weights': tuple(tonnes * 1000 / 0.45359237 for tonnes in range(145, 291, 5)),
    'speeds': tuple({'VSR': vsr, 'VCL': vcl} for vsr, vcl in (
        (181, 205), (184, 208), (187, 211), (190, 214), (193, 217),
        (196, 220), (199, 223), (202, 226), (205, 229), (207, 232),
        (210, 235), (213, 238), (216, 241), (218, 244), (221, 247),
        (223, 250), (226, 253), (228, 256), (231, 259), (233, 262),
        (236, 265), (238, 268), (241, 270), (243, 273), (245, 276),
        (247, 279), (250, 282), (252, 285), (254, 288), (256, 291),
    )),
}


LOG = logging.getLogger(__name__)
_ENGINE_CORRECTIONS_WARNED = set()

def get_speed_other(icao_code, weight=None, speed_type=None, oat=None, altitude=None,
                    assumed_temp=None, thrust_rating=26, md8x_rating="max"):
    """
    Lookup additional speeds/N1/EPR based on aircraft ICAO code and parameters.
    
    Args:
        icao_code: Aircraft ICAO type code (e.g., 'E75L', 'B738', 'A320', 'MD88')
        weight: Aircraft weight in pounds (for weight-based speed tables)
        speed_type: Optional string ('F', 'S', 'GRN DOT') for Airbus types
        oat: Outside Air Temperature in Celsius (for Boeing and MD-8x)
        altitude: Pressure altitude in feet (for Boeing and MD-8x)
        assumed_temp: Assumed/flex temperature for reduced thrust (MD-8x only)
                     If provided, calculates Takeoff EPR using assumed temp
                     If None, calculates MAX EPR using actual OAT
        md8x_rating: ``normal`` for the normal TO-rating table on ODM page
                     2-6, or ``max`` for the maximum/reserve table on page
                     2-8. FLEX always uses the maximum-rating table.
    
    Returns:
        Dict: For Airbus: {'speed': {'F': x, 'S': y, 'GRN DOT': z}}
              For MD-11: {'speed': {'VSR': x, 'VCL': y}}
              For Boeing: {'name': 'Takeoff Thrust N1', 'n1': value}
              For MD-8x: {'name': 'MAX EPR' or 'Takeoff EPR', 'epr': value, 'corrections': {...}}
              For others: {'name': speed name, 'speed': value}
        Returns None if no data exists.
    """
    if icao_code in {'A333', 'A339'}:
        if __package__:
            from .a330_odm_data import speeds
        else:
            from a330_odm_data import speeds
        result = speeds(weight, icao_code)
        return result if speed_type is None or result is None else result['speed'].get(speed_type)

    # Boeing 737 N1 data — per thrust rating (OAT × altitude → N1 pack-on)
    # altitudes: [-2000,-1000,0,1000,2000,3000,4000,5000,6000,7000,8000,9000,10000]

    # Pack-off adjustment per altitude (add to pack-on N1)


    # Keep single-dict alias for non-SFP B738 default (26K)
    
    # MD-88 ODM page 2-8, JT8D-219 maximum-rating EPR. The page directs
    # assumed-temperature takeoffs to enter this same chart at the desired
    # assumed temperature. Its final row is explicitly "12 & below".

    # MD-88 ODM page 2-6, JT8D-219 normal (TO) rating EPR. Historical TPS
    # sheets label this value *MAX* and the page 2-8 maximum-rating value
    # *RSV*. The labels are retained by the renderer even though the source
    # table names are less ambiguous.
    
    # Combined data dictionary with ALL aircraft types
    SPEED_OTHER_DATA = {
        # E-Jets
        'E75L': {
            'name': 'VFS',
            'weights': [50000, 52000, 54000, 56000, 58000, 60000, 62000, 64000, 66000, 68000,
                        70000, 72000, 74000, 76000, 78000, 80000, 82000, 84000, 86000],
            'speeds': [157, 160, 163, 166, 169, 172, 175, 178, 181, 183,
                       186, 189, 191, 194, 197, 199, 201, 204, 206]
        },
        'E170': {
            'name': 'VFS',
            'weights': [48000, 50000, 52000, 54000, 56000, 58000, 60000, 62000, 64000, 66000,
                        68000, 70000, 72000, 74000, 76000, 78000, 80000, 82000, 84000, 86000],
            'speeds': [154, 157, 160, 163, 166, 169, 172, 175, 178, 181,
                       183, 186, 189, 191, 194, 197, 199, 201, 204, 206]
        },
        'E190': {
            'name': 'VFS',
            'weights': [66100, 68300, 70500, 72800, 75000, 77200, 79400, 81600, 83800, 86000,
                        88200, 90400, 92600, 94800, 97000, 99200, 101400, 103600],
            'speeds': [161, 164, 167, 169, 172, 174, 177, 179, 182, 184,
                       187, 189, 191, 194, 196, 198, 200, 202]
        },
        'E195': {
            'name': 'VFS',
            'weights': [66100, 68300, 70500, 72800, 75000, 77200, 79400, 81600, 83800, 86000,
                        88200, 90400, 92600, 94800, 97000, 99200, 101400, 103600],
            'speeds': [161, 164, 167, 169, 172, 174, 177, 179, 182, 184,
                       187, 189, 191, 194, 196, 198, 200, 202]
        },
        # ERJ-135/140/145/E45X — weight-based VFS lookup
        # V2+15 and VFS are derived in write_tps_section; only VFS is stored here.
        'E135': {
            'name': 'VFS',
            'weights': [
                30000, 31000, 32000, 33000, 34000, 35000, 36000, 37000, 38000, 39000,
                40000, 41000, 42000, 43000, 44000, 45000, 46000, 47000, 48000, 48500,
                49000, 50000
            ],
            'speeds': [
                141, 142, 145, 147, 150, 152, 154, 156, 158, 160,
                162, 164, 165, 167, 169, 171, 172, 173, 175, 176,
                177, 179
            ]
        },
        'E140': {
            'name': 'VFS',
            'weights': [
                30000, 31000, 32000, 33000, 34000, 35000, 36000, 37000, 38000, 39000,
                40000, 41000, 42000, 43000, 44000, 45000, 46000, 47000, 48000, 48500,
                49000, 50000
            ],
            'speeds': [
                141, 142, 145, 147, 150, 152, 154, 156, 158, 160,
                162, 164, 165, 167, 169, 171, 172, 173, 175, 176,
                177, 179
            ]
        },
        'E145': {
            'name': 'VFS',
            'weights': [
                30000, 31000, 32000, 33000, 34000, 35000, 36000, 37000, 38000, 39000,
                40000, 41000, 42000, 43000, 44000, 45000, 46000, 47000, 48000, 48500,
                49000, 50000
            ],
            'speeds': [
                141, 142, 145, 147, 150, 152, 154, 156, 158, 160,
                162, 164, 165, 167, 169, 171, 172, 173, 175, 176,
                177, 179
            ]
        },
        'E45X': {
            'name': 'VFS',
            'weights': [
                30000, 31000, 32000, 33000, 34000, 35000, 36000, 37000, 38000, 39000,
                40000, 41000, 42000, 43000, 44000, 45000, 46000, 47000, 48000, 48500,
                49000, 50000
            ],
            'speeds': [
                141, 142, 145, 147, 150, 152, 154, 156, 158, 160,
                162, 164, 165, 167, 169, 171, 172, 173, 175, 176,
                177, 179
            ]
        },
        'DH8D': {
            'name': 'VCL',
            'weights': [
                39500, 40000, 41000, 42000, 43000, 44000, 45000, 46000, 47000, 48000,
                49000, 50000, 51000, 52000, 53000, 54000, 55000, 56000, 57000, 58000,
                59000, 60000, 61000, 62000, 63000, 64000
            ],
            'speeds': [
                130, 130, 129, 128, 127, 131, 131, 130, 129, 137,
                137, 136, 135, 135, 136, 136, 137, 137, 138, 138,  # Fixed progression
                139, 139, 140, 140, 141, 141
            ]
        },

        'MD83': {
            'name': 'VsR/VMM',
            'weights': [
                90000, 92000, 94000, 96000, 98000, 100000, 102000, 104000, 106000, 108000,
                110000, 112000, 114000, 116000, 118000, 120000, 122000, 124000, 126000, 128000,
                130000, 132000, 134000, 136000, 138000, 140000, 142000, 144000, 146000, 148000,
                150000, 152000, 154000, 156000, 158000, 160000
            ],
            'speeds': [
                {'VsR': 157, 'VMM': 194},
                {'VsR': 159, 'VMM': 198},  # 92k
                {'VsR': 161, 'VMM': 200},  # 94k
                {'VsR': 163, 'VMM': 202},  # 96k
                {'VsR': 164, 'VMM': 204},  # 98k
                {'VsR': 165, 'VMM': 205},  # 100k
                {'VsR': 167, 'VMM': 207},  # 102k
                {'VsR': 169, 'VMM': 209},  # 104k
                {'VsR': 171, 'VMM': 211},  # 106k
                {'VsR': 172, 'VMM': 213},  # 108k
                {'VsR': 173, 'VMM': 215},  # 110k
                {'VsR': 175, 'VMM': 217},  # 112k
                {'VsR': 177, 'VMM': 219},  # 114k
                {'VsR': 179, 'VMM': 221},  # 116k
                {'VsR': 180, 'VMM': 223},  # 118k
                {'VsR': 181, 'VMM': 225},  # 120k
                {'VsR': 183, 'VMM': 227},  # 122k ← Your example!
                {'VsR': 184, 'VMM': 229},  # 124k
                {'VsR': 186, 'VMM': 231},  # 126k
                {'VsR': 187, 'VMM': 232},  # 128k
                {'VsR': 188, 'VMM': 234},  # 130k
                {'VsR': 190, 'VMM': 236},  # 132k
                {'VsR': 191, 'VMM': 238},  # 134k
                {'VsR': 193, 'VMM': 240},  # 136k
                {'VsR': 194, 'VMM': 241},  # 138k
                {'VsR': 195, 'VMM': 243},  # 140k
                {'VsR': 197, 'VMM': 245},  # 142k
                {'VsR': 198, 'VMM': 247},  # 144k
                {'VsR': 200, 'VMM': 248},  # 146k
                {'VsR': 201, 'VMM': 250},  # 148k
                {'VsR': 202, 'VMM': 251},  # 150k
                {'VsR': 204, 'VMM': 253},  # 152k
                {'VsR': 205, 'VMM': 255},  # 154k
                {'VsR': 207, 'VMM': 257},  # 156k
                {'VsR': 208, 'VMM': 258},  # 158k
                {'VsR': 209, 'VMM': 260},  # 160k
            ]
        },
        'MD83': {
            'name': 'VsR/VMM',
            'weights': [
                90000, 92000, 94000, 96000, 98000, 100000, 102000, 104000, 106000, 108000,
                110000, 112000, 114000, 116000, 118000, 120000, 122000, 124000, 126000, 128000,
                130000, 132000, 134000, 136000, 138000, 140000, 142000, 144000, 146000, 148000,
                150000, 152000, 154000, 156000, 158000, 160000
            ],
            'speeds': [
                {'VsR': 157, 'VMM': 194},
                {'VsR': 159, 'VMM': 198},  # 92k
                {'VsR': 161, 'VMM': 200},  # 94k
                {'VsR': 163, 'VMM': 202},  # 96k
                {'VsR': 164, 'VMM': 204},  # 98k
                {'VsR': 165, 'VMM': 205},  # 100k
                {'VsR': 167, 'VMM': 207},  # 102k
                {'VsR': 169, 'VMM': 209},  # 104k
                {'VsR': 171, 'VMM': 211},  # 106k
                {'VsR': 172, 'VMM': 213},  # 108k
                {'VsR': 173, 'VMM': 215},  # 110k
                {'VsR': 175, 'VMM': 217},  # 112k
                {'VsR': 177, 'VMM': 219},  # 114k
                {'VsR': 179, 'VMM': 221},  # 116k
                {'VsR': 180, 'VMM': 223},  # 118k
                {'VsR': 181, 'VMM': 225},  # 120k
                {'VsR': 183, 'VMM': 227},  # 122k ← Your example!
                {'VsR': 184, 'VMM': 229},  # 124k
                {'VsR': 186, 'VMM': 231},  # 126k
                {'VsR': 187, 'VMM': 232},  # 128k
                {'VsR': 188, 'VMM': 234},  # 130k
                {'VsR': 190, 'VMM': 236},  # 132k
                {'VsR': 191, 'VMM': 238},  # 134k
                {'VsR': 193, 'VMM': 240},  # 136k
                {'VsR': 194, 'VMM': 241},  # 138k
                {'VsR': 195, 'VMM': 243},  # 140k
                {'VsR': 197, 'VMM': 245},  # 142k
                {'VsR': 198, 'VMM': 247},  # 144k
                {'VsR': 200, 'VMM': 248},  # 146k
                {'VsR': 201, 'VMM': 250},  # 148k
                {'VsR': 202, 'VMM': 251},  # 150k
                {'VsR': 204, 'VMM': 253},  # 152k
                {'VsR': 205, 'VMM': 255},  # 154k
                {'VsR': 207, 'VMM': 257},  # 156k
                {'VsR': 208, 'VMM': 258},  # 158k
                {'VsR': 209, 'VMM': 260},  # 160k
            ]
        },

        # Airbus types with F/S/GRN DOT
        'A319': {
            'name': 'F/S/GRN DOT',
            'weights': [100000, 110000, 120000, 130000, 140000, 150000, 160000, 170000],
            'speeds': [
                {'F': 125, 'S': 163, 'GRN DOT': 176},
                {'F': 131, 'S': 171, 'GRN DOT': 185},
                {'F': 137, 'S': 179, 'GRN DOT': 194},
                {'F': 142, 'S': 186, 'GRN DOT': 203},
                {'F': 148, 'S': 193, 'GRN DOT': 212},
                {'F': 153, 'S': 200, 'GRN DOT': 221},
                {'F': 158, 'S': 206, 'GRN DOT': 230},
                {'F': 163, 'S': 213, 'GRN DOT': 239},
            ]
        },
        'A320': {
            'name': 'F/S/GRN DOT',
            'weights': [100000, 110000, 120000, 130000, 140000, 150000, 160000, 170000],
            'speeds': [
                {'F': 125, 'S': 161, 'GRN DOT': 176},
                {'F': 131, 'S': 169, 'GRN DOT': 185},
                {'F': 136, 'S': 177, 'GRN DOT': 194},
                {'F': 142, 'S': 184, 'GRN DOT': 203},
                {'F': 147, 'S': 191, 'GRN DOT': 212},
                {'F': 152, 'S': 198, 'GRN DOT': 221},
                {'F': 157, 'S': 203, 'GRN DOT': 230},
                {'F': 162, 'S': 210, 'GRN DOT': 239},
            ]
        },
        'A321': {
            'name': 'F/S/GRN DOT',
            'weights': [110000, 120000, 130000, 140000, 150000, 160000, 170000, 180000, 190000, 200000, 210000],
            'speeds': [
                {'F': 130, 'S': 165, 'GRN DOT': 185},
                {'F': 133, 'S': 172, 'GRN DOT': 192},
                {'F': 139, 'S': 179, 'GRN DOT': 199},
                {'F': 144, 'S': 186, 'GRN DOT': 205},
                {'F': 149, 'S': 192, 'GRN DOT': 212},
                {'F': 154, 'S': 198, 'GRN DOT': 219},
                {'F': 159, 'S': 204, 'GRN DOT': 226},
                {'F': 163, 'S': 210, 'GRN DOT': 233},
                {'F': 168, 'S': 216, 'GRN DOT': 240},
                {'F': 172, 'S': 222, 'GRN DOT': 246},
                {'F': 176, 'S': 227, 'GRN DOT': 254},
            ]
        },
        'A21N': {
            'name': 'F/S/GRN DOT',
            'weights': [110000, 120000, 130000, 140000, 150000, 160000, 170000, 180000, 190000, 200000, 210000],
            'speeds': [
                {'F': 130, 'S': 165, 'GRN DOT': 185},
                {'F': 133, 'S': 172, 'GRN DOT': 192},
                {'F': 139, 'S': 179, 'GRN DOT': 199},
                {'F': 144, 'S': 186, 'GRN DOT': 205},
                {'F': 149, 'S': 192, 'GRN DOT': 212},
                {'F': 154, 'S': 198, 'GRN DOT': 219},
                {'F': 159, 'S': 204, 'GRN DOT': 226},
                {'F': 163, 'S': 210, 'GRN DOT': 233},
                {'F': 168, 'S': 216, 'GRN DOT': 240},
                {'F': 172, 'S': 222, 'GRN DOT': 246},
                {'F': 176, 'S': 227, 'GRN DOT': 254},
            ]
        },
        'MD11': _MD11_TAKEOFF_SPEEDS,
        # Boeing 737 variants
        'B738': BOEING_737_N1_DATA,
        'B38M': BOEING_737_N1_DATA
    }

    # Normalise type-code variants onto the keys this table actually uses.
    # One airframe has several codes: the E175 appears as E175 (base_type),
    # E75L / E75S / E75W (short/long/winglet ICAO variants) and E17X. The
    # table is keyed E75L, so a straight lookup missed and VFS came back
    # empty. Same story across the E-Jet family.
    _ALIASES = {
        # Supported MD-80 fleet identifiers use the supplied JT8D-219 table.
        'MD80': 'MD83', 'MD83': 'MD83', 'MD88': 'MD83', 'S80': 'MD83',
        'MD11': 'MD11', 'MD11F': 'MD11', 'MD11P': 'MD11',
        # E175 family — long, short and winglet variants are one aircraft.
        'E175': 'E75L', 'E75L': 'E75L', 'E75S': 'E75L', 'E75W': 'E75L', 'E17X': 'E75L',
        # E170 family.
        'E170': 'E170', 'E70L': 'E170', 'E70S': 'E170', 'E70W': 'E170',
        # E190 family (incl. E2).
        'E190': 'E190', 'E90L': 'E190', 'E90S': 'E190', 'E290': 'E190', 'E19X': 'E190',
        # E195 family (incl. E2).
        'E195': 'E195', 'E95L': 'E195', 'E95S': 'E195', 'E295': 'E195',
    }
    if icao_code:
        _key = str(icao_code).upper().replace('-', '').replace(' ', '')
        if _key in _ALIASES:
            icao_code = _ALIASES[_key]
        elif _key not in SPEED_OTHER_DATA:
            # Pattern fallback so a variant nobody has enumerated yet still
            # resolves instead of silently returning None. Order matters:
            # 175 must be tested before the looser 17x rule.
            import re as _re
            if _re.match(r'^E(175|75[A-Z]|17[A-Z])$', _key):   icao_code = 'E75L'
            elif _re.match(r'^E(170|70[A-Z])$', _key):          icao_code = 'E170'
            elif _re.match(r'^E(190|90[A-Z]|290|29[A-Z])$', _key): icao_code = 'E190'
            elif _re.match(r'^E(195|95[A-Z]|295)$', _key):      icao_code = 'E195'

    if icao_code not in SPEED_OTHER_DATA:
        return None

    data = SPEED_OTHER_DATA[icao_code]

    # Handle Boeing N1 data (requires OAT and altitude)
    if icao_code in ['B738', 'B38M']:
        if oat is None or altitude is None:
            return None

        try:
            oat = float(oat)
            altitude = float(altitude)
            thrust_rating = int(thrust_rating)
        except (TypeError, ValueError):
            return None

        if thrust_rating == 27:
            altitude = max(-1000, min(10000, altitude))
            n1 = _737_grid(B737_SOURCE_TABLES['takeoff_thrust'][27], oat, altitude)
            adjustment = _737_grid({0: B737_27K_PACK_OFF_ADJ}, 0, altitude)
            return {'name': 'Takeoff Thrust N1', 'n1': round(n1, 1),
                    'n1_pack_off': round(n1 + adjustment, 1), 'thrust_rating': 27}

        # Select N1 table by thrust rating; fall back to 26K if rating not found
        n1_by_rating = BOEING_737_N1_BY_RATING
        if thrust_rating not in n1_by_rating:
            thrust_rating = 26
        n1_values = n1_by_rating[thrust_rating]

        oat_temps = _B737_OAT_TEMPS
        altitudes  = _B737_ALTITUDES
        
        # Find OAT indices for interpolation
        if oat >= oat_temps[0]:
            oat_idx1 = 0
            oat_idx2 = 0
            oat_factor = 0.0
        elif oat <= oat_temps[-1]:
            oat_idx1 = len(oat_temps) - 1
            oat_idx2 = len(oat_temps) - 1
            oat_factor = 0.0
        else:
            oat_idx1 = 0
            oat_idx2 = 1
            oat_factor = 0.0
            
            for i in range(len(oat_temps) - 1):
                if oat_temps[i] >= oat >= oat_temps[i + 1]:
                    oat_idx1 = i
                    oat_idx2 = i + 1
                    oat_factor = (oat_temps[i] - oat) / (oat_temps[i] - oat_temps[i + 1])
                    break
        
        # Find altitude indices for interpolation
        if altitude <= altitudes[0]:
            alt_idx1 = 0
            alt_idx2 = 0
            alt_factor = 0.0
        elif altitude >= altitudes[-1]:
            alt_idx1 = len(altitudes) - 1
            alt_idx2 = len(altitudes) - 1
            alt_factor = 0.0
        else:
            alt_idx1 = 0
            alt_idx2 = 1
            alt_factor = 0.0
            
            for i in range(len(altitudes) - 1):
                if altitudes[i] <= altitude <= altitudes[i + 1]:
                    alt_idx1 = i
                    alt_idx2 = i + 1
                    alt_factor = (altitude - altitudes[i]) / (altitudes[i + 1] - altitudes[i])
                    break
        
        # Get the four corner N1 values
        oat_key1 = oat_temps[oat_idx1]
        oat_key2 = oat_temps[oat_idx2]
        
        n1_11 = n1_values[oat_key1][alt_idx1]
        n1_12 = n1_values[oat_key1][alt_idx2]
        n1_21 = n1_values[oat_key2][alt_idx1]
        n1_22 = n1_values[oat_key2][alt_idx2]
        
        # Bilinear interpolation
        n1_1 = n1_11 + (n1_12 - n1_11) * alt_factor
        n1_2 = n1_21 + (n1_22 - n1_21) * alt_factor
        n1 = n1_1 + (n1_2 - n1_1) * oat_factor
        
        alt_clamped = max(-2000, min(10000, altitude))
        pack_off_adj = _B737_PACK_OFF_ADJ[math.ceil(alt_clamped / 1000) * 1000]

        return {
            'name': 'Takeoff Thrust N1',
            'n1': round(max(0, min(101.5, n1)), 1),
            'n1_pack_off': round(max(0, min(101.5, n1 + pack_off_adj)), 1),
            'thrust_rating': thrust_rating,
        }
    
    # Handle MD-8x EPR data (requires OAT and altitude)
    if icao_code == 'MD83' and oat is not None and altitude is not None:
        try:
            oat = float(oat)
            altitude = float(altitude)
            # Use assumed_temp if provided (for Takeoff EPR), otherwise use actual OAT (for MAX EPR)
            temp_for_lookup = float(assumed_temp) if assumed_temp is not None else oat
        except (TypeError, ValueError):
            return None
        
        rating = str(md8x_rating or "max").strip().lower()
        if assumed_temp is not None:
            rating = "max"
        if rating not in {"normal", "max"}:
            return None
        rating_data = MD83_NORMAL_EPR_DATA if rating == "normal" else MD83_EPR_DATA
        oat_temps = rating_data['oat_temps']
        altitudes = rating_data['altitudes']
        epr_values = rating_data['epr_values']
        
        # Find OAT indices for interpolation
        if temp_for_lookup >= oat_temps[0]:
            oat_idx1 = 0
            oat_idx2 = 0
            oat_factor = 0.0
        elif temp_for_lookup <= oat_temps[-1]:
            oat_idx1 = len(oat_temps) - 1
            oat_idx2 = len(oat_temps) - 1
            oat_factor = 0.0
        else:
            oat_idx1 = 0
            oat_idx2 = 1
            oat_factor = 0.0
            
            for i in range(len(oat_temps) - 1):
                if oat_temps[i] >= temp_for_lookup >= oat_temps[i + 1]:
                    oat_idx1 = i
                    oat_idx2 = i + 1
                    oat_factor = (oat_temps[i] - temp_for_lookup) / (oat_temps[i] - oat_temps[i + 1])
                    break
        
        # Find altitude indices for interpolation
        if altitude <= altitudes[0]:
            alt_idx1 = 0
            alt_idx2 = 0
            alt_factor = 0.0
        elif altitude >= altitudes[-1]:
            alt_idx1 = len(altitudes) - 1
            alt_idx2 = len(altitudes) - 1
            alt_factor = 0.0
        else:
            alt_idx1 = 0
            alt_idx2 = 1
            alt_factor = 0.0
            
            for i in range(len(altitudes) - 1):
                if altitudes[i] <= altitude <= altitudes[i + 1]:
                    alt_idx1 = i
                    alt_idx2 = i + 1
                    alt_factor = (altitude - altitudes[i]) / (altitudes[i + 1] - altitudes[i])
                    break
        
        # Get the four corner EPR values
        oat_key1 = oat_temps[oat_idx1]
        oat_key2 = oat_temps[oat_idx2]
        
        epr_11 = epr_values[oat_key1][alt_idx1]
        epr_12 = epr_values[oat_key1][alt_idx2]
        epr_21 = epr_values[oat_key2][alt_idx1]
        epr_22 = epr_values[oat_key2][alt_idx2]
        
        # Bilinear interpolation
        epr_1 = epr_11 + (epr_12 - epr_11) * alt_factor
        epr_2 = epr_21 + (epr_22 - epr_21) * alt_factor
        epr = epr_1 + (epr_2 - epr_1) * oat_factor
        
        # Determine if this is MAX EPR or Takeoff EPR
        epr_type = ('Takeoff EPR' if assumed_temp is not None else
                    ('Normal EPR' if rating == 'normal' else 'MAX EPR'))
        
        result = {
            'name': epr_type,
            'epr': round(epr, 2),
            'altitude': altitude,
            'corrections': rating_data['corrections'],
            'rating': rating,
        }
        
        # Add temperature info based on mode
        if assumed_temp is not None:
            result['assumed_temp'] = assumed_temp
            result['actual_oat'] = oat
        else:
            result['oat'] = oat
        
        return result
    
    # Handle weight-based speed tables.
    if weight is None:
        return None
    
    weights = data['weights']
    speeds = data['speeds']

    try:
        weight = float(weight)
    except (TypeError, ValueError):
        return None
    if icao_code == 'MD11' and not weights[0] <= weight <= weights[-1]:
        return None

    # Find the index range for interpolation
    if weight <= weights[0]:
        # Below minimum weight - use first entry
        speed_entry = speeds[0]
        if isinstance(speed_entry, dict):
            return {'speed': speed_entry}
        return {'name': data['name'], 'speed': speed_entry}
    
    elif weight >= weights[-1]:
        # Above maximum weight - use last entry
        speed_entry = speeds[-1]
        if isinstance(speed_entry, dict):
            return {'speed': speed_entry}
        return {'name': data['name'], 'speed': speed_entry}
    
    else:
        # Interpolate between two weight points
        idx1 = 0
        idx2 = 1
        for i in range(len(weights)-1):
            if weights[i] <= weight <= weights[i+1]:
                idx1 = i
                idx2 = i + 1
                break
        
        # Calculate interpolation factor
        weight_factor = (weight - weights[idx1]) / (weights[idx2] - weights[idx1])
        
        # Check if this is Airbus (dict-based) or E-Jets (numeric)
        if isinstance(speeds[idx1], dict):
            # Airbus: interpolate each speed component
            interpolated_speeds = {}
            for key in speeds[idx1].keys():
                val1 = speeds[idx1][key]
                val2 = speeds[idx2][key]
                interpolated_val = val1 + (val2 - val1) * weight_factor
                interpolated_speeds[key] = round(interpolated_val)
            return {'speed': interpolated_speeds}
        else:
            # E-Jets: interpolate single numeric value
            speed1 = speeds[idx1]
            speed2 = speeds[idx2]
            interpolated_speed = speed1 + (speed2 - speed1) * weight_factor
            return {'name': data['name'], 'speed': round(interpolated_speed)}


def _737_rescale(x1, y1, x2, y2, x):
    if x <= x1 or x1 == x2:
        return y1
    if x >= x2:
        return y2
    return y1 + (y2 - y1) * (x - x1) / (x2 - x1)


def _737_grid(grid, x, y):
    xs = sorted(grid)
    hi = next((v for v in xs if v >= x), xs[-1])
    lo = next((v for v in reversed(xs) if v <= x), xs[0])
    def row(key):
        ys = sorted(grid[key])
        upper = next((v for v in ys if v >= y), ys[-1])
        lower = next((v for v in reversed(ys) if v <= y), ys[0])
        return _737_rescale(lower, grid[key][lower], upper, grid[key][upper], y)
    return _737_rescale(lo, row(lo), hi, row(hi), x)


def _737_assumed_temp_limits(rating, pressure_altitude, oat):
    tables = B737_SOURCE_TABLES
    pa = max(-2000, min(10000, pressure_altitude))
    alt_hi = max(-1000, min(10000, math.ceil(pa / 1000) * 1000))
    alt_lo = max(-1000, alt_hi - 1000)
    oat_key = max(10, min(55, math.floor(oat / 5) * 5))
    minimum = tables['assumed_min_temp'][rating]
    maximum = tables['assumed_max_temp'][rating][oat_key]
    return (pa, alt_lo, alt_hi,
            _737_rescale(alt_lo, minimum[alt_lo], alt_hi, minimum[alt_hi], pa),
            _737_rescale(alt_lo, maximum[alt_lo], alt_hi, maximum[alt_hi], pa))


def get_reduced_thrust_n1(icao_code, thrust_rating, assumed_temp, altitude, oat=None):
    """Simulator reduced N1 using actual OAT; missing/invalid inputs return None.

    Raw assumed-temperature base N1 is corrected by actual OAT and SEL-OAT.
    27K bump has no reduced-thrust schedule in either supplied aircraft.
    """
    if icao_code not in ('B738', 'B38M') or oat is None:
        return None
    try:
        rating = int(thrust_rating)
        sel, pa, actual = map(float, (assumed_temp, altitude, oat))
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(v) for v in (sel, pa, actual)):
        return None
    tables = B737_SOURCE_TABLES
    if rating not in tables['takeoff_thrust_red']:
        return None
    # Match the source's pressure-altitude bracket and OAT floor for max SEL.
    pa, alt_lo, alt_hi, min_sel, max_sel = _737_assumed_temp_limits(rating, pa, actual)
    delta = sel - actual
    if sel > 75 or sel < min_sel or not 0 <= delta <= 110:
        return None
    # Source brackets with entered SEL, then evaluates at the limited SEL.
    sel_hi = max(10, min(75, math.ceil(sel / 5) * 5))
    sel_lo = max(10, sel_hi - 5)
    raw = tables['takeoff_thrust_red'][rating]
    low = _737_rescale(alt_lo, raw[sel_lo][alt_lo], alt_hi, raw[sel_lo][alt_hi], pa)
    high = _737_rescale(alt_lo, raw[sel_hi][alt_lo], alt_hi, raw[sel_hi][alt_hi], pa)
    base = _737_rescale(sel_lo, low, sel_hi, high, min(sel, max_sel))
    correction = _737_grid(tables['takeoff_adj_red'][rating], delta, actual)
    if correction > 17:
        return None
    n1 = base - correction
    return {'name': 'Reduced Takeoff Thrust N1',
            'n1': round(max(0, min(101.5, n1)), 1),
            'n1_pack_off': round(max(0, min(101.5, n1 + 1.0)), 1),
            'thrust_rating': rating, 'assumed_temp': sel, 'oat': actual}


def match_b737_thrust_n1(icao_code, rating, target, altitude, *, oat, bleeds_on, assumed_temp):
    """Find a valid whole-degree setting at or above the source runway's N1."""
    field = 'n1' if bleeds_on else 'n1_pack_off'
    full = (get_speed_other(icao_code, oat=oat, altitude=altitude, thrust_rating=rating) or {}).get(field)
    if full is None or full < target:
        return None
    best = (full, None)
    if assumed_temp is not None and rating in B737_SOURCE_TABLES['takeoff_thrust_red']:
        _, _, _, low, high = _737_assumed_temp_limits(rating, float(altitude), float(oat))
        candidates = sorted(range(math.ceil(max(low, float(oat))), math.floor(min(high, 75)) + 1),
                            key=lambda selected: abs(selected - assumed_temp))
        for selected in candidates:
            setting = get_reduced_thrust_n1(icao_code, rating, selected, altitude, oat=oat)
            if setting and target <= setting[field] < best[0]:
                best = (setting[field], selected)
    return best


# ===========================================================================
# Airbus takeoff thrust — engine-keyed, measured from the fleet's own aircraft
# ===========================================================================
# Keyed on (ICAO type, engine family) rather than type alone: one type
# genuinely has several grids (the A320-211 ODM publishes separate CFM56-5A1
# and 5A3 tables), and which parameter is set follows the ENGINE, not the
# airframe — IAE V2500 is EPR-rated, CFM56/LEAP/PW1100G are N1-rated.
#
# TOGA and FLEX are stored SEPARATELY and are not interchangeable. Measured
# on the A321 V2500 at 9933 ft, TOGA sits +0.008 above the flex curve at
# 17C but -0.025 below it at 24C — they cross, so neither can stand in for
# the other. (They are also never needed at the same temperature: the
# dispatch script forces TOGA when the assumed temp is within a few degrees
# of OAT, so the two are used in disjoint regimes.)
#
# Each grid is stored as one temperature curve PER ALTITUDE rather than a
# rectangular table, because real capture is ragged — different altitudes
# get different temperatures sampled. Lookup interpolates along the
# temperature curve within each bracketing altitude first, then blends the
# two results across altitude.
#
# Gap guards matter more than usual here. Published CFM data shows thrust
# vs pressure altitude is a HUMP whose peak moves with temperature (sea
# level at 30C, 4000 ft at 22C, still climbing at 8000 ft at 10C), so
# interpolating across a wide unmeasured altitude span silently invents a
# straight line through a curve — worth up to 1.3 %N1 in the published
# tables. Rather than do that, a lookup whose bracketing samples are
# further apart than max_alt_gap / max_temp_gap returns nothing at all and
# the TPS simply omits the block.

# Matched against the real engine designation (SimBrief aircraft/engines,
# e.g. "IAE V2533-A5"), never against the free-text comments field — an
# earlier pass matched comments and silently failed, because the comment
# for an IAE A321 reads "A321 -A5 SHARKLET" with no engine name in it.
# CFM/LEAP/PW are tested before IAE so that CFM56-5A5, which also ends in
# A5, can never be misread as a V2500.
# Resolved to the exact dash number, because the ODMs publish a separate
# N1 table per variant and they really do differ — the A320's 5A1 and 5A3
# tables disagree in 258 of their 260 cells. A variant with no grid of its
# own therefore resolves to a family that isn't in AIRBUS_TAKEOFF_THRUST
# and shows nothing, rather than borrowing a sibling's numbers. Specific
# patterns must stay ahead of the generic ones.
_ENGINE_FAMILIES = [
    (r'LEAP-?1A26',       'LEAP-1A26', 'N1'),
    (r'LEAP-?1A33',       'LEAP-1A33', 'N1'),
    (r'LEAP',             'LEAP-1A',   'N1'),
    (r'PW11\d{2}|PW1100', 'PW1100G',   'N1'),
    (r'CFM56-?5A1',       'CFM56-5A1', 'N1'),
    (r'CFM56-?5A3',       'CFM56-5A3', 'N1'),
    (r'CFM56-?5A5',       'CFM56-5A5', 'N1'),
    (r'CFM56-?5B3',       'CFM56-5B3', 'N1'),
    (r'CFM56-?5B4',       'CFM56-5B4', 'N1'),
    (r'CFM56-?5B6',       'CFM56-5B6', 'N1'),
    (r'CFM56-?5B7',       'CFM56-5B7', 'N1'),
    (r'CFM56-?5A',        'CFM56-5A',  'N1'),
    (r'CFM56-?5B',        'CFM56-5B',  'N1'),
    (r'CFM565',           'CFM56-5',   'N1'),
    (r'V2524',             'V2524-A5',  'EPR'),
    (r'V2527',             'V2527-A5',  'EPR'),
    (r'V2533',             'V2533-A5',  'EPR'),
    (r'V2\d{3}|IAE',      'V2500',     'EPR'),
    # 757/767. Order matters: 535E4-B also matches 535E4, and CF6-80C2B8F
    # also matches CF6-80, so the longer name has to be tried first.
    # SimBrief's <aircraft/engines> is not always prefixed: a 757F comes
    # through as "535E4-B", which the RB211-anchored patterns missed, so the
    # sheet printed TO with no EPR beside it. The prefix is optional here.
    (r'(?:RB211-?)?535E4-?B', 'RB211-535E4-B', 'EPR'),
    (r'(?:RB211-?)?535E4',    'RB211-535E4',   'EPR'),
    (r'(?:RB211-?)?524H',     'RB211-524H',    'EPR'),
    (r'PW2037',           'PW2037',        'EPR'),
    (r'PW-?2040',           'PW2040',        'EPR'),
    (r'PW4056',           'PW4056',        'EPR'),
    (r'PW4060',           'PW4060',        'EPR'),
    (r'CF6-?80C2B8F',     'CF6-80C2B8F',   'N1'),
    (r'CF6-?80C2B7F',     'CF6-80C2B7F',   'N1'),
    (r'CF6-?80C2B6F',     'CF6-80C2B6F',   'N1'),
    (r'CF6-?80C2D1F',     'CF6-80C2D1F',   'N1'),
    (r'CF6-?80A',         'CF6-80A',       'N1'),
]


def engine_family(engine):
    """('V2500', 'EPR') from a SimBrief engine string like 'V2533-A5', or
    (None, None) when unrecognised. Deliberately returns nothing rather
    than guessing a default: showing an N1 for an EPR-rated engine, or
    either from the wrong grid, is worse than showing no value."""
    s = re.sub(r'[\s_–—−]', '', str(engine or '').upper())
    s = re.sub(r'CFM-?(?:56)?-?5(?=[AB0-9]|$)', 'CFM565', s)
    if re.search(r'TRENT-?7000(?:-?72)?', s):
        return 'TRENT7000-72', 'N1'
    if not s:
        return None, None
    for pattern, family, param in _ENGINE_FAMILIES:
        if re.search(pattern, s):
            return family, param
    return None, None


# WHICH AIRCRAFT EACH GRID IS KEYED TO
# -----------------------------------
# The EPR grids are keyed to ToLiss, deliberately, and are NOT corrected
# toward the real AA sheets. The number this app prints is a crosscheck
# against the ECAM the pilot is actually looking at, so agreeing with the
# aircraft in front of them beats agreeing with a document. Measured on
# the three near-sea-level AA A321 -A5 sheets, ToLiss reads a uniform
# 0.010 low (AA prints 1.61 at OAT 18, 24 and 26; this grid gives 1.600).
# That offset is expected, not a defect — do not "fix" it.
#
# The N1 grids are keyed to the real AA TPS instead, by decision — the
# sim is not the reference for these and is not to be measured against
# them. The Delta ODM tables are kept because they ARE that data at
# higher resolution: they reproduce all fifteen values across the five
# real AA A321 -5B3/P sheets to 0.04 N1, which is rounding. Five sheets
# alone would cover four temperatures at two altitudes; the ODM covers
# -54..54C over -1000..8000 ft and agrees with them everywhere they
# overlap, so it is strictly the better form of the same source.
#
# The consequence to be aware of: EPR follows the sim, N1 follows the
# real aircraft. If a ToLiss ECAM ever disagrees with a printed N1, that
# is expected under this policy and is not a defect to chase.
#
# One real difference is also unresolved: AA's MAX EPR rises with
# altitude (1.61 near sea level, 1.64 at PA 3653) where ToLiss falls
# (1.600 at PA 0, 1.589 at PA 5020). The published CFM N1 table rises
# too, so ToLiss is the outlier. Keyed to ToLiss, this grid follows
# ToLiss.

# Flat-rate reference temperature (Tref) for the IAE V2533-A5, read off 112
# takeoff-analysis pages of the A321-231 ODM (issue 10 SEP 13). Tref is the
# temperature above which thrust starts falling off — the knee in every
# curve in AIRBUS_TAKEOFF_THRUST below.
#
# Not used by the lookup. It is kept for two reasons. First, it is an
# independent check that held: the ODM puts Tref at 30C for every field
# between 10 and 82 ft, and the KMIA flex sweep — measured in the sim,
# from an unrelated source — goes flat through 25/30 and breaks at 31.
# Second, it says where new samples are worth taking. Interpolation error
# is worst across the knee, so a temperature curve that straddles its
# altitude's Tref without a sample near it is the one to fill in next.
#
# The relationship flattens with altitude (~205 ft per degree near the
# surface, ~655 ft per degree by 3200 ft), so this must not be
# extrapolated linearly — doing so puts Tref at 14C for 5020 ft, whereas
# the measured knee at KFNL is 24C.
IAE_V2533_TREF = {   # mean field elevation (ft): Tref (C)
    36: 30, 201: 29, 531: 28, 754: 27, 1551: 23,
    1788: 22, 2154: 21, 2492: 20, 3266: 19,
}



def _interp_curve(curve, x, max_gap, max_extrap=None):
    """Linear interpolation along one temperature curve ({temp: value}).
    Returns None when the bracketing samples are further apart than
    max_gap, rather than drawing a straight line across an unmeasured
    stretch.

    Past either end it clamps, which suits a hand-measured curve whose
    ends are just where sampling stopped. Pass max_extrap to bound that: a
    published table is ragged where the ENVELOPE ends, not where someone
    got tired, so clamping one sideways into an uncertified corner invents
    a certified-looking number. Beyond max_extrap past the last sample,
    return nothing instead."""
    if not curve:
        return None
    if x in curve:          # exact sample — never subject to the gap guard
        return curve[x]
    ks = sorted(curve)
    if x <= ks[0]:
        return None if max_extrap is not None and (ks[0] - x) > max_extrap else curve[ks[0]]
    if x >= ks[-1]:
        return None if max_extrap is not None and (x - ks[-1]) > max_extrap else curve[ks[-1]]
    for a, b in zip(ks, ks[1:]):
        if a <= x <= b:
            if max_gap is not None and (b - a) > max_gap:
                return None
            return curve[a] + (curve[b] - curve[a]) * ((x - a) / (b - a))
    return None



# ---------------------------------------------------------------------------
# 757/767 takeoff thrust
#
# Source: X-Plane's Boeing767-Extended perfData/<variant>/toga.txt —
# transcribed, then CHECKED. All 91 cells of the RB211-535E4 grid match the
# ATI 757-200 FCOM Vol 1, PI.10.10 "Takeoff EPR", exactly: same altitudes
# (-1000..10000), same OATs (70..10 & below), same values. So this is not
# sim-invented data, whatever its file lived in — for that variant it is the
# real manual. The other nine share its lineage but have not been checked
# against a manual; if one ever disagrees with a real FCOM, the FCOM wins.
#
# The FCOM's base table is for PACKS ON, ANTI-ICE OFF. It also publishes
# bleed corrections (packs off +0.01; engine anti-ice 0.00 to -0.01; engine
# & wing anti-ice -0.01 to -0.02, by altitude band) which are NOT applied
# here — get_takeoff_thrust has no bleed argument beyond apu_on, and adding
# one is a change to its signature rather than to this table.
#
# One grid answers both TOGA and FLEX, and the FCOM says so: PI.10.10 puts
# "Assumed Temperature Reduced Thrust" on the same page as the takeoff EPR
# grid, with no second grid — you read this one at the assumed temperature.
# What it adds is a floor: a MIN TAKEOFF EPR ALLOWED for each actual-OAT
# max EPR, at 25% thrust reduction. That floor is recorded on the 535E4
# entry as 'flex_min_epr' (the FULL column; TO1/TO2 derates are not modelled
# here) and applied by get_takeoff_thrust. The other variants have no floor
# because no manual for them has been read — better nothing than a limit
# invented by analogy.
#
# No flex_oat_coeff on the GE entries. The Airbus CFM tables needed one
# because their flex rows were not even monotonic in assumed temperature
# without it; there is no equivalent evidence here, and inventing a
# correction to match a shape nobody has measured would be a curve fit
# dressed as physics.
#
# GE is rated in N1, PW and RR in EPR — the same split the A320 family has
# between CFM and IAE.
# ---------------------------------------------------------------------------


def _interp_grid(grid, temp, altitude, max_alt_gap=None, max_temp_gap=None,
                 alt_snap=None, max_temp_extrap=None, max_alt_extrap=None):
    """Temperature curve within each bracketing altitude, then blend across
    altitude. Returns None if either axis can't be resolved."""
    if not grid:
        return None
    try:
        temp, altitude = float(temp), float(altitude)
    except (TypeError, ValueError):
        return None
    alts = sorted(grid)
    nearest = min(alts, key=lambda a: abs(a - altitude))
    if altitude in grid:
        # An exact altitude is that column, not a blend of it with its
        # neighbour. Without this the bracket search pairs it with the
        # column below and needs BOTH curves to resolve, so one gap in a
        # neighbouring column takes out a cell that is present and exact.
        lo = hi = int(altitude) if float(altitude).is_integer() else altitude
    elif alt_snap is not None and abs(nearest - altitude) <= alt_snap:
        lo = hi = nearest
    elif altitude <= alts[0]:
        if max_alt_extrap is not None and (alts[0] - altitude) > max_alt_extrap:
            return None
        lo = hi = alts[0]
    elif altitude >= alts[-1]:
        if max_alt_extrap is not None and (altitude - alts[-1]) > max_alt_extrap:
            return None
        lo = hi = alts[-1]
    else:
        lo = hi = alts[0]
        for a, b in zip(alts, alts[1:]):
            if a <= altitude <= b:
                lo, hi = a, b
                break
        if max_alt_gap is not None and (hi - lo) > max_alt_gap:
            return None
    v_lo = _interp_curve(grid[lo], temp, max_temp_gap, max_temp_extrap)
    if lo == hi:
        return v_lo
    v_hi = _interp_curve(grid[hi], temp, max_temp_gap, max_temp_extrap)
    if v_lo is None or v_hi is None:
        return None
    return v_lo + (v_hi - v_lo) * ((altitude - lo) / (hi - lo))


def _interp_flex_by_oat(grid, toga_grid, oat, assumed_temp, altitude):
    """Interpolate captured PA × actual-OAT × FLEX-temperature surfaces.

    For each actual-OAT slice, TOGA is the no-reduction endpoint at an
    assumed temperature equal to actual OAT.  Adding that measured endpoint
    lets low FLEX values between OAT and the first captured FLEX setting be
    interpolated instead of being treated as out-of-range extrapolation.
    """
    try:
        oat, assumed_temp, altitude = map(float, (oat, assumed_temp, altitude))
    except (TypeError, ValueError):
        return None
    if assumed_temp <= oat:
        return _interp_grid(toga_grid, oat, altitude, 2500, 10,
                            max_temp_extrap=0, max_alt_extrap=0)
    first_flex = min(temp for rows in grid.values()
                     for curve in rows.values() for temp in curve)
    if oat < assumed_temp < first_flex:
        # Interpolate actual OAT before bridging to the first FLEX sample.
        # Anchoring each OAT slice independently loses the upper slice when
        # its OAT exceeds the requested FLEX (e.g. OAT31 / FLEX35).
        maximum = _interp_grid(toga_grid, oat, altitude, 2500, 10,
                               max_temp_extrap=0, max_alt_extrap=0)
        reduced = _interp_flex_by_oat(grid, toga_grid, oat, first_flex, altitude)
        if maximum is None or reduced is None:
            return None
        return maximum + (reduced - maximum) * ((assumed_temp - oat) / (first_flex - oat))
    altitude_curve = {}
    for pa, oat_rows in grid.items():
        oat_curve = {}
        for actual_oat, flex_curve in oat_rows.items():
            anchored_curve = dict(flex_curve)
            toga_value = (toga_grid.get(pa) or {}).get(actual_oat)
            if toga_value is not None:
                anchored_curve[actual_oat] = toga_value
            value = _interp_curve(anchored_curve, assumed_temp, 30, 0)
            if value is not None:
                oat_curve[actual_oat] = value
        value = _interp_curve(oat_curve, oat, 10, 0)
        if value is not None:
            altitude_curve[pa] = value
    return _interp_curve(altitude_curve, altitude, 2500, 0)


def derate_from_thrust_setting(thrust_setting):
    """'D-TO1' -> 'TO1'. SimBrief's TLR names the rating in <thrust_setting>:
    D-TO1/D-TO2 for the derates, TO or TOGA for full thrust. D-TO1, TO1 and
    TO-1 are the same rating written three ways and all resolve alike.

    Anything else that looks like a derate is returned as-is rather than
    treated as full thrust, so an unrecognised rating reaches
    get_takeoff_thrust, finds no grid, and shows nothing. A blank is
    honest; printing TOGA numbers to a crew who selected a derate is not.
    """
    s = (thrust_setting or '').strip().upper().replace(' ', '')
    derated = s.startswith('D-')
    if derated:
        s = s[2:]
    # D-TO1, TO1 and TO-1 are the same rating written three ways.
    s = s.replace('-', '')
    if not s or s in ('TO', 'TOGA', 'MAX', 'XXX'):
        return None
    if re.fullmatch(r'TO[1-9]', s):
        return s
    # Only the D- prefix and the TO-n family name a derate. Everything else
    # a TLR might carry — FLEX, ALT TO, an Airbus label — is a way of
    # describing full thrust, and must not be read as a derate nobody has a
    # table for: that would blank the value on aircraft this has nothing to
    # do with. An unrecognised D- rating still blanks, because there the
    # prefix says a derate really was selected.
    return s if derated else None


def _767_assumed_temperature_n1(tables, oat, assumed_temp, altitude, packs_off):
    """FCOM PI.10.13-.14, full TO only; no extrapolation into blank cells."""
    import math
    try:
        oat, assumed_temp, altitude = map(float, (oat, assumed_temp, altitude))
    except (TypeError, ValueError):
        return None
    if not all(map(math.isfinite, (oat, assumed_temp, altitude))):
        return None
    minimum_temp = _interp_curve(tables['minimum_temperature'], altitude, 1000, 0)
    if minimum_temp is None or assumed_temp < minimum_temp or assumed_temp <= oat:
        return None
    value = _interp_grid(tables['limit'], assumed_temp, oat,
                         max_alt_gap=10, max_temp_gap=5,
                         max_temp_extrap=0, max_alt_extrap=0)
    # The adjustment's 32C row covers all lower assumed temperatures.
    adjustment = _interp_grid(tables['altitude_adjustment'], max(32, assumed_temp),
                              altitude, max_alt_gap=1000, max_temp_gap=10,
                              max_temp_extrap=0, max_alt_extrap=0)
    # The minimum-N1 table's zero row covers actual OAT of zero and below.
    floor = _interp_grid(tables['minimum_n1'], max(0, oat), altitude,
                         max_alt_gap=1000, max_temp_gap=5,
                         max_temp_extrap=0, max_alt_extrap=0)
    if value is None or adjustment is None or floor is None:
        return None
    if packs_off:
        value += _interp_curve({-2000: 0.3, 3000: 0.3, 4000: 0.4,
                                5000: 0.5, 8000: 0.5}, altitude, 5000, 0)
    value += adjustment
    # Reject an assumed temperature that exceeds the published reduction
    # limit, rather than printing a capped N1 beside an incompatible AT.
    if value < floor:
        return None
    return round(value, 1)


def get_takeoff_thrust(icao_code, engine, oat, altitude, assumed_temp=None, packs_off=False, anti_ice=None,
                       derate=None,
                       apu_on=False, thrust_rating=26, md8x_rating='max'):
    """Max or reduced takeoff thrust for supported aircraft.

    Pass assumed_temp for reduced thrust. The 767 CF6 uses the published
    actual-OAT/assumed-temperature procedure; other types select their flex
    grid. Without assumed_temp the TOGA grid is read at actual OAT.

    Returns {'param': 'EPR'|'N1', 'value': float, 'engine': ..., 'flex': bool}
    or None when the engine is unrecognised, there's no grid for that
    combination, or the request falls in an unmeasured gap. None always
    means "show nothing", never a substituted value.
    """
    try:
        oat, altitude = float(oat), float(altitude)
        if assumed_temp is not None:
            assumed_temp = float(assumed_temp)
    except (TypeError, ValueError):
        return None
    icao = (icao_code or '').upper()
    if icao in {'B738', 'B38M'}:
        expected_engine = 'CFM56-7B' if icao == 'B738' else 'LEAP-1B'
        if not str(engine or '').upper().replace('-', '').startswith(expected_engine.replace('-', '')):
            return None
        if derate:
            return None  # 737 uses explicit thrust_rating, not 757 TO1/TO2 labels.
        if assumed_temp is not None:
            result = get_reduced_thrust_n1(icao, thrust_rating, assumed_temp, altitude, oat=oat)
        else:
            result = get_speed_other(icao, oat=oat, altitude=altitude,
                                     thrust_rating=thrust_rating)
        if not result:
            return None
        value = result['n1']
        if packs_off:
            value = result['n1_pack_off']
        return {'param': 'N1', 'value': value, 'engine': expected_engine,
                'flex': assumed_temp is not None, 'provisional': False}
    if icao in {'MD80', 'MD83', 'MD88', 'S80'}:
        if 'JT8D219' not in str(engine or '').upper().replace('-', '') or derate:
            return None
        result = get_speed_other('MD83', oat=oat, altitude=altitude,
                                 assumed_temp=assumed_temp, md8x_rating=md8x_rating)
        if not result:
            return None
        value = result['epr']
        if packs_off:
            value += result['corrections'].get('packs_off', 0)
        return {'param': 'EPR', 'value': round(value, 2), 'engine': 'JT8D-219',
                'flex': assumed_temp is not None, 'provisional': False}
    family, param = engine_family(engine)
    if not family:
        return None
    icao = (icao_code or '').upper()
    # Temporary correction for SimBrief profiles which identify a 767-400ER
    # as the lower-rated B7F. The B764 N1 data and the installed aircraft use
    # the B8F; keep this exception airframe-specific so a real B7F on another
    # 767 can never borrow the B8F grid.
    if icao in {'B764', 'B764F'} and family == 'CF6-80C2B7F':
        warning_key = (icao, family)
        if warning_key not in _ENGINE_CORRECTIONS_WARNED:
            LOG.warning("Correcting %s engine designation %r from CF6-80C2B7F to CF6-80C2B8F",
                        icao, engine)
            _ENGINE_CORRECTIONS_WARNED.add(warning_key)
        family = 'CF6-80C2B8F'
        param = 'N1'
    entry = _TAKEOFF_THRUST.get((icao, family))
    if not entry:
        return None
    flex = assumed_temp is not None
    if flex and entry.get('assumed_temperature'):
        if derate:
            return None  # No published TO1/TO2 assumed-temperature procedure.
        value = _767_assumed_temperature_n1(entry['assumed_temperature'], oat,
                                             assumed_temp, altitude, packs_off)
        if value is None:
            return None
        return {'param': 'N1', 'value': value, 'engine': family,
                'flex': True, 'provisional': False}
    # A table indexed by temperature answers both questions: TOGA is it read
    # at the actual OAT, flex is it read at the assumed temperature. Only a
    # type with a separate flex grid
    # needs one of its own.
    # A derate is a different thrust rating with its own published grid, not
    # a percentage taken off this one — TO1 at 55C reads 103.6 where full
    # thrust reads 106.1, which is not 10% of anything. Unknown derate on a
    # type that has none returns nothing rather than quietly giving full
    # thrust: showing TOGA to someone who asked for TO1 is the dangerous
    # direction.
    _grids = entry
    if derate:
        _grids = (entry.get('derates') or {}).get(str(derate).strip().upper())
        if not _grids:
            return None
        if not isinstance(_grids, dict) or 'toga' not in _grids:
            _grids = {'toga': _grids}

    selected_grid = (_grids.get('flex') or _grids.get('toga')) if flex else _grids.get('toga')
    temp_extrap = entry.get('max_temp_extrap')
    if flex and entry.get('flex_by_oat'):
        value = _interp_flex_by_oat(
            entry['flex_by_oat'], entry['toga'], oat, assumed_temp, altitude)
    else:
        value = _interp_grid(
            selected_grid,
            assumed_temp if flex else oat, altitude,
            entry.get('max_alt_gap'), entry.get('max_temp_gap'),
            entry.get('alt_snap'),
            temp_extrap, entry.get('max_alt_extrap'),
        )
    if value is None:
        return None
    # N1-rated engines need the ACTUAL OAT even under flex. N1 is a shaft
    # speed, so the speed that delivers the assumed temperature's thrust
    # still depends on the air actually going through the engine; EPR, a
    # pressure ratio, is near enough independent of it (confirmed on the
    # real AA IAE sheets, where flex 37 reads 1.56 at OAT 18 and 26 alike).
    # Without this term the four real CFM flex rows aren't even monotonic
    # in assumed temp — AT 45 reads 93.2 while AT 46 reads 92.1. Applying
    # it straightens them into a curve of near-constant slope, which is why
    # this is a correction and not a curve fit.
    if flex and entry.get('flex_oat_coeff'):
        if oat is None:
            return None
        value += entry['flex_oat_coeff'] * (oat - entry['flex_oat_ref'])
    # Flex may not be reduced below the manual's floor for the day's actual
    # OAT. Without this a cold day would happily flex to an EPR the FCOM
    # forbids — the reduction is capped at 25% of thrust, not unlimited.
    if flex and entry.get('flex_min_epr') and oat is not None:
        full = _interp_grid(_grids.get('toga'), oat, altitude,
                            entry.get('max_alt_gap'), entry.get('max_temp_gap'),
                            entry.get('alt_snap'))
        if full is not None:
            floors = entry['flex_min_epr']
            key = min(floors, key=lambda k: abs(k - full))
            if abs(key - full) <= 0.03:
                value = max(value, floors[key])

    # Engine-bleed corrections, where the manual publishes them. Only the
    # 535E4 does here, so every other type is unaffected rather than being
    # given a delta borrowed from a different engine.
    _bleeds = entry.get('bleed_corrections') or {}
    if _bleeds and altitude is not None:
        def _band(rows):
            for ceiling, delta in rows:
                if ceiling is None or altitude <= ceiling:
                    return delta
            return 0.0
        if packs_off and 'packs_off' in _bleeds:
            value += _band(_bleeds['packs_off'])
        _ai = (anti_ice or '').strip().lower()
        if _ai in ('engine', 'eng') and 'engine_anti_ice' in _bleeds:
            value += _band(_bleeds['engine_anti_ice'])
        elif _ai in ('engine_wing', 'wing', 'both') and 'engine_wing_anti_ice' in _bleeds:
            value += _band(_bleeds['engine_wing_anti_ice'])

    if apu_on:
        value += (entry.get('bleed_adjust') or {}).get('apu_on', 0.0)
        if not flex:
            value += entry.get('max_apu_on_delta', 0.0)
    return {
        'param': entry.get('param', param),
        'value': round(value, 2 if param == 'EPR' else 1),
        'engine': family,
        'flex': flex,
        # True only for a grid that was never transcribed from a manual.
        # The caller is expected to mark it on the sheet — an unmarked
        # provisional number is indistinguishable from a verified one,
        # which is the failure this flag exists to prevent.
        'provisional': bool(entry.get('provisional')),
    }
