#!/usr/bin/env python3
"""Hawaiian Airlines-style line-printer release renderer.

The flight-data parser remains shared with the established FOS generator.  This
module changes only the PDF presentation and is intentionally a selectable
format rather than an operator default.
"""

import os
import textwrap
import glob
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from reportlab.lib.pagesizes import letter
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from pypdf import PdfReader, PdfWriter

import MASTERLOG_FOS as _base
from fos_pages import airline_name


fetch_simbrief_data = _base.fetch_simbrief_data


def _text(root, path, default=""):
    node = root.find(path)
    value = node.text if node is not None else None
    return str(value).strip() if value not in (None, "") else default


def _number(root, path, default=0):
    try:
        return int(round(float(_text(root, path, str(default)))))
    except (TypeError, ValueError):
        return default


def _hhmm(seconds):
    try:
        value = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        value = 0
    return f"{value // 3600:02d}{(value % 3600) // 60:02d}"


def _minutes(seconds):
    try:
        return f"{max(0, int(float(seconds))) // 60:02d}"
    except (TypeError, ValueError):
        return "00"


def _pm(value, width=3):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raw = str(value).strip().upper()
        if raw.startswith(("P", "M")):
            return raw
        number = 0
    return ("P" if number >= 0 else "M") + f"{abs(number):0{width}d}"


def _runway_condition(root, section):
    for path in (f"{section}/runway_condition", f"{section}/plan_rwy_condition"):
        value = _text(root, path)
        if value:
            return value.upper()
    metar = _text(root, f"{section}/metar").upper()
    return "WET" if re.search(r"\b(?:FZ|SH)?(?:RA|SN|PL|GR|GS)\b", metar) else "DRY"


def _field(label, value, width=28):
    return f"{label:<18}{value:>8}".ljust(width)


def _weather_brief(root, alternate):
    """Produce a factual overview from the OFP observations, without inventing forecasts."""
    lines = []
    for section, label in (("origin", "DEPARTURE"), ("destination", "ARRIVAL"),
                           ("alternate", "ALTERNATE")):
        if section == "alternate" and alternate == "NONE":
            continue
        icao = _text(root, f"{section}/icao_code", section.upper())
        metar = _text(root, f"{section}/metar", "NO METAR AVAILABLE")
        tokens = metar.split()
        summary = " ".join(tokens[1:7]) if len(tokens) > 1 else metar
        lines.append(f"{label} {icao}: {summary}")
    sigmets = root.findall("weather/sigmets/sigmet") or root.findall("sigmets/sigmet")
    lines.append(f"ENROUTE ADVISORIES: {len(sigmets)} LISTED - SEE WEATHER SECTION")
    return lines


