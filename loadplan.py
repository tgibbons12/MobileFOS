"""
FF 767 / 757 / MD-11 loadplan generator.

Pulls the latest SimBrief OFP for a username and prints an index/moment
weight-and-balance loadsheet plus a deck-diagram loadplan, modelled on the
Atlas Air computerised loadsheet (index build-up, %MAC balance conditions,
ACM sensitivity table, take-off fuel / TOGW matrix, per-ULD deck diagram).
"""

import requests
import random
import os
import datetime
import xml.etree.ElementTree as ET
import json
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

CONFIG_PATH = os.path.expanduser(
    "~/Library/Application Support/FF767Loadsheet/config.json"
)

# ── Page constants ──────────────────────────────────────────────────────────
PAGE_W, PAGE_H = letter          # 612 x 792, portrait
M          = 36                  # page margin (pts)
LBL        = "Helvetica-Bold"    # form labels
LBLR       = "Helvetica"         # form labels, light
DAT        = "Courier"           # numeric data (keeps columns aligned)
DATB       = "Courier-Bold"

IDX_K      = 50000.0             # index scaling divisor
REL        = "Rel. 5.0.1"       # loadsheet software build string

# =============================================================================
# Crew / agent names
# =============================================================================
_FIRST = [
    "James","Michael","Robert","David","William","Richard","Thomas","Charles",
    "Daniel","Matthew","Kevin","Brian","Edward","Steven","Timothy","Jason",
    "Jeffrey","Gary","Eric","Scott","Mark","Anthony","Donald","Kenneth",
    "Sandra","Patricia","Karen","Linda","Barbara","Susan","Lisa","Nancy",
]
_LAST = [
    "Knight","Harris","Walker","Young","Allen","King","Wright","Scott",
    "Torres","Nguyen","Hill","Flores","Green","Adams","Nelson","Baker",
    "Hall","Rivera","Campbell","Mitchell","Carter","Roberts","Gomez","Blakely",
    "Hasler","Sheets","Archuleta","Hernandez","Cross","Doyle","Bello","Munoz",
]

def _person_name(rng):
    """'BLAKELY R' style, surname first, as on the Atlas sheet."""
    return f"{rng.choice(_LAST).upper()} {rng.choice(_FIRST)[0]}"

def _full_name(rng):
    """'Blakely Ricky Nelson' style, as on the General Declaration."""
    return f"{rng.choice(_LAST)} {rng.choice(_FIRST)} {rng.choice(_FIRST)}"

_HANDLERS = ["Strat Air", "Swissport", "WFS", "Alliance", "Menzies", "PrimeFlight"]

# =============================================================================
# ICAO -> airline name
# =============================================================================
ICAO_AIRLINES = {
    "FDX": "FedEx Express",      "UPS": "UPS Airlines",
    "ABX": "ABX Air",            "GTI": "Atlas Air",
    "POL": "Polar Air Cargo",    "ATI": "Air Transport International",
    "KFS": "Kalitta Air",        "NAC": "Northern Air Cargo",
    "NCR": "National Air Cargo", "OO":  "SkyWest Airlines",
    "AMX": "AeroMexico Cargo",   "SNC": "Sun Country Airlines",
    "EIA": "Empire Airlines",    "CSQ": "Cargojet Airways",
    "TOF": "Transcarga",         "AJT": "Amerijet International",
    "CPT": "Capital Cargo",      "LLC": "Southern Air",
    "SOU": "Southern Air Transport","WHT": "World Airways",
    "WOA": "World Air Holdings", "AAL": "American Airlines",
    "DAL": "Delta Air Lines",    "UAL": "United Airlines",
    "SWA": "Southwest Airlines", "KAL": "Korean Air Cargo",
    "CPA": "Cathay Pacific Cargo","QFA": "Qantas Freight",
    "LCO": "Lufthansa Cargo",    "ACA": "Air Canada Cargo",
    "AFR": "Air France Cargo",   "BAW": "British Airways World Cargo",
    "EAL": "European Air Transport","DHL": "DHL Air",
    "MAS": "Malaysia Airlines",  "SIA": "Singapore Airlines Cargo",
    "ETH": "Ethiopian Airlines", "UAE": "Emirates SkyCargo",
    "QTR": "Qatar Airways Cargo","THA": "Thai Airways",
    "CLX": "Cargolux",           "MPH": "Martinair Holland",
    "RUS": "Aeroflot Cargo",     "CAO": "Air China Cargo",
    "CSN": "China Southern Cargo","CES": "China Eastern Cargo",
    "JAL": "Japan Airlines",     "ANA": "ANA Cargo",
    "ICE": "Icelandair",         "TUA": "Turkmenistan Airlines",
    "SVA": "Saudia Cargo",       "IAW": "Iraqi Airways",
    "TCA": "Air Transat",        "AZU": "Azul Cargo",
    "TAM": "LATAM Cargo",        "BOG": "Bogota Airlines",
    "AVA": "Avianca Cargo",      "CMP": "Copa Airlines",
}

def get_airline_name(icao_callsign):
    if not icao_callsign:
        return "FF AIR"
    code = icao_callsign[:3].upper()
    return ICAO_AIRLINES.get(code, f"{code} AIR")

# =============================================================================
# Aircraft configurations
# =============================================================================
#   main_deck / lower_deck : (label, balance-arm-in)   single row of pallets
#   arms are laid out symmetrically about  lemac + 0.22*mac  so a balanced
#   load sits ~22 %MAC.  index(w) = w*(arm - idx_ref)/IDX_K.
def _arms(n, center, pitch):
    return [round(center + pitch * (i - (n - 1) / 2)) for i in range(n)]

def _deck(labels, center, pitch):
    return list(zip(labels, _arms(len(labels), center, pitch)))

