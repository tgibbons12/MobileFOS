"""PBS / Smart Routes fleet codes -> ICAO type. See server.py for the policy:
an unmapped code passes through unchanged, so unknown codes stay out."""

FLEET_TYPE_ICAO = {
    "19E": "A319", "19F": "A319", "19S": "A319",
    "1NX": "A21N",
    "20N": "A20N",
    "21A": "A321", "21C": "A321", "21D": "A321", "21S": "A321",
    "21Q": "A21N",
    "2NX": "A21N", "2NY": "A21N",
    "32A": "A320", "32B": "A320", "32C": "A320", "32S": "A320",
    "32N": "A20N",
    "39E": "B739",
    "39N": "A339",
    "738": "B738",
    "73G": "B737",
    "73S": "B738", "73W": "B738",
    "75E": "B753",
    "75F": "B752", "75P": "B752", "75S": "B752",
    "76F": "B763", "76J": "B763", "76T": "B763",
    "77E": "B772",
    "7M8": "B38M",
    "DH4": "DH8D",
    "E70": "E170",
    "E7L": "E175", "E7S": "E175", "E7W": "E175",
    "E90": "E190",
    "E95": "E195",
    # --- 4-character sub-fleet codes (Smart Routes "AC CODE" column) ---
    # Same reference, newer scheme — most of the network moved to 4-char
    # codes while the 3-char ones above stayed in use, so both forms have
    # to resolve.
    "319S": "A319", "319W": "A319", "H319": "A319",
    # F320 (CFM sharklet), 320S (IAE sharklet) and H205 are all A320ceo —
    # engine/winglet sub-variants, which the ICAO type code doesn't
    # distinguish. Worth knowing if SimBrief airframe selection ever needs
    # to tell a CFM56 A320 from a V2500 one: that detail is lost here.
    "320S": "A320", "F320": "A320", "H205": "A320", "H320": "A320",
    "320N": "A20N",
    "321F": "A321", "321K": "A321", "321R": "A321", "321T": "A321",
    "F321": "A321",
    "321E": "A21N", "321L": "A21N", "321N": "A21N", "321X": "A21N",
    "330N": "A339", "339N": "A339",
    "738K": "B738", "738R": "B738",
    "738M": "B38M",
    "772E": "B772", "S80": "MD80",
    "E4X": "E45X",
    "EMJ": "E145", "ERD": "E145",
}


def fleet_type_icao(code):
    code = (code or "").strip().upper()
    return FLEET_TYPE_ICAO.get(code, code)
