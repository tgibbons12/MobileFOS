"""Midwestern line-printer release front matter with the shared FOS packet."""
import io
import textwrap
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

import MASTERLOG_FOS as base
from MASTERLOG_Hawaiian import _text

fetch_simbrief_data = base.fetch_simbrief_data


def _utc_dt(raw):
    try:
        return datetime.fromtimestamp(int(raw), tz=timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _duration(value):
    try:
        minutes = int(value) // 60
    except (TypeError, ValueError):
        return "—"
    return f"{minutes // 60}:{minutes % 60:02d}"


def _clock(root, key, station):
    stamp = _utc_dt(_text(root, f"times/{key}"))
    if not stamp:
        return "—"
    try:
        local = stamp + timedelta(hours=float(_text(root, f"{station}/timezone")))
    except ValueError:
        return f"{stamp:%H%MZ}"
    return f"{stamp:%H%MZ}-{local:%H%ML}"


def build_pages(root, generation=None, gate=""):
    def value(path, default="—"):
        return _text(root, path, default)

    origin = value("origin/icao_code")
    dest = value("destination/icao_code")
    pair = f"{value('origin/iata_code', origin)}-{value('destination/iata_code', dest)}"
    flight = value("general/flight_number", "----").zfill(4)
    ship = value("aircraft/fin", value("aircraft/reg"))
    departure = _utc_dt(value("times/sched_out"))
    date = departure.strftime("%d%b").upper() if departure else "—"
    revision = str(generation + 1) if generation is not None else value("general/release", "1")
    header = f"MWA {flight}         {origin}/{dest}      "
    if departure:
        header += departure.strftime("%d.%b.%Y/%H%MZ").upper()
    rule = "*" * 63
    banner_body = f"FLT {flight}/{date}    SHIP {ship}   {pair}   RLS {revision}"
    banner = [rule, f"* {banner_body:<59} *", rule]
    ete = _duration(value("times/est_time_enroute"))
    summary = [
        f"MWA {flight}/{date} ETE- {ete} RLS {revision}",
        f"DISPATCHER: {value('crew/dx')}",
        f"{origin}/{value('origin/name')} - {dest}/{value('destination/name')}",
        f"SCHEDULED  {_clock(root, 'sched_out', 'origin')}   {_clock(root, 'sched_in', 'destination')}",
        f"PLANNED    {_clock(root, 'est_out', 'origin')}   {_clock(root, 'est_in', 'destination')}",
        f"DEST ALTN: {value('alternate/icao_code', 'NONE')}",
        f"TKOF ALTN: {value('takeoff_altn/icao_code', 'NONE')}",
    ]
    units = value("params/units").upper()
    flight_rules = value("atc/flight_rules")
    flight_rules = {"I": "IFR", "V": "VFR"}.get(flight_rules, flight_rules)
    wind = f"{value('general/avg_wind_dir')}/{value('general/avg_wind_spd')}"
    acknowledgement = [
        "             FLIGHT DISPATCH RELEASE ACKNOWLEDGEMENT", "", *banner, "", *summary, "",
        f"SHIP {ship}   {flight_rules}   ICAO FLIGHT PLAN",
        f"BLOCK FUEL ({units})       {value('fuel/plan_ramp')}",
        f"MIN FUEL FOR T/O ({units}) {value('fuel/min_takeoff')}", "",
        "CREW ACKNOWLEDGEMENT", "",
        "I HAVE REVIEWED THE FLIGHT PLAN, WEATHER AND REQUIRED ALTERNATES.",
        "I CONSIDER MY CONDITION SATISFACTORY FOR THIS FLIGHT.", "",
        "-" * 61, "CAPTAIN SIGNATURE / PRINTED NAME / CREW BASE", "",
        "-" * 61, "FIRST OFFICER SIGNATURE / PRINTED NAME / CREW BASE",
    ]
    captain = [
        *banner, f"ACARS USE {flight}/{date[:2]}", "",
        "     FLIGHT DISPATCH RELEASE ACKNOWLEDGEMENT - CAPTAIN COPY", "",
        "I CONSIDER MY CONDITION SATISFACTORY FOR THIS FLIGHT.", "", *summary, "",
        f"{flight_rules} ICAO FLIGHT PLAN",
        f"SHIP {ship} {value('aircraft/icaocode')}/{value('aircraft/equip')}  REG/{value('aircraft/reg')}",
        value("atc/section18"),
        f"ELEVATION {origin} {value('origin/elevation')} FT   {dest} {value('destination/elevation')} FT",
        "",
        f"{origin} {value('general/route')} {dest}", "",
        f"FL {value('general/initial_altitude')}   AVG WINDS {wind}   ISA {value('general/avg_temp_dev')}",
        f"ETE {ete}   NM {value('general/route_distance')}   TAS {value('general/cruise_tas')}",
        f"SCHEDULED GATE {gate or '—'}", "",
        f"LOAD AND FUEL ({units})",
    ]
    for label, path in (
        ("PASSENGERS", "weights/pax_count"), ("CARGO", "weights/cargo"),
        ("ZERO FUEL WT", "weights/est_zfw"), ("BLOCK FUEL", "fuel/plan_ramp"),
        ("MIN FUEL FOR T/O", "fuel/min_takeoff"), ("RAMP WT", "weights/est_ramp"),
        ("TAKEOFF GROSS WT", "weights/est_tow"), ("PLANNED LANDING FUEL", "fuel/plan_landing"),
        ("LANDING WT", "weights/est_ldw"),
    ):
        captain.append(f"{label:<24}{value(path):>10}")
    separator = "-" * 63
    fuel = [separator, f"FUEL FACTOR {value('aircraft/fuelfactor')}    COST INDEX {value('general/costindex')}",
            separator, f"FLIGHT PLAN FUEL ({units})       TIME/BURN", separator]
    for label, time_path, fuel_path in (
        ("TAXI", "times/taxi_out", "fuel/taxi"), ("TRIP", "times/est_time_enroute", "fuel/enroute_burn"),
        ("ALTN", "alternate/time_enroute", "fuel/alternate_burn"), ("RESERVE", "times/reserve_time", "fuel/reserve"),
        ("CONTINGENCY FUEL", "times/contfuel_time", "fuel/contingency"),
        ("EXTRA", "times/extrafuel_time", "fuel/extra"),
    ):
        fuel.append(f"{label:<25}{_duration(value(time_path)):>6} / {value(fuel_path):>8}")
    fuel.extend([separator, f"MIN FUEL FOR T/O          {value('fuel/min_takeoff')}",
                 f"BLOCK FUEL                {value('fuel/plan_ramp')}", separator,
                 "ENROUTE FUEL PLAN", f"PLANNED LNDG FUEL AT DEST  {value('fuel/plan_landing')}",
                 separator, "", "FIX LIST " + " ".join(
                     _text(fix, "ident") for fix in root.findall("navlog/fix"))])
    return header, (acknowledgement, captain, fuel)


def prepend_release_pages(path, root, generation=None, gate=""):
    writer = PdfWriter()
    header, sections = build_pages(root, generation, gate)
    with open(path, "rb") as original:
        shared = PdfReader(original)
        pages = []
        for section in sections:
            lines = [part for line in section
                     for part in (textwrap.wrap(line, 76, subsequent_indent="  ",
                                                replace_whitespace=True) or [""])]
            pages.extend(lines[i:i + 57] for i in range(0, len(lines), 57))
        cover = io.BytesIO()
        pdf = canvas.Canvas(cover, pagesize=A4, invariant=True)
        pdf.setTitle("Midwestern Dispatch Release")
        total = len(pages) + len(shared.pages)
        for number, lines in enumerate(pages, 1):
            pdf.setFont("Courier-Bold", 10)
            pdf.drawString(50, 802, header)
            text = pdf.beginText(50, 772)
            text.setFont("Courier", 10)
            text.setLeading(12.5)
            for line in lines:
                text.textLine(line.replace("—", "-"))
            pdf.drawText(text)
            pdf.setFont("Courier", 8)
            pdf.drawRightString(553, 26, f"- Not for real world navigation -   Page {number} of {total}")
            pdf.showPage()
        pdf.save()
        cover.seek(0)
        writer.append(PdfReader(cover))
        writer.append(shared)
        result = io.BytesIO()
        writer.write(result)
    path.write_bytes(result.getvalue())


def generate_enhanced_howgozit(user_id, output_path=None, generation=None, gate=""):
    xml = fetch_simbrief_data(user_id)
    previous_fetch = base.fetch_simbrief_data
    base.fetch_simbrief_data = lambda *args, **kwargs: xml
    try:
        result = base.generate_enhanced_howgozit(user_id, output_path=output_path)
    finally:
        base.fetch_simbrief_data = previous_fetch
    if result is not None:
        folder = Path(output_path).parent if output_path else Path(base.get_last_output_folder())
        release = max(folder.glob("*-RLS.pdf"), key=lambda path: path.stat().st_mtime)
        prepend_release_pages(release, ET.fromstring(xml) if isinstance(xml, (str, bytes)) else xml,
                              generation, gate)
    return result