AIRCRAFT_CONFIG = {
    "B763": {
        "label": "767", "type_name": "B767-3 BCF", "oew": 198000,
        "limits": {"zfw": 309000, "tow": 346658, "ldw": 326000, "taxi": 348158},
        "cg_env": (7.0, 35.0),
        "lemac": 862.3, "mac": 199.7,
        "idx_ref": 906, "bow_arm": 910, "fuel_arm": 881, "acm_arm": 300,
        "acm_unit": 200,
        "main_deck": _deck(["A1", "2", "3", "4", "5", "6", "7", "8", "9",
                            "10", "11", "12", "A13"], 906, 100),
        "lower_deck": _deck(["11", "12", "13", "14", "21", "22", "23", "24",
                             "31", "32", "33", "34", "41", "42", "43"], 906, 80),
        "bulk": ("5", 1520),
        "pallet_weight": 9800,
        "main_max": 9800, "lower_max": 5000, "bulk_max": 4000,
    },
    "B752": {
        "label": "757", "type_name": "B757-2 PCF", "oew": 117500,
        "limits": {"zfw": 198000, "tow": 255000, "ldw": 210000, "taxi": 256000},
        "cg_env": (7.0, 32.0),
        "lemac": 650.0, "mac": 180.0,
        "idx_ref": 690, "bow_arm": 694, "fuel_arm": 665, "acm_arm": 120,
        "acm_unit": 190,
        "main_deck": _deck(["A", "1", "2", "3", "4", "5", "6", "7", "8", "9",
                            "10", "11", "12", "13", "14"], 690, 82),
        "lower_deck": _deck(["11", "12", "13", "14", "41", "42", "43", "44"],
                            690, 95),
        "bulk": ("5", 1080),
        "pallet_weight": 3840,
        "main_max": 3840, "lower_max": 2400, "bulk_max": 2000,
    },
    # MD-11F: the sim EFB exposes 4 upper-deck zones + 3 lower compartments,
    # all counting against max payload.  fuel_arm is AFT of the CG reference
    # so adding fuel drives the CG aft (TO-CG > ZF-CG), as on the real MD-11.
    "MD11": {
        "label": "MD11", "type_name": "MD-11 F", "oew": 253300,
        "limits": {"zfw": 491500, "tow": 630500, "ldw": 491500, "taxi": 632500},
        "cg_env": (9.0, 35.0),
        "lemac": 1289.6, "mac": 297.3,
        "idx_ref": 1355, "bow_arm": 1370, "fuel_arm": 1450, "acm_arm": 700,
        "acm_unit": 200,
        "main_deck": [("U-FWD", 1050, 55000), ("U-MID", 1350, 50000),
                      ("U-OVW", 1550, 38000), ("U-AFT", 1900, 25000)],
        "lower_deck": [("L-FWD", 1100, 55000), ("L-CTR", 1400, 40000),
                       ("L-AFT", 1750, 12000)],
        "main_max": 45000, "lower_max": 40000,
    },
}

# =============================================================================
# Config helpers
# =============================================================================
def load_config():
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r") as f:
            return json.load(f)
    return {}

def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, "w") as f:
        json.dump(cfg, f)

def load_username():
    return load_config().get("username", "")

def save_username(u):
    cfg = load_config(); cfg["username"] = u; save_config(cfg)

# =============================================================================
# SimBrief fetch
# =============================================================================
def fetch_simbrief_xml(username):
    url = f"https://www.simbrief.com/api/xml.fetcher.php?username={username}"
    r = requests.get(url); r.raise_for_status()
    return ET.fromstring(r.content)

# =============================================================================
# Cargo distribution  (deterministic, fwd-to-aft, proportional to capacity)
# =============================================================================
def _distribute_load(total, caps, rng):
    cap_sum = sum(caps) or 1
    total   = max(0, int(total))
    if total >= cap_sum:
        w = list(caps)
        w[-1] += total - cap_sum
        return w
    w = [int(total * c / cap_sum) for c in caps]
    for i in range(len(w) - 1):
        span = int(0.18 * w[i]) if w[i] else 0
        if span:
            j = rng.randint(-span, span)
            j = max(-w[i], min(caps[i + 1] - w[i + 1], j))
            w[i] -= j
            w[i + 1] += j
    diff, k = total - sum(w), 0
    while diff and k < 100000:
        idx  = k % len(w)
        step = 1 if diff > 0 else -1
        if 0 <= w[idx] + step <= caps[idx]:
            w[idx] += step
            diff   -= step
        k += 1
    return w

def _idx(w, arm, ref):
    return w * (arm - ref) / IDX_K

def _pct_mac(w, index, ref, lemac, mac):
    if w <= 0:
        return 0.0
    cg = ref + index * IDX_K / w
    return (cg - lemac) / mac * 100.0

