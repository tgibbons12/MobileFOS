"""Build the Northern Airways WATRS reference guide."""

from pathlib import Path

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "DOCS" / "NAC_WATRS_REF_GUIDE.pdf"
AIREP = ROOT / "data" / "DOCS" / "NAC_AIREP.pdf"
TMP = ROOT / "tmp" / "pdfs" / "watrs-guide-pages.pdf"

PAGE_W, PAGE_H = letter
MARGIN = 36
GUTTER = 12
COL_W = (PAGE_W - 2 * MARGIN - GUTTER) / 2
INK = colors.HexColor("#111111")
MID = colors.HexColor("#555555")
RED = colors.HexColor("#ED1C24")
BLUE = colors.HexColor("#4C8FC6")


def register_fonts():
    fonts = {
        "ArialNarrow": "/System/Library/Fonts/Supplemental/Arial Narrow.ttf",
        "ArialNarrow-Bold": "/System/Library/Fonts/Supplemental/Arial Narrow Bold.ttf",
        "Arial": "/System/Library/Fonts/Supplemental/Arial.ttf",
        "Arial-Bold": "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    }
    for name, path in fonts.items():
        try:
            pdfmetrics.registerFont(TTFont(name, path))
        except Exception:
            pass


register_fonts()
NARROW = "ArialNarrow" if "ArialNarrow" in pdfmetrics.getRegisteredFontNames() else "Helvetica"
NARROW_BOLD = "ArialNarrow-Bold" if "ArialNarrow-Bold" in pdfmetrics.getRegisteredFontNames() else "Helvetica-Bold"
ARIAL = "Arial" if "Arial" in pdfmetrics.getRegisteredFontNames() else "Helvetica"
ARIAL_BOLD = "Arial-Bold" if "Arial-Bold" in pdfmetrics.getRegisteredFontNames() else "Helvetica-Bold"

BODY = ParagraphStyle("body", fontName=ARIAL, fontSize=8.15, leading=8.85, textColor=INK, alignment=TA_LEFT)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=7.7, leading=8.15)
NOTE = ParagraphStyle("note", parent=SMALL, leftIndent=10, rightIndent=2, textColor=MID, leading=8.0)
SUBHEAD = ParagraphStyle("subhead", parent=BODY, fontName=ARIAL_BOLD, fontSize=8.35, leading=9.0)
CENTER = ParagraphStyle("center", parent=BODY, fontName=ARIAL_BOLD, alignment=TA_CENTER, leading=8.75)


def paragraph(text, width, style=BODY):
    item = Paragraph(text, style)
    _, height = item.wrap(width, PAGE_H)
    return item, height


def draw_para(c, text, x, top, width, style=BODY):
    item, height = paragraph(text, width, style)
    item.drawOn(c, x, top - height)
    return top - height


def draw_checkbox(c, x, baseline):
    c.setStrokeColor(INK)
    c.setLineWidth(0.55)
    c.rect(x, baseline - 4.7, 5.6, 5.6, stroke=1, fill=0)


def draw_circle_tick(c, x, y, crossed=False):
    """Draw the reference-card waypoint mark: circle+slash or circle+X."""
    c.saveState()
    c.setStrokeColor(INK)
    c.setLineWidth(0.9)
    c.circle(x, y, 6.0, stroke=1, fill=0)
    c.line(x - 4.6, y - 4.6, x + 4.6, y + 4.6)
    if crossed:
        c.line(x - 4.6, y + 4.6, x + 4.6, y - 4.6)
    c.restoreState()


def draw_leader_line(c, x, baseline, width, label, value):
    """Render a one-line checklist leader with a right-locked value."""
    c.setFillColor(INK)
    c.setFont(ARIAL, 7.7)
    label_x = x + 17
    value_width = pdfmetrics.stringWidth(value, ARIAL, 7.7)
    value_x = x + width - value_width - 6
    c.drawString(label_x, baseline, label)
    c.drawString(value_x, baseline, value)
    start = label_x + pdfmetrics.stringWidth(label, ARIAL, 7.7) + 3
    end = value_x - 3
    if end > start:
        c.setStrokeColor(MID)
        c.setLineWidth(0.45)
        dot_x = start
        while dot_x < end:
            c.circle(dot_x, baseline + 2.1, 0.45, stroke=0, fill=1)
            dot_x += 3.0