def _utc_dt(raw):
    try:
        return datetime.fromtimestamp(int(raw), tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        return datetime.now(timezone.utc)


def _wrap_prefixed(prefix, value, width=88):
    return textwrap.wrap(
        f"{prefix}{value}", width=width,
        subsequent_indent=" " * len(prefix), break_long_words=False,
        break_on_hyphens=False,
    ) or [prefix.rstrip()]


def _airport_weather(root, section, role):
    icao = _text(root, f"{section}/icao_code", section.upper())
    lines = [role, f"{icao} METAR"]
    lines.extend(_wrap_prefixed("  ", _text(root, f"{section}/metar", "NO METAR REPORT FOUND")))
    lines.append(f"{icao} TAF")
    taf = _text(root, f"{section}/taf", "NO TAF REPORT FOUND")
    for paragraph in taf.splitlines() or [taf]:
        lines.extend(_wrap_prefixed("  ", paragraph))
    return lines


def _notam_lines(root, section):
    icao = _text(root, f"{section}/icao_code", section.upper())
    lines = [f"NOTAMS {icao}", "-" * 64]
    nodes = root.findall(f"{section}/notam")
    if not nodes:
        return lines + ["NO NOTAM REPORTS FOUND"]
    for node in nodes:
        ident = (node.findtext("notam_id") or "").strip()
        body = (node.findtext("notam_text") or node.findtext("notam_raw") or "").strip()
        lines.extend(_wrap_prefixed(f"{ident} ", " ".join(body.split())))
        lines.append("")
    return lines


def _hawaiian_takeoff_report(root, shared_release_text):
    """Translate the generated TPS rows into the HAL TLR table vocabulary."""
    section = shared_release_text.split("[TPS_START]", 1)[-1]
    rows = []
    row_re = re.compile(
        r"^\s*([0-9]{2}[LRC]?[A-Z]?)\s+(\d{2})\s+(ON|OFF)\s+"
        r"([0-9.]+)\s+(\d{2,3})\s+(\d{2,3})\s+(\d{2,3})\s+"
        r"(?:\d{2,3}|---)\s+([0-9]+C|MAX[^ ]*)\s+([0-9.]+)[A-Z]?\s*$"
    )
    for line in section.splitlines():
        match = row_re.match(line)
        if match:
            rows.append(match.groups())
        if len(rows) == 5:
            break

    origin = _text(root, "origin/icao_code", "ORIG")
    planned = _text(root, "origin/plan_rwy", rows[0][0] if rows else "--")
    oat = _number(root, "origin/metar_temp", _number(root, "weather/orig_temp", 0))
    qnh = _text(root, "origin/metar_altimeter", "29.92")
    tow = _number(root, "weights/est_tow") // 100
    max_tow = _number(root, "weights/max_tow") // 100
    lines = [
        "TLR-2 SEQ-SIMBRIEF",
        f"A/C {_text(root, 'aircraft/reg', 'N-----')} {_text(root, 'aircraft/icaocode', 'ACFT')} {_text(root, 'aircraft/engines', '')}".rstrip(),
        "", "/// TAKEOFF DATA ///", "",
        "APT PRWY  POAT PWIND PQNH PMRTW FLP OS V1 VR V2 PTOW MFPTW",
    ]
    primary = next((row for row in rows if row[0] == planned), rows[0] if rows else None)
    if primary:
        rwy, flap, packs, epr, v1, vr, v2, temp, mtow = primary
        wind = _text(root, "origin/metar", "000T00")
        wind_match = re.search(r"\b(\d{3})(\d{2})(?:G\d{2})?KT\b", wind)
        wind_value = f"{wind_match.group(1)}T{wind_match.group(2)}" if wind_match else "000T00"
        lines += [f"{origin} {rwy:<5} {oat:>4}.0 {wind_value} {qnh:>5} {max_tow:>5} {flap:>3} N {v1:>3} {vr:>3} {v2:>3} {tow:>4} {int(float(mtow) * 10):>5}",
                  "RMKS CURRENT OFP RUNWAY CONDITION", "",
                  "-------- ---- ------ ----- ------- --- --- --- --- --- --------------------",
                  "RWY      OAT WIND    QNH   MRTW    FLP V1  VR  V2  PWR CONFIG/CONDITION", "",
                  "--------------------------- ACARS RUNWAYS ---------------------------",
                  "RWY          ACARS LENGTH PMTOW EFP      NOTES"]
        for rwy_row in rows:
            lines.append(f"{rwy_row[0]:<12} ----         {int(float(rwy_row[8]) * 10):>5}          CURRENT OFP")
        lines += ["", "---------------------- DRY - PTOW - ZERO WIND -----------------------",
                  "RWY MT EPR  MAX  FL V1  VR  V2  MTOW CONFIG"]
        max_epr = _text(root, "aircraft/max_epr", "---")
        for rwy_row in rows:
            rwy, flap, packs, epr, v1, vr, v2, temp, mtow = rwy_row
            mt = temp.replace("C", "")[:2]
            lines.append(f"{rwy:<3} {mt:>2} {epr:>4} {max_epr:>4} {flap:>3} {v1:>3} {vr:>3} {v2:>3} {int(float(mtow) * 10):>5} FLEX - A/C {packs}")
    else:
        lines.append("TAKEOFF PERFORMANCE DATA UNAVAILABLE")
    lines += ["", "/// LANDING DATA ///", "LANDING PERFORMANCE USE CURRENT AERODATA/ACARS REPORT"]
    return lines


def build_hawaiian_release_text(xml_data, shared_release_text=""):
    """Build the HAL packet order and labels from SimBrief XML."""
    root = ET.fromstring(xml_data) if isinstance(xml_data, str) else xml_data
    generated = _utc_dt(_text(root, "params/time_generated", "0"))
    sched_out = _utc_dt(_text(root, "times/sched_out", "0"))
    sched_in = _utc_dt(_text(root, "times/sched_in", _text(root, "times/sched_on", "0")))
    release = _text(root, "general/release", "1")
    airline = _text(root, "general/icao_airline", "HAL")
    flight = _text(root, "general/flight_number", "0000").zfill(4)
    origin = _text(root, "origin/icao_code", "ORIG")
    destination = _text(root, "destination/icao_code", "DEST")
    alternate = _text(root, "alternate/icao_code", "NONE")
    fin = _text(root, "aircraft/fin", "---")
    reg = _text(root, "aircraft/reg", "N-----")
    aircraft = _text(root, "aircraft/icaocode", _text(root, "aircraft/icao_code", "ACFT"))
    equipment = _text(root, "aircraft/equip", "")
    route = _text(root, "general/route", "DCT")
    alt_route = _text(root, "alternate/route", "")
    cruise = _number(root, "general/initial_altitude")
    tas = _number(root, "general/cruise_tas")
    trip = _number(root, "fuel/enroute_burn")
    taxi = _number(root, "fuel/taxi")
    reserve = _number(root, "fuel/reserve")
    alternate_burn = _number(root, "fuel/alternate_burn")
    contingency = _number(root, "fuel/contingency")
    extra = _number(root, "fuel/extra")
    min_takeoff = _number(root, "fuel/min_takeoff")
    ramp_fuel = _number(root, "fuel/plan_ramp")
    landing_fuel = _number(root, "fuel/plan_landing")
    zfw = _number(root, "weights/est_zfw")
    tow = _number(root, "weights/est_tow")
    ramp_weight = _number(root, "weights/est_ramp")
    payload = _number(root, "weights/payload")
    ete = _hhmm(_text(root, "times/est_time_enroute", "0"))
    reserve_time = _hhmm(_text(root, "times/reserve_time", "0"))
    alt_time = _hhmm(_text(root, "alternate/time_enroute", "0"))
    cost_index = _text(root, "general/costindex", "000").zfill(3)
    avg_dir = _text(root, "general/avg_wind_dir", "000").zfill(3)
    avg_speed = _text(root, "general/avg_wind_spd", "000").zfill(3)
    avg_comp = _number(root, "general/avg_wind_comp")
    avg_td = _number(root, "general/avg_temp_dev")
    distance = _number(root, "general/route_distance")
    destination_iata = _text(root, "destination/iata_code", destination)
    origin_iata = _text(root, "origin/iata_code", origin)
    dispatcher = _text(root, "crew/dx", "NOT PROVIDED")
    dispatcher_phone = _text(root, "crew/dx_phone", _text(root, "general/dx_phone", "NOT PROVIDED"))
    captain = _text(root, "crew/cpt", "NOT PROVIDED")
    first_officer = _text(root, "crew/fo", "NOT PROVIDED")
    alt_level = _number(root, "alternate/initial_altitude", cruise)
    wind_level = f"{avg_dir}/{avg_speed}"

    lines = [
        f"  RELEASE CREATED AT: {generated:%H%MZ/%d%b%y}".upper(),
        f"VER {release}",
        f"-IFR {airline}{flight} /{sched_out:%d} {fin}/{reg}     {origin_iata}  {destination_iata}",
        f"ALTN: {alternate}",
    ]
    if alternate != "NONE":
        lines.extend(_wrap_prefixed(f"1 {alternate} /FL{alt_level // 100:03d} ", alt_route or f"{destination} DCT {alternate}"))
    lines += ["", "", _field("RAMP FUEL", ramp_fuel) + _field("MIN RLS FUEL", min_takeoff + taxi) + _field("MIN TAKEOFF FUEL", min_takeoff),
              _field("ZFW", zfw) + _field("FUBO", trip) + _field("TAKEOFF WEIGHT", tow), ""]
    fpl = [f"(FPL-{airline}{flight}-IS", f"-{aircraft}/M-{equipment}",
           f"-{origin}{sched_out:%H%M}", f"-N{tas:04d}F{cruise // 100:03d} {route}",
           f"-{destination}{ete} {alternate if alternate != 'NONE' else ''}".rstrip()]
    section18 = _text(root, "atc/section18", "")
    if section18:
        fpl.extend(_wrap_prefixed("-", section18 + ")"))
    else:
        fpl[-1] += ")"
    lines.extend(fpl)
    lines += ["", "WIND AND COMPONENT SUMMARY", f"BASED ON PROG WIND {generated:%d%H%M}", "",
              "         FL BELOW AND ABOVE DEPENDS ON RVSM OR NON-RVSM",
              "WAYPNT   1 DOWN        PLAN FL        1UP            2UP",
              f"AVG      {wind_level:<13} {cruise // 100:03d}/{wind_level:<9} {wind_level:<13} {wind_level}", "",
              f"RWT {ramp_weight:06d} PL {payload:06d}       GND{_minutes(_text(root, 'times/taxi_out', '0'))}/{_minutes(_text(root, 'times/taxi_in', '0'))}     COST INDEX {cost_index}  SKD{sched_out:%H%M}/{sched_in:%H%M}",
              f"BIAS P0.000  AVG WIND DIR/COMP {avg_dir}/{_pm(avg_comp)} AVG TD {_pm(avg_td, 2)}", "",
              "             ARPT       FUEL   TIME   DIST",
              f"TAXI         {origin_iata:<4} {taxi:>10}   {_hhmm(_text(root, 'times/taxi_out', '0')):>4}",
              f"FUBO         {destination_iata:<4} {trip:>10}   {ete:>4}   {distance:04d}",
              "----------------------------------------------------------------",
              f"RESERVE                  {reserve:>10}   {reserve_time:>4}",
              f"HOLD                     {contingency:>10}   {_hhmm(_text(root, 'times/contfuel_time', '0')):>4}",
              f"*ALTN        {alternate:<4} {alternate_burn:>10}   {alt_time:>4}",
              f"DELAY/CONT               {extra:>10}   {_hhmm(_text(root, 'times/extrafuel_time', '0')):>4}",
              "                         ----------", f"MIN RLS FUEL             {min_takeoff + taxi:>10}",
              f"RAMP FUEL                {ramp_fuel:>10}   ENDURNC {_hhmm(_text(root, 'times/endurance', '0'))}", "",
              f"PLAN ARR FUEL            {landing_fuel:>10}", "", "DELAY/CONT FUEL BREAK DOWN",
              "-----------------------------", "ATC                  - 000000",
              "MEL CDL              - 000000", "WEATHER              - 000000", "",
              "-MEL-CDL / ACFT NOTES", "NONE", "[PAGEBREAK]", "AERODATA REMARKS:",
              f"TAKEOFF RUNWAY CONDITION {_runway_condition(root, 'origin')}", f"LANDING RUNWAY CONDITION {_runway_condition(root, 'destination')}",
              "", "1ST ALT", "", "REMARKS:", "BRIEFING:"]
    dx_remark = _text(root, "general/dx_rmk", "NONE")
    if dx_remark.upper() not in {"", "NONE"}:
        lines.extend(_wrap_prefixed("  ", dx_remark))
    else:
        for brief_line in _weather_brief(root, alternate):
            lines.extend(_wrap_prefixed("  ", brief_line))
    lines += ["", f"DISPATCHER: {dispatcher}", f"PHONE: {dispatcher_phone}", "", f"CAPT: {captain}", "", f"F/O: {first_officer}", "",
              f"AUTH CAPT SIGNATURE ...............................{generated:%H%MZ/%d%b%y}".upper(),
              "[PERFORMANCE_INSERT]", "[PAGEBREAK]"]
    lines.extend(_airport_weather(root, "origin", "DEPARTURE WEATHER"))
    lines.append("")
    lines.extend(_airport_weather(root, "destination", "ARRIVAL WEATHER"))
    if alternate != "NONE":
        lines.append("")
        lines.extend(_airport_weather(root, "alternate", "ALTERNATE WEATHER"))
    for section in ("origin", "destination", "alternate"):
        if section == "alternate" and alternate == "NONE":
            continue
        lines += ["[PAGEBREAK]"] + _notam_lines(root, section)
    return "\n".join(lines)


def _font_name():
    path = os.path.join(
        os.path.dirname(__file__), "assets", "fonts", "CourierNew-Regular.ttf"
    )
    if os.path.exists(path):
        try:
            pdfmetrics.registerFont(TTFont("HawaiianCourier", path))
            return "HawaiianCourier"
        except Exception:
            pass
    return "Courier"


def _content_lines(content):
    if isinstance(content, str):
        raw = content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    else:
        raw = []
        for item in content:
            raw.extend(str(item).split("\n"))

    lines = []
    for line in raw:
        value = str(line).replace("═", "=")
        if value in {"[TPS_START]", "[NOTAM_START]", "[NOTAM_END]"}:
            continue
        if value.startswith("[IMAGE:") or value.startswith("[PDF_BLOB:"):
            continue
        if value in {"[PAGEBREAK]", "[PERFORMANCE_INSERT]"}:
            lines.append(value)
            continue
        if len(value) <= 88:
            lines.append(value)
            continue
        indent = value[: len(value) - len(value.lstrip())]
        lines.extend(textwrap.wrap(
            value,
            width=88,
            subsequent_indent=indent,
            replace_whitespace=False,
            drop_whitespace=False,
        ) or [""])
    return lines


def _paginate(lines, lines_per_page=62):
    pages = [[]]
    for line in lines:
        if line in {"[PAGEBREAK]", "[PERFORMANCE_INSERT]"}:
            if pages[-1]:
                pages.append([])
            continue
        if len(pages[-1]) >= lines_per_page:
            pages.append([])
        pages[-1].append(line)
    while len(pages) > 1 and not pages[-1]:
        pages.pop()
    return pages


def save_as_pdf(filename, content, operator_name="HAWAIIAN AIRLINES",
                page_offset=0, total_pages=None):
    """Render continuous fixed-width text like the HAL historical brief."""
    pages = _paginate(_content_lines(content))
    font_name = _font_name()
    pdf = canvas.Canvas(filename, pagesize=letter)
    width, height = letter
    total = total_pages or len(pages)

    for local_number, page_lines in enumerate(pages, 1):
        number = page_offset + local_number
        page_label = f"PAGE {number} OF {total}"
        pdf.setFillColorRGB(0.42, 0.42, 0.42)
        pdf.setFont(font_name, 7)
        pdf.drawRightString(width - 46, height - 28,
                            f"{operator_name} BRIEF {page_label}")
        pdf.drawRightString(width - 46, 20, page_label)

        pdf.setFillColorRGB(0, 0, 0)
        pdf.setFont(font_name, 9)
        y = height - 53
        for line in page_lines:
            pdf.drawString(46, y, line)
            y -= 11
        pdf.showPage()

    pdf.save()


def save_packet_pdf(filename, content, performance_pdf=None,
                    operator_name="HAWAIIAN AIRLINES"):
    """Render the release around the generated TPS/TLR without re-typesetting it."""
    before, marker, after = content.partition("[PERFORMANCE_INSERT]")
    if not marker or not performance_pdf or not os.path.exists(performance_pdf):
        return save_as_pdf(filename, content.replace("[PERFORMANCE_INSERT]", ""), operator_name)

    before_pages = len(_paginate(_content_lines(before)))
    perf_pages = len(PdfReader(performance_pdf).pages)
    after = after.lstrip("\n")
    after_pages = len(_paginate(_content_lines(after)))
    total = before_pages + perf_pages + after_pages
    tmp_before = filename + ".before.pdf"
    tmp_after = filename + ".after.pdf"
    save_as_pdf(tmp_before, before, operator_name, 0, total)
    save_as_pdf(tmp_after, after, operator_name, before_pages + perf_pages, total)
    writer = PdfWriter()
    for path in (tmp_before, performance_pdf, tmp_after):
        for page in PdfReader(path).pages:
            writer.add_page(page)
    with open(filename, "wb") as stream:
        writer.write(stream)
    os.unlink(tmp_before)
    os.unlink(tmp_after)


def generate_enhanced_howgozit(user_id, output_path=None):
    """Generate shared computations, then replace the RLS with HAL structure."""
    xml_data = fetch_simbrief_data(user_id)
    old_save = _base.save_as_pdf
    old_fetch = _base.fetch_simbrief_data
    _base.fetch_simbrief_data = lambda *args, **kwargs: xml_data
    try:
        result = _base.generate_enhanced_howgozit(user_id, output_path=output_path)
        if result is None:
            return None
        shared_text = result[0]
        folder = os.path.dirname(output_path) if output_path else _base.get_last_output_folder()
        releases = sorted(glob.glob(os.path.join(folder, "*-RLS.pdf")), key=os.path.getmtime)
        if not releases:
            raise RuntimeError("shared release generation produced no RLS file")
        root = ET.fromstring(xml_data)
        code = _text(root, "general/icao_airline", "HAL")
        companions = sorted(
            glob.glob(os.path.join(folder, "*-WB.pdf")) +
            glob.glob(os.path.join(folder, "*-TLR.pdf")),
            key=os.path.getmtime,
        )
        save_packet_pdf(
            releases[-1],
            build_hawaiian_release_text(xml_data, shared_text),
            companions[-1] if companions else None,
            airline_name(code, _text(root, "general/iata_airline", "")),
        )
        return result
    finally:
        _base.save_as_pdf = old_save
        _base.fetch_simbrief_data = old_fetch