# =============================================================================
# SimBrief XML -> loadplan data
# =============================================================================
def parse_simbrief(root, agent_name=""):
    flight_number = root.findtext("general/flight_number", default="XXXX")
    dep      = root.findtext("origin/icao_code",       default="XXXX")
    arr      = root.findtext("destination/icao_code",  default="XXXX")
    callsign = root.findtext("atc/callsign",           default=flight_number)
    icaocode = root.findtext("aircraft/icaocode",      default="B763").strip()
    reg      = root.findtext("aircraft/reg",           default="N000FF").strip()

    cfg = AIRCRAFT_CONFIG.get(icaocode)
    if not cfg:
        raise ValueError(f"Unsupported aircraft type: {icaocode}")

    oew    = cfg["oew"]
    limits = cfg["limits"]
    ref    = cfg["idx_ref"]
    lemac, mac = cfg["lemac"], cfg["mac"]
    cg_lo, cg_hi = cfg["cg_env"]

    dep_iata = dep[1:] if len(dep) == 4 and dep[0] in "KCPMTU" else dep
    arr_iata = arr[1:] if len(arr) == 4 and arr[0] in "KCPMTU" else arr

    now  = datetime.datetime.now(datetime.timezone.utc)
    rng  = random.Random(f"{callsign}|{dep}|{arr}|{now:%Y-%m-%d}")

    def _num(*paths):
        for p in paths:
            v = (root.findtext(p) or "").strip()
            if v:
                try:
                    return int(float(v))
                except ValueError:
                    pass
        return 0

    # SimBrief carries ACMs / supernumeraries in the passenger fields, so
    # pax_count is the ACM count and pax_weight is the per-head weight.
    acm_count    = _num("weights/pax_count")
    acm_unit     = _num("weights/pax_weight") or cfg["acm_unit"]
    acm_wt       = acm_count * acm_unit
    cargo_total  = _num("weights/cargo")
    ramp_fuel    = _num("fuel/plan_ramp")
    taxi_fuel    = _num("fuel/taxi") or 1400
    #  trip / enroute burn: SimBrief calls it enroute_burn (no 'plan_trip')
    trip_fuel    = _num("fuel/enroute_burn", "fuel/plan_trip")
    takeoff_fuel = _num("fuel/plan_takeoff") or max(0, ramp_fuel - taxi_fuel)
    land_fuel    = _num("fuel/plan_landing") or max(0, takeoff_fuel - trip_fuel)

    # ── station list: main deck + lower deck (+ bulk if the type has one) ──
    #   deck entries are (label, arm) or (label, arm, cap); cap falls back to
    #   the type's main_max / lower_max.
    def _mk(entries, deck, dflt):
        return [dict(label=e[0], arm=e[1], deck=deck,
                     max_lb=e[2] if len(e) > 2 else dflt) for e in entries]

    stations = (_mk(cfg["main_deck"], "M", cfg["main_max"]) +
                _mk(cfg["lower_deck"], "L", cfg["lower_max"]))
    if "bulk" in cfg:
        stations.append(dict(label=cfg["bulk"][0], arm=cfg["bulk"][1],
                             deck="B", max_lb=cfg["bulk_max"]))
    pallet_weight = cfg.get("pallet_weight", 0)
    pallet_count = 0
    cargo_remainder = cargo_total
    if pallet_weight:
        if cargo_total < 0:
            raise ValueError("Cargo weight cannot be negative")
        main_positions = [i for i, st in enumerate(stations) if st["deck"] == "M"]
        cargo_positions = [i for i, st in enumerate(stations) if st["deck"] != "M"]
        pallet_count = min(cargo_total // pallet_weight, len(main_positions))
        cargo_remainder = cargo_total - pallet_count * pallet_weight
        if cargo_remainder > sum(stations[i]["max_lb"] for i in cargo_positions):
            raise ValueError("Cargo exceeds available pallet and lower-deck capacity")
        wts = [0] * len(stations)
        # Fill central positions first, alternating forward and aft.
        ordered = sorted(main_positions,
                         key=lambda i: (abs(stations[i]["arm"] - ref), i))
        for i in ordered[:pallet_count]:
            wts[i] = pallet_weight
        # Proportional lower-deck cargo allocation, bounded by station capacity.
        caps = [stations[i]["max_lb"] for i in cargo_positions]
        capacity = sum(caps)
        cargo_wts = [cargo_remainder * cap // capacity for cap in caps]
        remaining = cargo_remainder - sum(cargo_wts)
        for j, cap in enumerate(caps):
            added = min(remaining, cap - cargo_wts[j])
            cargo_wts[j] += added
            remaining -= added
        for i, weight in zip(cargo_positions, cargo_wts):
            wts[i] = weight
    else:
        wts = _distribute_load(cargo_total, [s["max_lb"] for s in stations], rng)

    # Each station (zone or pallet position) is broken into fictional ULDs on
    # the loadplan pages, summing back to the station weight.  A zone-model
    # deck (few big stations) becomes several pallets; a per-position deck
    # stays one ULD each.
    NOM = {"M": 6500, "L": 3500, "B": 4000}
    PFX = {"M": ["PMC", "PAG", "PAJ", "PLA"], "L": ["AKE", "DQF", "DPE", "AKH"]}
    OWN = ["AMZ", "FF", "JG", "DHL", "UPS"]
    NOTE = ["SHEET", "STACK 4", "STACK 7", "STACK 12", "SAT5", "ONT5/LAX5",
            "HOU1/SAT5", "BUILD-UP", "TRANSIT"]

    def _ulds(total, deck):
        total = int(total)
        if total <= 0:
            return []
        if deck == "B":
            return [dict(id="BULK", wt=total, note="LOOSE", dest=arr_iata)]
        # one ULD for a normal pallet position; split a big zone into several
        n = 1 if total <= 11000 else max(2, min(9, round(total / NOM[deck])))
        base = total // n
        ws = [base] * n
        for i in range(n - 1):
            j = rng.randint(-base // 6, base // 6) if base > 12 else 0
            ws[i] += j
        ws[-1] = total - sum(ws[:-1])
        out = []
        for wv in ws:
            out.append(dict(
                id=f"{rng.choice(PFX[deck])}{rng.randint(10000, 99999)}"
                   f"{rng.choice(OWN)}",
                wt=max(0, wv),
                note=("MT" if wv < 300 else rng.choice(NOTE)),
                dest=arr_iata))
        return out

    for st, w in zip(stations, wts):
        st["weight"] = w
        st["index"]  = _idx(w, st["arm"], ref)
        st["dest"]   = arr_iata
        st["ulds"]   = _ulds(w, st["deck"])

    # ── index build-up ────────────────────────────────────────────────────
    bow_idx = _idx(oew, cfg["bow_arm"], ref)
    acm_idx = _idx(acm_wt, cfg["acm_arm"], ref)
    ttl_idx = sum(s["index"] for s in stations)

    zfw     = oew + acm_wt + cargo_total
    zfw_idx = bow_idx + acm_idx + ttl_idx
    zfw_mac = _pct_mac(zfw, zfw_idx, ref, lemac, mac)

    taxi_idx = _idx(taxi_fuel,    cfg["fuel_arm"], ref)
    tof_idx  = _idx(takeoff_fuel, cfg["fuel_arm"], ref)
    trip_idx = _idx(trip_fuel,    cfg["fuel_arm"], ref)

    tow     = zfw + takeoff_fuel
    tow_idx = zfw_idx + tof_idx
    tow_mac = _pct_mac(tow, tow_idx, ref, lemac, mac)

    ldw     = zfw + land_fuel
    ldw_idx = tow_idx - trip_idx
    ldw_mac = _pct_mac(ldw, ldw_idx, ref, lemac, mac)

    allowed_payload = min(limits["zfw"],
                          limits["tow"] - takeoff_fuel,
                          limits["ldw"] - land_fuel) - (oew + acm_wt)
    underload = allowed_payload - cargo_total

    # ── ACM 0..4 sensitivity + take-off-fuel / TOGW matrix ────────────────
    acm_rows = []
    for n in range(5):
        w_n   = oew + n * acm_unit + cargo_total
        idx_n = bow_idx + _idx(n * acm_unit, cfg["acm_arm"], ref) + ttl_idx
        acm_rows.append((w_n, _pct_mac(w_n, idx_n, ref, lemac, mac), idx_n))

    fuel_steps = [takeoff_fuel + 500 * k for k in range(-3, 4)]
    tof_matrix = []
    for f in fuel_steps:
        cells = []
        for (w_n, _mac_n, idx_n) in acm_rows:
            w   = w_n + max(0, f)
            ix  = idx_n + _idx(max(0, f), cfg["fuel_arm"], ref)
            cells.append((w / 1000.0, _pct_mac(w, ix, ref, lemac, mac)))
        tof_matrix.append((max(0, f), cells))

    stab = round(5.4 - 0.11 * (zfw_mac - cg_lo), 1)

    hazmat = rng.random() < 0.18
    flags = []
    for tag, val, lim in (("ZERO FUEL WEIGHT", zfw, limits["zfw"]),
                          ("TAKE OFF WEIGHT",  tow, limits["tow"]),
                          ("LANDING WEIGHT",   ldw, limits["ldw"])):
        if val > lim:
            flags.append(f"*** {tag} EXCEEDS STRUCTURAL LIMIT ***")
    for tag, mval in (("ZFW", zfw_mac), ("TOW", tow_mac), ("LDG", ldw_mac)):
        if not (cg_lo <= mval <= cg_hi):
            flags.append(f"*** {tag} MAC {mval:.1f}% OUT OF LIMITS "
                         f"({cg_lo:.0f}-{cg_hi:.0f}) ***")

    resolved_agent = agent_name.strip() or _person_name(rng)

    return dict(
        airline=get_airline_name(callsign), type_name=cfg["type_name"],
        acft_label=cfg["label"], icaocode=icaocode,
        flight=callsign, dep=dep, arr=arr, dep_iata=dep_iata, arr_iata=arr_iata,
        reg=reg, acm_count=acm_count, acm_wt=acm_wt,
        cargo_total=cargo_total, stations=stations,
        pallet_weight=pallet_weight, pallet_count=pallet_count,
        cargo_remainder=cargo_remainder,
        oew=oew, bow_idx=bow_idx, acm_idx=acm_idx, ttl_idx=ttl_idx,
        zfw=zfw, zfw_idx=zfw_idx, zfw_mac=zfw_mac,
        taxi_fuel=taxi_fuel, taxi_idx=taxi_idx,
        takeoff_fuel=takeoff_fuel, tof_idx=tof_idx,
        trip_fuel=trip_fuel, trip_idx=trip_idx, land_fuel=land_fuel,
        tow=tow, tow_idx=tow_idx, tow_mac=tow_mac,
        ldw=ldw, ldw_idx=ldw_idx, ldw_mac=ldw_mac,
        limits=limits, cg_env=cfg["cg_env"],
        allowed_payload=allowed_payload, underload=underload,
        acm_rows=acm_rows, tof_matrix=tof_matrix, fuel_steps=fuel_steps,
        stab=stab, min_req_fuel=int(round(takeoff_fuel, -2)),
        hazmat=hazmat, flags=flags,
        agent_name=resolved_agent, handler=rng.choice(_HANDLERS),
        captain=_person_name(rng), fo=_person_name(rng), observer=_person_name(rng),
        crew_full=[_full_name(rng), _full_name(rng), _full_name(rng)],
        isc_name=_full_name(rng), gsc_name=_full_name(rng), mech_name=_full_name(rng),
        gendec_dt=f"{now.strftime('%d-%b-%Y')} {now.strftime('%H:%M')}",
        printout_nr=1, rel=REL,
        date=now.strftime("%d-%b-%Y"), time=now.strftime("%H:%M"),
        prod_time=(now - datetime.timedelta(minutes=2)).strftime("%H:%M"),
        lp_time=(now - datetime.timedelta(minutes=4)).strftime("%H:%M"),
        sched_date=now.strftime("%d/%m/%Y %H:%M"),
        rev_date=(now - datetime.timedelta(days=20)).strftime("%d-%b-%Y"),
    )

# =============================================================================
# Drawing helpers
# =============================================================================
def _t(c, x, y, s, size=7, font=DAT):
    c.setFont(font, size); c.drawString(x, y, str(s))

def _tc(c, x, y, s, size=7, font=DAT):
    c.setFont(font, size); c.drawCentredString(x, y, str(s))

def _tr(c, x, y, s, size=7, font=DAT):
    c.setFont(font, size); c.drawRightString(x, y, str(s))

def _rect(c, x, y, w, h, lw=0.5):
    c.setLineWidth(lw); c.rect(x, y, w, h, stroke=1, fill=0)

def _line(c, x1, y1, x2, y2, lw=0.5):
    c.setLineWidth(lw); c.line(x1, y1, x2, y2)

def _bar(mac_val, lo, hi, width=20):
    """dashed envelope bar with a '#' marker at the CG fraction."""
    cells = ["-"] * width
    for k in range(4, width, 5):
        cells[k] = "+"
    if hi > lo:
        pos = int(round((mac_val - lo) / (hi - lo) * (width - 1)))
        cells[max(0, min(width - 1, pos))] = "#"
    return "|" + "".join(cells) + "|"

def _pallet_summary(d):
    if not d.get("pallet_weight"):
        return ""
    return (f"PALLETS: {d['pallet_count']} x {d['pallet_weight']:,} lb"
            f" = {d['pallet_count'] * d['pallet_weight']:,} lb"
            f"   CARGO: {d['cargo_remainder']:,} lb")

# =============================================================================
# Page 1 -- weight & balance loadsheet
# =============================================================================
def draw_wb_sheet(c, d):
    x0 = M
    xr = PAGE_W - M
    y  = PAGE_H - M - 4

    # ---- header ------------------------------------------------------------
    _t(c, x0, y, d["airline"].upper(), 10, LBL)
    _t(c, x0 + 165, y, d["type_name"], 9, LBL)
    _t(c, x0 + 250, y, "WEIGHT AND BALANCE", 9, LBL)
    _tr(c, xr, y, f"{d['rel']}     Loadsheet Printout NR: {d['printout_nr']}",
        8, LBLR)
    y -= 11
    _t(c, x0 + 165, y, "NORMAL", 8, DAT)
    _t(c, x0 + 250, y, f"PROD. TIME: {d['prod_time']}", 8, DAT)
    y -= 14
    for lx, lab in ((0, "FROM/TO"), (95, "FLIGHT"), (215, "A/C REG"),
                    (300, "ACM"), (345, "DATE"), (470, "TIME")):
        _t(c, x0 + lx, y, lab, 7, LBL)
    y -= 10
    _t(c, x0,       y, f"{d['dep_iata']}/{d['arr_iata']}", 8, DAT)
    _t(c, x0 + 95,  y, d["flight"], 8, DAT)
    _t(c, x0 + 215, y, d["reg"], 8, DAT)
    _t(c, x0 + 300, y, d["acm_count"], 8, DAT)
    _t(c, x0 + 345, y, d["date"], 8, DAT)
    _t(c, x0 + 470, y, d["time"], 8, DAT)
    y -= 10
    _tc(c, PAGE_W / 2, y, f"Data Rev. Date: {d['rev_date']}", 7, LBL)
    y -= 10
    _t(c, x0, y, _pallet_summary(d) or "ALL WEIGHTS IN LB", 7, LBL)
    y -= 8

    # ---- deck grid -------------------------------------------------------
    grid_top = y
    gx, gw = x0 + 6, xr - x0 - 12
    gutter = 24

    def deck_rows(label, items, yy):
        _t(c, gx, yy, f"-----  {label}  " + "-" * 48, 6.5, DAT)
        yy -= 13
        n = len(items)
        step = (gw - gutter) / n
        for i, s in enumerate(items):
            cx = gx + gutter + step * (i + 0.5)
            _tc(c, cx, yy,      s["label"], 6.5, LBL)
            _tc(c, cx, yy - 10, str(s["weight"]), 6.5, DAT)
            _tc(c, cx, yy - 19, f"{s['index']:+.2f}", 5.5, DAT)
        _t(c, gx, yy - 10, "WT",  6, LBL)
        _t(c, gx, yy - 19, "IDX", 5.5, LBL)
        return yy - 27

    mains  = [s for s in d["stations"] if s["deck"] == "M"]
    lowers = [s for s in d["stations"] if s["deck"] in ("L", "B")]
    y = deck_rows("MAIN DECK",  mains,  grid_top - 10)
    y = deck_rows("LOWER DECK", lowers, y - 6)
    y -= 4
    _rect(c, x0, y, xr - x0, grid_top - y, 0.7)
    y -= 20

    # ---- index build-up (left) + conditions (right) ---------------------
    colw, coli = x0 + 210, x0 + 262
    _t(c, colw + 4, y + 12, "WGT LB", 7, LBL)
    _t(c, coli + 8, y + 12, "INDEX", 7, LBL)

    rows = [
        ("BASIC OPERATING WGT", d["oew"],           d["bow_idx"],  ""),
        ("BALLAST",             0,                   0.0,           ""),
        (f"ACM  ({d['acm_count']:02d})", d["acm_wt"], d["acm_idx"], ""),
        ("SWA",                 0,                   0.0,           ""),
        ("TOTAL TRAFFIC LOAD",  d["cargo_total"],    d["ttl_idx"],  ""),
        ("ZERO FUEL WEIGHT",    d["zfw"],  d["zfw_idx"], f"Max: {d['limits']['zfw']}"),
        ("TAXI FUEL",           d["taxi_fuel"],      d["taxi_idx"], ""),
        ("TAKE OFF FUEL",       d["takeoff_fuel"],   d["tof_idx"],  ""),
        ("TAKE OFF WEIGHT",     d["tow"],  d["tow_idx"], f"Op. Max: {d['limits']['tow']}"),
        ("TRIP FUEL",           d["trip_fuel"],     -d["trip_idx"], ""),
        ("LANDING WEIGHT",      d["ldw"],  d["ldw_idx"], f"Max: {d['limits']['ldw']}"),
    ]
    ry = y
    for lab, wt, ix, note in rows:
        _t(c, x0, ry, lab, 7.5, LBL)
        if note:
            _t(c, x0 + 122, ry, f"({note})", 6.5, LBLR)
        _tr(c, colw + 44, ry, f"{int(round(wt))}", 7.5, DAT)
        _tr(c, coli + 38, ry, f"{ix:+.2f}", 7.5, DAT)
        ry -= 11
    _t(c, x0, ry, "ALLOWED PAYLOAD", 7.5, LBL)
    _tr(c, colw + 44, ry, f"{int(round(d['allowed_payload']))}", 7.5, DAT)
    ry -= 11
    _t(c, x0, ry, "IMBALANCE", 7.5, LBL)
    _t(c, x0 + 74, ry, "0 INCH - LB  (Max: 2000000 INCH - LB)", 6.5, DAT)
    ry -= 4

    # right column
    rx = x0 + 330
    yy = y + 2
    _t(c, rx, yy, f"CAPTAIN: {d['captain']}", 7, LBL); yy -= 11
    _t(c, rx, yy, f"NOTOC DG  {'YES' if d['hazmat'] else 'NO'}", 7, DAT); yy -= 9
    _t(c, rx, yy, "NOTOC SC  NO", 7, DAT); yy -= 16
    _t(c, rx, yy, "LMC:", 7, LBL); yy -= 16
    _t(c, rx, yy, "BALANCE CONDITIONS", 7, LBL); yy -= 10
    _t(c, rx + 92, yy, "FWD", 6, LBL)
    _tr(c, rx + 210, yy, "AFT", 6, LBL); yy -= 9
    lo, hi = d["cg_env"]
    for tag, mv in (("ZFW", d["zfw_mac"]), ("TOW", d["tow_mac"]),
                    ("LDG", d["ldw_mac"])):
        _t(c, rx, yy, f"{tag} MAC {mv:5.1f} %", 7, DAT)
        _t(c, rx + 92, yy, f"{lo:.0f}", 6, DAT)
        _t(c, rx + 104, yy, _bar(mv, lo, hi), 7, DAT)
        _tr(c, rx + 214, yy, f"{hi:.0f}", 6, DAT)
        yy -= 9
    yy -= 4
    _t(c, rx, yy, f"UNDERLOAD BEFORE LMC:  {int(round(d['underload']))} LB",
       7, LBL)

    y = min(ry, yy) - 12

    # ---- min fuel / stab boxes ----------------------------------------
    bw = (xr - x0 - 12) / 2
    _rect(c, x0, y - 4, bw, 16)
    _t(c, x0 + 6, y + 1, f"MINIMUM REQUIRED FUEL:  {d['min_req_fuel']}", 7, LBL)
    _rect(c, x0 + bw + 12, y - 4, bw, 16)
    _t(c, x0 + bw + 18, y + 1, f"ACTUAL STAB TRIM:  {d['stab']:.1f}", 7, LBL)
    y -= 24

    # ---- ACM sensitivity table --------------------------------------
    tw = xr - x0
    cw = tw / 6
    rh = 13
    _rect(c, x0, y - 2 * rh - 3, tw, 3 * rh + 3)
    for k in range(1, 6):
        _line(c, x0 + cw * k, y - 2 * rh - 3, x0 + cw * k, y + rh)
    for r, lab in enumerate(("ACM's", "ZFW", "%MAC")):
        yy = y + 2 - r * rh
        _t(c, x0 + 6, yy, lab, 8, LBL)
        if r == 0:
            _line(c, x0, yy - 4, x0 + tw, yy - 4)
    for n in range(5):
        cx = x0 + cw * (n + 1) + cw / 2
        w_n, mac_n, _ix = d["acm_rows"][n]
        _tc(c, cx, y + 2,          str(n), 8, DAT)
        _tc(c, cx, y + 2 - rh,     f"{w_n / 1000:.1f}", 8, DAT)
        _tc(c, cx, y + 2 - 2 * rh, f"{mac_n:.1f}", 8, DAT)
    y -= 2 * rh + 3 + 16

    # ---- take-off fuel / TOGW-%MAC matrix --------------------------
    rows_n = len(d["tof_matrix"])
    fh = 14
    th = fh * (rows_n + 1) + 4
    _rect(c, x0, y - th + fh, tw, th)
    for k in range(1, 6):
        _line(c, x0 + cw * k, y - th + fh, x0 + cw * k, y + fh - 2)
    _t(c, x0 + 6, y, "TO FUEL (LB)", 8, LBL)
    for n in range(5):
        _tc(c, x0 + cw * (n + 1) + cw / 2, y, f"TOGW/%MAC  ({n})", 7, LBL)
    _line(c, x0, y - 4, x0 + tw, y - 4)
    yy = y - fh
    for f, cells in d["tof_matrix"]:
        _tc(c, x0 + cw / 2, yy, f"{f / 1000:.1f}", 8, DAT)
        for n, (togw, mm) in enumerate(cells):
            _tc(c, x0 + cw * (n + 1) + cw / 2, yy, f"{togw:.1f}/{mm:.1f}", 8, DAT)
        yy -= fh
    y = y - th - 18

    # ---- flags ----------------------------------------------------
    for f in d["flags"]:
        _tc(c, PAGE_W / 2, y, f, 8, DATB)
        y -= 12

    # ---- signature block (anchored near the bottom margin) --------
    y = min(y - 10, M + 150)
    _t(c, x0, y, f"{d['agent_name']} ({d['handler']}) ({d['dep_iata']})", 8, DAT)
    y -= 5
    _line(c, x0, y, x0 + 220, y)
    _line(c, x0 + 270, y, x0 + 470, y)
    y -= 11
    _t(c, x0, y, "PREPARED BY", 8, LBL)
    _t(c, x0 + 270, y, "VERIFIED BY", 8, LBL)
    y -= 20
    _t(c, x0, y, "LOADING AGENT'S", 8, LBL)
    _t(c, x0, y - 9, "SIGNATURE(S)", 8, LBL)
    _line(c, x0 + 120, y - 7, xr, y - 7)
    y -= 28
    _t(c, x0, y, "I CERTIFY THIS AIRCRAFT IS LOADED IN ACCORDANCE", 8, LBLR)
    _t(c, x0, y - 10, f"WITH THE APPROPRIATE {d['airline'].upper()} PROCEDURES.",
       8, LBLR)
    y -= 26
    _t(c, x0, y, "MAX. ALLOWED T.O.G.W. LIMITED BY:", 8, LBL)
    y -= 12
    _t(c, x0, y, f"STRUCT: {d['limits']['tow']}", 8, DAT)
    _t(c, x0 + 160, y, "PERF: --------", 8, DAT)
    _t(c, x0 + 320, y, f"LANDING: {d['limits']['ldw'] + d['trip_fuel']}", 8, DAT)
    y -= 20
    _t(c, x0, y, "CAPTAIN", 8, LBL)
    _line(c, x0 + 60, y - 1, x0 + 320, y - 1)

# =============================================================================
# Pages 2-3 -- loadplan deck diagrams
# =============================================================================
def draw_loadplan(c, d, items, title, groups=None):
    x0 = M
    xr = PAGE_W - M
    y  = PAGE_H - M - 6

    _t(c, x0, y, d["airline"].upper(), 10, LBL)
    _t(c, x0 + 165, y, d["type_name"], 9, LBL)
    _t(c, x0 + 250, y, "LOADPLAN", 9, LBL)
    _tr(c, xr, y, f"LOADPLAN PRINTOUT NR: {d['printout_nr']}", 8, LBL)
    y -= 14
    _t(c, x0, y, f"FROM: {d['dep_iata']}   TO: {d['arr_iata']}   "
                 f"FLIGHT: {d['flight']}", 8, LBL)
    _tr(c, xr, y, f"A/C REG: {d['reg']}    SCHED. DATE: {d['sched_date']}", 7, LBL)
    y -= 12
    _t(c, x0, y, f"TTL: {d['cargo_total']} lb     INDEX: {d['ttl_idx']:+.2f}",
       8, DAT)
    y -= 12
    _t(c, x0, y, _pallet_summary(d), 7, DAT)
    y -= 14
    _tc(c, PAGE_W / 2, y, title, 10, LBL)
    y -= 14
    _t(c, x0, y, f"CAPT: {d['captain']}  [ ]     F/O: {d['fo']}  [ ]     "
                 f"OBSERVER: {d['observer']}  [ ]", 7.5, LBL)
    y -= 22

    # contiguous ladder of position boxes, centred.  Few large zones (MD-11
    # EFB style) get tall wide boxes; a long pallet run gets a compact ladder.
    gap_after = set(groups or [])
    n = len(items)
    avail = y - 150
    bh = max(16, min(96 if n <= 5 else 40,
                     (avail - len(gap_after) * 14) / n))
    bw = 104 if n <= 5 else 44
    bx = PAGE_W / 2 - bw / 2
    for i, s in enumerate(items):
        by = y - bh
        _rect(c, bx, by, bw, bh, 0.8)
        ulds = s["ulds"]
        if s["weight"] > 0 and len(ulds) > 1:
            # zone: label + total in the box, ULD breakdown listed to the right
            _tc(c, bx + bw / 2, by + bh / 2 + 3, s["label"], 7.5, LBL)
            _tc(c, bx + bw / 2, by + bh / 2 - 8, f"{s['weight']:,} lb", 6, DAT)
            step = min(11, (bh - 4) / len(ulds))
            uy = by + bh - 8
            for u in ulds:
                _t(c, bx + bw + 12, uy,
                   f"{u['id']:<14}{u['wt']:>6} lb  to {u['dest']:<4} {u['note']}",
                   6, DAT)
                uy -= step
        else:
            _tc(c, bx + bw / 2, by + bh / 2 - 3, s["label"], 7.5, LBL)
            if s["weight"] > 0:
                u = ulds[0]
                txt = f"{s['label']}: {u['id']} {u['wt']} lb to {u['dest']}"
                cyt, cyn = by + bh / 2 + 2, by + bh / 2 - 7
                if i % 2 == 0:
                    _tr(c, bx - 10, cyt, txt, 6.5, LBL)
                    _tr(c, bx - 10, cyn, u["note"], 6, DAT)
                else:
                    _t(c, bx + bw + 10, cyt, txt, 6.5, LBL)
                    _t(c, bx + bw + 10, cyn, u["note"], 6, DAT)
        y -= bh + (14 if s["label"] in gap_after else 0)

    y -= 24
    _t(c, x0, y, f"{d['agent_name']} ({d['handler']}) ({d['dep_iata']})", 7, DAT)
    _line(c, x0, y - 4, x0 + 200, y - 4)
    _t(c, x0, y - 13, "PREPARED BY", 7, LBL)
    _t(c, x0, y - 25, f"LOADPLAN PROD. AT:   {d['lp_time']}", 7, LBL)
    _t(c, x0 + 250, y, "SIGNATURE SIGNIFIES:", 7, LBL)
    _t(c, x0 + 250, y - 10, "ALL LOCKS UP / BELLY NETS FITTED", 7, LBLR)
    _line(c, x0 + 250, y - 24, x0 + 390, y - 24)
    _line(c, x0 + 420, y - 24, xr, y - 24)
    _t(c, x0 + 250, y - 33, "SIGNATURE", 6, LBLR)
    _t(c, x0 + 420, y - 33, "PRINT NAME", 6, LBLR)

# =============================================================================
# Page 4 -- CBP General Declaration  (Form 7507 style)
# =============================================================================
def _opt(c, x, y, s, chosen, size=8):
    """draw an option; ring it if chosen. returns x past the word."""
    c.setFont(LBL if chosen else LBLR, size)
    c.drawString(x, y, s)
    w = c.stringWidth(s, LBL if chosen else LBLR, size)
    if chosen:
        c.setLineWidth(0.9)
        c.ellipse(x - 5, y - 3, x + w + 5, y + size + 2, stroke=1, fill=0)
    return x + w

def draw_gendec(c, d):
    x0, xr = M, PAGE_W - M
    W = xr - x0
    y = PAGE_H - M - 12

    _tr(c, xr, y + 4, "OMB No. 1651-0002", 7, LBLR)
    _tc(c, PAGE_W / 2, y, "DEPARTMENT OF HOMELAND SECURITY", 9, LBLR); y -= 12
    _tc(c, PAGE_W / 2, y, "U.S. Customs and Border Protection", 10, LBLR); y -= 15
    _tc(c, PAGE_W / 2, y, "G E N E R A L   D E C L A R A T I O N", 13, LBL); y -= 13
    _tc(c, PAGE_W / 2, y, "(Outward/Inward)", 8, LBLR); y -= 12
    _tc(c, PAGE_W / 2, y,
        "AGRICULTURE, CUSTOMS, IMMIGRATION, AND PUBLIC HEALTH", 9, LBL); y -= 11
    _tc(c, PAGE_W / 2, y, "19 CFR 122.43, 122.52, 122.54, 122.73, 122.144",
        7, LBLR); y -= 8
    _line(c, x0, y, xr, y, 1.0); y -= 15

    _t(c, x0, y, "Owner or Operator", 8, LBL)
    _t(c, x0 + 110, y, d["airline"].upper(), 8, DAT)
    _line(c, x0, y - 4, xr, y - 4); y -= 16
    _t(c, x0, y, "Marks of Nationality and Registration", 8, LBL)
    _t(c, x0 + 220, y, d["reg"], 8, DAT)
    _t(c, x0 + 300, y, "Flight No.", 8, LBL)
    _t(c, x0 + 355, y, d["flight"], 8, DAT)
    _t(c, x0 + 440, y, "Date", 8, LBL)
    _t(c, x0 + 470, y, d["gendec_dt"], 8, DAT)
    _line(c, x0, y - 4, xr, y - 4); y -= 16
    _t(c, x0, y, "Departure from", 8, LBL)
    _t(c, x0 + 90, y, d["dep_iata"], 8, DAT)
    _t(c, x0 + 300, y, "Arrival at", 8, LBL)
    _t(c, x0 + 360, y, d["arr_iata"], 8, DAT)
    _line(c, x0, y - 4, xr, y - 4)
    _t(c, x0 + 90, y - 12, "(Place)", 6, LBLR)
    _t(c, x0 + 360, y - 12, "(Place)", 6, LBLR); y -= 24

    _tc(c, PAGE_W / 2, y, "FLIGHT ROUTING", 9, LBL); y -= 10
    _tc(c, PAGE_W / 2, y, '("Place" column lists origin, every en-route stop '
        'and destination)', 6.5, LBLR); y -= 8

    c1, c2 = x0 + W * 0.30, x0 + W * 0.62
    top, th = y, 180
    _rect(c, x0, top - th, W, th, 0.8)
    _line(c, c1, top - th, c1, top)
    _line(c, c2, top - th, c2, top)
    _tc(c, (x0 + c1) / 2, top - 15, "PLACE", 8, LBL)
    _tc(c, (c1 + c2) / 2, top - 12, "TOTAL NUMBER", 8, LBL)
    _tc(c, (c1 + c2) / 2, top - 22, "OF CREW", 8, LBL)
    _tc(c, (c2 + xr) / 2, top - 12, "NUMBER OF PASSENGERS", 8, LBL)
    _tc(c, (c2 + xr) / 2, top - 22, "ON THIS STAGE  1)", 8, LBL)
    _line(c, x0, top - 28, xr, top - 28)

    ry = top - 44
    for place in (d["dep_iata"], d["arr_iata"]):
        _t(c, x0 + 8, ry, place, 8, DAT)
        ry -= 18
    ry = top - 44
    for nm in d["crew_full"]:
        _t(c, c1 + 10, ry, nm, 8, DAT)
        ry -= 18

    py = top - 42
    for txt, bold in (("Departure Place:", 1), ("Embarking  . . . . . . . . 0", 0),
                      ("Through on same flight  . . 0", 0), ("", 0),
                      ("Arrival Place:", 1), ("Disembarking  . . . . . . . 0", 0),
                      ("Through on same flight  . . 0", 0)):
        if txt:
            _t(c, c2 + 8, py, txt, 7.5, LBL if bold else LBLR)
        py -= 14
    _line(c, c2, py + 4, xr, py + 4)
    _tc(c, (c2 + xr) / 2, py - 6, "NUMBER OF SED's AND AWB's", 7.5, LBL)
    _t(c, c2 + 24, py - 22, "SED's  ______      AWB's  ______", 7.5, DAT)
    y = top - th - 14

    _t(c, x0, y, "Declaration of Health", 8, LBL); y -= 10
    _t(c, x0, y, "Persons on board known to be suffering from illness other "
       "than airsickness or the", 7.5, LBLR); y -= 9
    _t(c, x0, y, "effects of accidents, and cases of illness disembarked during "
       "the flight:", 7.5, LBLR)
    _t(c, x0 + 360, y, "NIL", 8, DAT)
    _line(c, x0, y - 6, xr, y - 6); y -= 22
    _t(c, x0, y, "Any other condition on board which may lead to the spread of "
       "disease:", 7.5, LBLR)
    _t(c, x0 + 360, y, "NIL", 8, DAT)
    _line(c, x0, y - 6, xr, y - 6); y -= 22
    _t(c, x0, y, "Details of each disinsecting or sanitary treatment during the "
       "flight:", 7.5, LBLR)
    _t(c, x0 + 360, y, "NOT REQUIRED", 8, DAT)
    _line(c, x0, y - 6, xr, y - 6); y -= 20
    _t(c, x0 + 60, y, "Signed, if required", 7.5, LBLR)
    _line(c, x0 + 150, y - 1, x0 + 330, y - 1)
    _t(c, x0 + 190, y - 10, "Crew Member Concerned", 6.5, LBLR)
    _line(c, x0, y - 18, xr, y - 18, 1.0); y -= 30

    _t(c, x0, y, "I declare that all statements and particulars in this "
       "General Declaration,", 7, LBLR); y -= 9
    _t(c, x0, y, "and in any supplementary forms, are complete, exact and true "
       "to the best", 7, LBLR); y -= 9
    _t(c, x0, y, "of my knowledge.", 7, LBLR)
    _t(c, x0 + 300, y + 18, "SIGNATURE", 7.5, LBL)
    _t(c, x0 + 300, y + 9, "Authorized Agent or Pilot-in-Command", 7, LBLR)
    _line(c, x0 + 300, y - 2, xr, y - 2); y -= 16
    _tr(c, xr, y, "CBP Form 7507 (11/12)", 7, LBLR)

# =============================================================================
# Pages 5-6 -- pre-departure aircraft security search checklist
# =============================================================================
_SSI_WARN = ("WARNING: Contains Sensitive Security Information controlled under "
             "49 CFR parts 15 and 1520.  Distribution limited to persons with a "
             "need to know; unauthorised release may bring a civil penalty.  "
             "SIMULATION USE ONLY -- not a real security record.")

def _ssi_footer(c, x0, xr):
    words, line, yy = _SSI_WARN.split(), "", M + 34
    for w in words:
        if c.stringWidth((line + " " + w).strip(), LBLR, 6.5) > (xr - x0):
            _t(c, x0, yy, line, 6.5, LBLR); yy -= 9; line = w
        else:
            line = (line + " " + w).strip()
    if line:
        _t(c, x0, yy, line, 6.5, LBLR)

def draw_security_1(c, d):
    x0, xr = M, PAGE_W - M
    y = PAGE_H - M - 14

    _tc(c, PAGE_W / 2, y, d["airline"].upper() + "  WORLDWIDE", 10, LBL); y -= 18
    _tc(c, PAGE_W / 2, y, "SENSITIVE SECURITY INFORMATION", 13, LBLR); y -= 20
    _tc(c, PAGE_W / 2, y,
        "Aircraft Search Requirements / Pre-Departure Checklist", 12, LBL)
    y -= 22
    _t(c, x0, y, f"Date: {d['date']}    Time: {d['time']}    N#: {d['reg']}    "
       f"Flight#: {d['flight']}    Origin: {d['dep_iata']}    "
       f"Destination: {d['arr_iata']}", 8, DAT)
    y -= 16
    for ln in ("Search the aircraft for unauthorised persons, weapons, "
               "explosives, incendiaries and other destructive",
               "devices or prohibited items, indications of tampering, and "
               "unauthorised access -- prior to boarding any",
               "individuals or loading any cargo.  Search as follows:"):
        _t(c, x0, y, ln, 7.5, LBLR); y -= 10
    y -= 2
    for n, ln in enumerate((
            "For all flights (cargo and passenger) prior to passenger and "
            "cargo loading.",
            "For all flights coming out of maintenance before returning to "
            "service.",
            "For a thru-station departure if the aircraft has been left "
            "unattended."), 1):
        _t(c, x0 + 14, y, f"{n}.  {ln}", 7.5, LBLR); y -= 10
    y -= 6

    tw = xr - x0
    a, b = x0 + tw * 0.30, x0 + tw * 0.88
    rows = [
        ("ISC Search", "Flight Deck Search:", [
            "Cockpit", "Closets", "Storage bins", "Trash receptacles",
            "Under seats, life vests, seat cushions and seat backs",
            "Crew rest area"]),
        ("Maintenance Search", "Aircraft Exterior Search:", [
            "All accessible exterior compartments reachable from the ground",
            "without equipment and that can be easily opened"]),
        ("Ground Crew (GSC) Search", "Aircraft Interior / Cargo Hold Search:", [
            "Catering supplies",
            "Empty cargo hold areas prior to loading (cargo loaded at a",
            "previous station may stay onboard) -- main deck and bellies",
            "Other accessible compartments that can easily be opened"]),
        ("GSC / PSR (Passenger Service Rep)", "Passenger Cabin / Cargo Hold:", [
            "Catering supplies", "Closets", "Storage bins", "Lavatories",
            "Trash receptacles", "Overhead bins", "Crew rest area",
            "Empty cargo hold areas prior to loading"]),
    ]
    top = y
    _t(c, x0 + 6, y - 11, "Person to check", 8, LBL)
    _tc(c, (a + b) / 2, y - 11, "Area to check", 8, LBL)
    _tc(c, (b + xr) / 2, y - 11, "Checked", 8, LBL)
    _line(c, x0, y - 15, xr, y - 15)
    ry = y - 15
    for who, area, items in rows:
        rh = 12 + 10 * len(items) + 4
        _t(c, x0 + 6, ry - 12, who, 7.5, LBLR)
        _t(c, a + 6, ry - 12, area, 7.5, LBL)
        iy = ry - 23
        for it in items:
            _t(c, a + 14, iy, "- " + it, 7, LBLR)
            _tc(c, (b + xr) / 2, iy, "X", 7.5, DAT)
            iy -= 10
        ry -= rh
        _line(c, x0, ry, xr, ry)
    _rect(c, x0, ry, tw, top - ry, 0.8)
    _line(c, a, ry, a, top)
    _line(c, b, ry, b, top)

    _ssi_footer(c, x0, xr)
    _t(c, x0, M - 4, "DEC 18", 7, LBLR)

def draw_security_2(c, d):
    x0, xr = M, PAGE_W - M
    y = PAGE_H - M - 16

    _tc(c, PAGE_W / 2, y, "SENSITIVE SECURITY INFORMATION", 13, LBLR); y -= 20
    for ln in ("If any unauthorised persons, weapons, explosives, incendiaries "
               "or other destructive devices or items are",
               "found; tampering is detected; or unauthorised access is "
               "discovered -- notify the remaining search members",
               "(GSC, ISC and Mechanic).  The GSC contacts GCC for "
               "notification to the Security Dept., who notify TSOC.  The",
               "GSC coordinates with local authorities and emergency response; "
               "the ISC notifies the Chief Pilot.  With no GSC",
               "on the flight the ISC makes the call to GCC."):
        _t(c, x0, y, ln, 7.5, LBLR); y -= 10
    y -= 16

    xx = _opt(c, x0, y, "Cargo Searched:   ", False, 9)
    xx = _opt(c, xx, y, "YES", True, 9)
    xx = _opt(c, xx + 14, y, "NO", False, 9)
    _opt(c, xx + 14, y, "N/A", False, 9)
    y -= 20
    _t(c, x0, y, "Crew / Jumpseaters and / or Passengers:", 9, LBL); y -= 18

    _t(c, x0, y, "All crew and jumpseaters / passengers were searched:", 8, LBLR)
    xx = _opt(c, x0 + 260, y, "YES", True, 8)
    xx = _opt(c, xx + 12, y, "NO", False, 8)
    _opt(c, xx + 12, y, "N/A", False, 8)
    y -= 16
    _t(c, x0, y, "Location of search (circle one):", 8, LBLR)
    xx = _opt(c, x0 + 165, y, "Planeside", True, 8)
    xx = _opt(c, xx + 12, y, "Terminal checkpoint", False, 8)
    _opt(c, xx + 12, y, "Office", False, 8)
    y -= 16
    _t(c, x0, y, "All passengers and their carry-on baggage were searched:",
       8, LBLR)
    xx = _opt(c, x0 + 275, y, "YES", False, 8)
    xx = _opt(c, xx + 12, y, "NO", False, 8)
    _opt(c, xx + 12, y, "N/A", True, 8)
    y -= 16
    _t(c, x0, y, "Location of search (circle one):", 8, LBLR)
    xx = _opt(c, x0 + 165, y, "Planeside", False, 8)
    xx = _opt(c, xx + 10, y, "Terminal checkpoint", False, 8)
    xx = _opt(c, xx + 10, y, "FBO", False, 8)
    _opt(c, xx + 10, y, "Off Site", False, 8)
    y -= 22
    _t(c, x0, y, "This form is to be completed by the GSC.  Print full names.",
       8, LBL)
    y -= 40

    for tag, nm, cx in (("ISC", d["isc_name"], x0),
                        ("GSC", d["gsc_name"], x0 + 190),
                        ("Mechanic", d["mech_name"], x0 + 360)):
        _t(c, cx, y, tag, 8, LBL)
        _t(c, cx, y - 12, nm, 7.5, DAT)
        _line(c, cx + 4, y - 4, cx + 165, y - 4)

    _ssi_footer(c, x0, xr)
    _t(c, x0, M - 4, "DEC 18", 7, LBLR)

# =============================================================================
# PDF generator
# =============================================================================
def generate_pdf(data, output_path):
    c = canvas.Canvas(output_path, pagesize=letter)
    c.setTitle(f"Loadsheet {data['flight']}")

    draw_wb_sheet(c, data)
    c.showPage()

    mains  = [s for s in data["stations"] if s["deck"] == "M"]
    lowers = [s for s in data["stations"] if s["deck"] in ("L", "B")]
    draw_loadplan(c, data, mains, "MAIN DECK")
    c.showPage()

    # lower-deck gaps: split the container run into holds, and set off the bulk
    gap_labels = set()
    if len(lowers) > 8:
        gap_labels |= {lowers[3]["label"], lowers[7]["label"]}
    if len(lowers) > 4:
        gap_labels.add(lowers[-2]["label"])
    draw_loadplan(c, data, lowers, "LOWER DECK", groups=gap_labels)
    c.showPage()

    draw_gendec(c, data)
    c.showPage()
    draw_security_1(c, data)
    c.showPage()
    draw_security_2(c, data)
    c.showPage()

    c.save()
    return output_path