def measure_items(items, width, compact=False):
    style = SMALL if compact else BODY
    total = 0
    for entry in items:
        kind, text = entry[0], entry[1]
        if kind == "sub":
            _, height = paragraph(text, width - 8, SUBHEAD)
            total += height + 1
        elif kind == "note":
            _, height = paragraph(text, width - 12, NOTE)
            total += height + 1
        elif kind == "center":
            _, height = paragraph(text, width - 8, CENTER)
            total += height + 1
        elif kind == "leader":
            total += 9
        else:
            indent = 13 if kind == "check" else 11
            prefix = "&#8226; " if kind == "bullet" else ""
            _, height = paragraph(prefix + text, width - indent - 5, style)
            total += max(height, 7) + 1
    return total


def draw_box(c, x, top, width, title, items, compact=False, min_height=0, red_outline=False):
    inner_w = width - 10
    height = max(min_height, 17 + measure_items(items, inner_w, compact) + 3)
    bottom = top - height
    c.setStrokeColor(INK)
    c.setLineWidth(0.72)
    c.rect(x, bottom, width, height, stroke=1, fill=0)
    c.setFillColor(INK)
    c.rect(x, top - 15, width, 15, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont(ARIAL_BOLD, 8.0)
    c.drawCentredString(x + width / 2, top - 10.8, title)
    y = top - 19
    style = SMALL if compact else BODY
    for entry in items:
        kind, text = entry[0], entry[1]
        extra = entry[2] if len(entry) > 2 else None
        if kind == "sub":
            y = draw_para(c, text, x + 4, y, inner_w, SUBHEAD) - 3
            continue
        if kind == "note":
            y = draw_para(c, text, x + 6, y, inner_w - 2, NOTE) - 3
            continue
        if kind == "center":
            y = draw_para(c, text, x + 5, y, inner_w, CENTER) - 3
            continue
        if kind in ("circle", "cross"):
            height = paragraph(text, inner_w - 24, style)[1]
            y = draw_para(c, text, x + 5 + 11, y, inner_w - 24, style) - 3
            draw_circle_tick(c, x + width - 15, y + height / 2 - 1, crossed=(kind == "cross"))
            continue
        if kind == "leader":
            draw_checkbox(c, x + 6, y - 0.8)
            draw_leader_line(c, x, y - 2.5, width, text, extra or "")
            y -= 11.5
            continue
        indent = 13 if kind == "check" else 11
        if kind == "check":
            draw_checkbox(c, x + 6, y - 0.8)
        prefix = "&#8226; " if kind == "bullet" else ""
        y = draw_para(c, prefix + text, x + 5 + indent, y, inner_w - indent, style) - 3.5
    if red_outline:
        c.saveState()
        c.setStrokeColor(RED)
        c.setLineWidth(2.2)
        c.setDash(6, 5)
        c.rect(x - 3, bottom - 3, width + 6, height + 6, stroke=1, fill=0)
        c.restoreState()
    return bottom


def draw_reference_title(c):
    c.setFillColor(INK)
    c.setFont(ARIAL_BOLD, 15.5)
    c.drawCentredString(PAGE_W / 2, PAGE_H - 30, "A32F South (Latin) America and WATRS Reference Guide")


def draw_page_title(c):
    c.setFillColor(INK)
    c.setFont(ARIAL_BOLD, 13.5)
    c.drawCentredString(PAGE_W / 2, PAGE_H - 30, "A32F South (Latin) America and WATRS Reference Guide")


def draw_footer(c, page_number):
    c.setFillColor(INK)
    c.setFont(ARIAL_BOLD, 7)
    c.drawCentredString(PAGE_W / 2, 25, f"Page {page_number}")
    style = ParagraphStyle(
        "footer", fontName=ARIAL_BOLD, fontSize=6.7, leading=7.1,
        textColor=INK, alignment=TA_LEFT if page_number == 2 else TA_CENTER,
    )
    item, _ = paragraph("NORTHERN AIRWAYS FLIGHT OPERATIONS<br/>REVISED SEP 2026", 150, style)
    item.drawOn(c, MARGIN if page_number == 2 else PAGE_W - MARGIN - 150, 20)


def page_one(c):
    draw_reference_title(c)
    top = PAGE_H - 52
    left = MARGIN
    right = MARGIN + COL_W + GUTTER
    operations = [
        ("leader", "Flight Plan", "Flt/Date/STA"),
        ("leader", "Flight Plan Designate", "SimBrief / dispatch"),
        ("leader", "TPS", "Flt/Date/STA"),
        ("leader", "Flight Info (Time & Fuel Log)", "Flight # / flight #"),
        ("leader", "Crew List", "Crew list / flight # / date / STA"),
        ("check", "AIREP Form"),
        ("check", "Plotting Chart"),
        ("leader", "Volcanic Ash Info", "VA / all available advisories"),
        ("leader", "Obtain Weather Charts", "Wind Prog FL340 / High Level Sig Prog"),
        ("check", "Check Chart Change Notices and NOTAMs"),
        ("check", "Preflight EFB"),
        ("leader", "Track Message", "Evaluate and crosscheck with flight plan"),
        ("check", "Evaluate Track Message"),
        ("plain", "- Check date/time for validity"),
        ("plain", "- Check remarks"),
        ("plain", "- Compare track waypoints with the body of the flight plan"),
        ("check", "Current crew passports"),
    ]
    y = draw_box(c, left, top, COL_W, "Operations", operations, min_height=260)
    predeparture = [
        ("check", "General Declarations (if required)"),
        ("check", "Customs declarations forms (if required)"),
        ("check", "ETOPS pre-departure check / AML entry, when applicable"),
        ("check", "Water/LAV service ...................................... Verify accomplished"),
        ("check", "Security inspection ..................................... Verify accomplished"),
        ("check", "Review AML for system verification requirements"),
        ("check", "ATC route clearance verification"),
        ("check", "Brief transition altitude, terrain and engine-out procedures"),
        ("note", "WARNING: Do not perform the HF check while the aircraft is being fueled."),
        ("check", "Perform HF 1 and HF 2 radio checks, as installed"),
        ("check", "Complete ACARS Fit for Duty when required"),
    ]
    y = draw_box(c, left, y, COL_W, "Pre-departure at Aircraft", predeparture, min_height=180)
    climb = [
        ("check", "Update winds at 0500Z, 1100Z, 1700Z and 2300Z."),
        ("check", "Perform the navigation-accuracy check."),
        ("check", "Review applicable Jeppesen country pages."),
        ("check", "Evaluate diversion-airport weather and arrival routing."),
        ("check", "Ensure weather radar is ON in IMC or at night."),
    ]
    draw_box(c, left, y, COL_W, "Climb-Cruise", climb, min_height=94)
    communications = [
        ("plain", "<b>Air-to-air</b> .......................................................... 123.45"),
        ("plain", "<b>Caribbean</b> ......................................................... 130.7"),
        ("plain", "<b>WATRS</b> ........................ 129.9 south / 130.7 north"),
        ("sub", "Distress"),
        ("plain", "VHF 121.5  |  HF 2182 / 8364"),
        ("plain", "XPDR 7700 Emergency / 7600 Lost Communications"),
        ("sub", "ATC communications"),
        ("plain", "CAR-A: 2887, 3455, 5550, 6577, 8846, 11396"),
        ("plain", "CAR-B: 5520, 6586, 8918, 11330, 13297, 17907, 21985"),
    ]
    y2 = draw_box(c, right, top, COL_W, "Communications", communications, min_height=139)
    reports = [
        ("check", "Report every compulsory fix when ADS is unavailable."),
        ("plain", "Aircraft ID / position / time / flight level"),
        ("plain", "Next compulsory fix / ETA"),
        ("plain", "Following compulsory fix"),
        ("check", "When the chart meteorological symbol is shown, add temperature, wind and significant weather."),
        ("note", "Use the AIREP form for phraseology and reporting order."),
    ]
    y2 = draw_box(c, right, y2, COL_W, "Position Reports", reports, min_height=135)
    fir = [
        ("check", "Log on CPDLC/ADS 10-25 minutes before New York Oceanic entry."),
        ("plain", "ATC COM &gt; CONNECTION &gt; NOTIFICATION"),
        ("plain", "Enter <b>KZWY</b> [2L], then select <b>NOTIFY*</b> [2R]."),
        ("note", "Successful indication: ACTIVE ATC-KZWY."),
        ("check", "Use JeppFD-Pro Route Info &gt; Communication Procedures for FIR-crossing notification."),
    ]
    draw_box(c, right, y2, COL_W, "Prior to FIR Boundary", fir, min_height=112)
    draw_footer(c, 1)


def page_two(c):
    draw_page_title(c)
    top = PAGE_H - 52
    left = MARGIN
    right = MARGIN + COL_W + GUTTER
    clearance = [
        ("center", "Fly the <u>CLEARANCE</u>, not the flight plan."),
        ("sub", "Accomplish the following clearance check:"),
        ("plain", "<b>PF and PM separately</b> compare the WATRS clearance with the FMS."),
        ("plain", "PM notes differences in route, altitude, Mach or entry-point time."),
        ("plain", "PF compares independently; PM confirms every correction."),
        ("check", "Set assigned Mach and cleared cruise altitude."),
        ("check", "Circle and tick each waypoint against the clearance and flight plan."),
        ("check", "Crosscheck expanded FMS coordinates against flight-plan coordinates."),
        ("check", "Update winds and plot the revised route when rerouted."),
        ("note", "The departure clearance plus ATC-assigned altitude and Mach constitute the WATRS clearance."),
    ]
    y = draw_box(c, left, top, COL_W, "After Receipt of WATRS Clearance", clearance, min_height=250)
    prior = [
        ("sub", "Navigation accuracy check"),
        ("check", "Complete the required check before oceanic entry."),
        ("check", "Verify the FMS ETA to the oceanic entry point."),
        ("check", "Confirm CPDLC/ADS status and complete HF/SELCAL."),
        ("sub", "Approaching oceanic entry"),
        ("check", "Confirm assigned Mach and cleared altitude in the FMS."),
        ("check", "Verify the next leg using circle and tick."),
        ("check", "Review current diversion-airport weather and services."),
        ("check", "Select the desired SLOP offset at the oceanic entry point."),
    ]
    draw_box(c, left, y, COL_W, "Prior to Oceanic Entry Point", prior, min_height=245)
    after = [
        ("check", "Complete HF/SELCAL if not already done."),
        ("check", "Monitor 121.5 and 123.45 as appropriate."),
        ("check", "Retain the last assigned transponder code."),
        ("check", "Select centerline, 1 NM right or 2 NM right only."),
    ]
    y2 = draw_box(c, right, top, COL_W, "After Oceanic Entry Point", after, min_height=92)
    procedures = [
        ("sub", "Strategic lateral offset procedure (SLOP)"),
        ("plain", "1. Enter the offset using NAV/LNAV, not heading select."),
        ("plain", "2. Do not request clearance or advise ATC solely for SLOP."),
        ("plain", "3. Never offset left; return to centerline by oceanic exit."),
        ("sub", "Approaching each waypoint"),
        ("plain", "1. Verify next full waypoint, course and distance against the active clearance."),
        ("plain", "2. Verify expanded coordinates before it becomes active."),
        ("circle", "3. Draw the first diagonal line through the waypoint circle."),
        ("sub", "Waypoint passage"),
        ("plain", "1. Verify autopilot coupling and FMS guidance."),
        ("plain", "2. Confirm the next waypoint becomes active."),
        ("cross", "3. Draw the second line to form an X; record time and fuel."),
        ("plain", "4. Complete an AIREP/transmit a report when required."),
        ("sub", "Midpoint check"),
        ("plain", "Revise the ATC estimate if the next crossing changes by 3 minutes or more. Check fuel quantity, balance and trend."),
    ]
    y2 = draw_box(c, right, y2, COL_W, "Oceanic Procedures", procedures, min_height=310)
    exit_items = [
        ("check", "Confirm the ATC clearance."),
        ("check", "Request desired altitude and Mach."),
        ("check", "Confirm SLOP offset is zero."),
        ("check", "Complete any redispatch response."),
    ]
    draw_box(c, right, y2, COL_W, "Track Exit", exit_items, min_height=94)
    draw_footer(c, 2)


def page_three(c):
    draw_page_title(c)
    top = PAGE_H - 52
    left = MARGIN
    right = MARGIN + COL_W + GUTTER
    radio = [
        ("note", "New York Radio is an ARINC relay, not the controlling ATC facility."),
        ("plain", "1. When directed, check in on 129.9 southbound or 130.7 northbound."),
        ("plain", "2. Include requested Mach, altitude and estimate for the WATRS entry point."),
        ("plain", "3. Copy assigned HF frequencies and complete SELCAL."),
        ("sub", "Emergency"),
        ("plain", "MAYDAY - grave and imminent danger"),
        ("plain", "PAN-PAN - urgency"),
        ("plain", "VHF 121.5  |  HF 2182 / 8364  |  XPDR 7700 / 7600"),
    ]
    y = draw_box(c, left, top, COL_W, "New York Radio Quick Reference", radio, min_height=165)
    restrictions = [
        ("sub", "Non-ETOPS"),
        ("plain", "On L462 between 25N and 26N, do not accept a reroute or deviate east of the airway except under emergency authority."),
        ("sub", "A32F except A321E and A321H"),
        ("plain", "Do not plan or accept a reroute on L461, or on L458/L459 between 24N and 26N."),
    ]
    y = draw_box(c, left, y, COL_W, "East Coast Route Restrictions", restrictions, min_height=120)
    slop = [
        ("plain", "SLOP is standard throughout the region and mitigates collision risk and wake turbulence."),
        ("plain", "1. Fly centerline, 1 NM right or 2 NM right only."),
        ("plain", "2. Base the selection on TCAS traffic when useful."),
        ("plain", "3. Use NAV/LNAV, not heading select."),
        ("plain", "4. Do not request ATC clearance or advise ATC."),
        ("plain", "5. Return to centerline by oceanic exit."),
    ]
    draw_box(c, left, y, COL_W, "Strategic Lateral Offset Procedure (SLOP)", slop, min_height=235)
    departing = [
        ("plain", "If immediate action is not required, request an amended ATC clearance. Otherwise:"),
        ("plain", "1. Turn at least 30 degrees left or right to intercept a parallel track 5 NM from the assigned route."),
        ("plain", "2. Maintain flight level if able; minimize climb or descent rate."),
        ("plain", "3. Once established, descend below FL290 and use an altitude 500 feet different from normal levels, or climb/descend 500 feet."),
        ("note", "CAUTION: Altimetry error may reduce actual separation and trigger a TCAS RA."),
        ("plain", "4. Turn exterior lights on and advise aircraft on 121.5/123.45."),
        ("plain", "5. Advise ATC by CPDLC, SATCOM or 121.5 using MAYDAY or PAN-PAN as appropriate."),
    ]
    y2 = draw_box(c, right, top, COL_W, "Departing Route - Contingencies", departing, min_height=265)
    weather = [
        ("plain", "1. Request a weather-deviation clearance from ATC."),
        ("plain", "2. If clearance is denied or communications cannot be established:"),
        ("plain", "a. 5 NM or less - remain at assigned flight level."),
        ("plain", "b. More than 5 NM - turn north and descend 300 feet, or turn south and climb 300 feet."),
        ("center", "CLIMB OR DESCENT IS MANDATORY BEYOND 5 NM"),
        ("plain", "3. Be back at the assigned flight level by 5 NM from route centerline."),
        ("plain", "4. Turn exterior lights on, maintain a traffic watch and keep ATC advised."),
    ]
    draw_box(c, right, y2, COL_W, "Weather Deviation Procedures", weather, min_height=245)
    draw_footer(c, 3)


def build():
    TMP.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(TMP), pagesize=letter, pageCompression=1)
    c.setTitle("Northern Airways WATRS Reference Guide")
    c.setAuthor("Northern Airways Flight Operations")
    for draw in (page_one, page_two, page_three):
        draw(c)
        c.showPage()
    c.save()
    writer = PdfWriter()
    for page in PdfReader(str(TMP)).pages:
        writer.add_page(page)
    for page in PdfReader(str(AIREP)).pages:
        writer.add_page(page)
    writer.add_metadata({
        "/Title": "A32F South America & WATRS Reference Guide",
        "/Author": "Northern Airways Flight Operations",
        "/Subject": "Simulator WATRS operating reference",
    })
    with OUTPUT.open("wb") as stream:
        writer.write(stream)


if __name__ == "__main__":
    build()
