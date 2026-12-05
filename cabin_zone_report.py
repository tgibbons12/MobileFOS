"""Planned cabin report from the same validated OFP as the CCI release."""
import io
import math
import random
from loadplan_payload import cargo_split, identity_from_ofp
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.utils import ImageReader
from fos_pages import AIRLINE_NAME, build_context

LOGOS = Path(__file__).resolve().parent / 'assets' / 'operator-logos'


def cabin_counts(root):
    # SimBrief pax_count already includes children; never add them again.
    total = int(root.findtext('weights/pax_count'))
    if total < 0:
        raise ValueError('Invalid cabin passenger counts')
    # No seat manifest is supplied: use a deterministic, explicitly planned split.
    zones = [total // 3 + (i < total % 3) for i in range(3)]
    flight_key = tuple(root.findtext(path) for path in (
        'general/icao_airline', 'general/flight_number', 'origin/icao_code',
        'destination/icao_code', 'times/sched_out',
    ))
    child_rng = random.Random(repr(('cabin-children-v1', flight_key)))
    children = [child_rng.randint(0, count // 10) for count in zones]
    return total, children, zones



def baggage_counts(root):
    """Stable simulated bags; total weight follows the closeout ±3% policy."""
    raw = root.findtext('weights/cargo')
    if raw is None:
        return None
    cargo = float(raw)
    if not math.isfinite(cargo) or cargo < 0:
        raise ValueError('Invalid cargo weight')
    if (root.findtext('params/units') or '').lower() in ('kg', 'kgs'):
        cargo *= 2.20462262
    identity = identity_from_ofp(root)
    planned = cargo_split(cargo, identity)
    # Same random sequence and rounding as loadplan_payload.build_load_packet.
    rng = random.Random(identity + ':closeout-variation-v1')
    rng.randint(-3, 3)
    total = max(0, int(round(planned['cargo_lbs'] * rng.uniform(.97, 1.03))))
    ratio = planned['forward_lbs'] / planned['cargo_lbs'] if planned['cargo_lbs'] else .5
    forward = int(round(total * ratio))
    weights = [forward, total - forward]
    # Counts vary between flights; never reroll when a report is reopened.
    bags_rng = random.Random(identity + ':cabin-bag-count-v1')
    counts = [max(1, int(round(weight / bags_rng.uniform(25, 40)))) if weight else 0
              for weight in weights]
    return counts, weights


def build_cabin_zone_report(root, operator=''):
    if (operator or root.findtext('general/icao_airline') or '').strip().upper() == 'PFT':
        return build_pioneer_zone_report(root)
    total, children, zones = cabin_counts(root)
    if 'CabinPen' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('CabinPen', str(LOGOS.parent / 'fonts' / 'caveat' / 'Caveat.ttf')))

    def pen(c, x, y, value, right=False):
        c.saveState()
        c.setFillColorRGB(0.06, 0.19, 0.65)
        c.setFont('CabinPen', 24)
        c.translate(x, y)
        c.rotate(-1.5 if int(y) % 2 else 1)
        (c.drawRightString if right else c.drawString)(0, 0, str(value))
        c.restoreState()
    ctx = build_context(root)
    operator = (operator or ctx['airline']).strip().upper()
    operator = {'DC': 'EMY', 'YC': 'RBD'}.get(operator, operator)
    output = io.BytesIO()
    c = canvas.Canvas(output, pagesize=(396, 612))
    # Keep the supplied form intact, fit proportionally to half-letter.
    scale = 396 / 612
    c.translate(0, (612 - 792 * scale) / 2)
    c.scale(scale, scale)
    c.setTitle('Cabin Zone Report')
    # Preserve the supplied form pixel-for-pixel; only entries and logo are overlaid.
    c.drawImage(ImageReader(str(LOGOS.parent / 'forms' / 'cabin-zone-original.png')),
                0, 0, width=612, height=792, mask='auto')
    logo = LOGOS / (operator + '.png') if operator in ('EMY', 'RBD') else None
    if logo and logo.is_file():
        c.drawImage(ImageReader(str(logo)), 365, 680, width=180, height=56,
                    preserveAspectRatio=True, anchor='c', mask='auto')
    else:
        c.setFont('Helvetica-Bold', 12)
        c.drawRightString(545, 714, AIRLINE_NAME.get(operator, operator) or 'OPERATOR')
    pen(c, 110, 652, ctx['flt_disp'])
    pen(c, 375, 652, ctx['dest'])
    # The original form has separate ADULTS and CHILDREN columns.
    # Their sum is the inclusive passenger total, never total + children.
    adults = [count - child for count, child in zip(zones, children)]
    for y, adult, child in zip((524, 441, 358), adults, children):
        pen(c, 132, y, adult)
        pen(c, 455, y, child)
    pen(c, 132, 302, sum(adults))
    pen(c, 455, 302, sum(children))
    pen(c, 275, 248, root.findtext('weights/infant_count') or '—')
    baggage = baggage_counts(root)
    for i, y in enumerate((128, 88)):
        count, weight = (baggage[0][i], baggage[1][i]) if baggage else ('—', '—')
        pen(c, 278, y, count)
        pen(c, 450, y, weight)
    c.save()
    return output.getvalue()


# --- Pioneer (PFT) manual aircraft zone report, form PFT-117 -------------------
# Seat rows per zone on the form's blanks, by Airbus narrowbody variant.
PIONEER_ZONES = {
    "A320": ((1, 10, 60), (11, 21, 66), (22, 31, 60)),
    "A321": ((1, 12, 72), (13, 25, 78), (26, 38, 78)),
}


def _pioneer_variant(root):
    t = (root.findtext('aircraft/icaocode') or '').upper().replace('-', '')
    return "A321" if t.startswith(("A321", "A21")) else "A320"


def pioneer_zone_counts(root):
    """Passengers per zone, in proportion to the zone's seats; children as cabin_counts."""
    total, children, _ = cabin_counts(root)
    seats = [z[2] for z in PIONEER_ZONES[_pioneer_variant(root)]]
    raw = [total * s / sum(seats) for s in seats]
    zones = [int(r) for r in raw]
    for i in sorted(range(3), key=lambda i: raw[i] - zones[i], reverse=True)[:total - sum(zones)]:
        zones[i] += 1
    children = [min(c, z) for c, z in zip(children, zones)]
    return total, children, zones


def build_pioneer_zone_report(root):
    """The PFT-117 manual zone report filled in by hand from the planned load."""
    from datetime import datetime, timezone
    if 'CabinPen' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('CabinPen', str(LOGOS.parent / 'fonts' / 'caveat' / 'Caveat.ttf')))
    ctx = build_context(root)
    variant = _pioneer_variant(root)
    total, children, zones = pioneer_zone_counts(root)
    adults = [z - ch for z, ch in zip(zones, children)]
    try:
        infants = int(float(root.findtext('weights/infant_count') or 0))
    except ValueError:
        infants = 0
    try:
        day = datetime.fromtimestamp(int(root.findtext('times/sched_out')), tz=timezone.utc).strftime('%m/%d/%y')
    except (TypeError, ValueError):
        day = ''
    rng = random.Random(repr(('pioneer-gsa-v1', ctx['flt'], ctx['orig'], day)))
    gsa = f"{rng.choice('ABCDEFGHJKLMNPRSTW')}. {rng.choice(['Ortiz', 'Nguyen', 'Patel', 'Brooks', 'Kim', 'Rivera', 'Hale', 'Moreno'])} / {rng.randint(10000, 99999)}"

    output = io.BytesIO()
    c = canvas.Canvas(output, pagesize=(612, 792))
    c.setTitle('Passenger Load Manifest')
    c.drawImage(ImageReader(str(LOGOS.parent / 'forms' / 'pioneer-zone-report.jpg')), 0, 0, width=612, height=792)
    # Form coordinates: the scan is letter size, so 1 pt = 1 pt; y measured from the top.
    Y = lambda top: 792 - top

    def pen(x, top, value, size=20, centre=False):
        c.saveState()
        c.setFillColorRGB(0.06, 0.19, 0.65)
        c.setFont('CabinPen', size)
        c.translate(x, Y(top))
        c.rotate(-1.2 if int(top) % 2 else 0.8)
        (c.drawCentredString if centre else c.drawString)(0, 0, str(value))
        c.restoreState()

    pen(140, 125, gsa, 18)
    pen(365, 125, day, 18)
    pen(122, 149, f"{ctx['iata_al'] or 'PF'} {ctx['flt_disp']}", 18)
    pen(385, 149, f"{ctx['orig']}-{ctx['dest']}", 18)
    line = 0 if variant == "A320" else 1
    for z, (first, last, seats) in enumerate(PIONEER_ZONES[variant]):
        top = (230, 304, 378)[z] + line * 17
        pen(170, top, first, 16, True)
        pen(198, top, last, 16, True)
        pen(232, top, seats, 16, True)
    cols = (319, 386, 456, 524)                       # ADULT, CHILD, TTL, INFANT
    for z, top in enumerate((243, 317, 391)):
        pen(cols[0], top, adults[z], centre=True)
        pen(cols[1], top, children[z], centre=True)
        pen(cols[2], top, zones[z], centre=True)
        pen(cols[3], top, infants if z == 0 else 0, centre=True)
    pen(cols[0], 438, 0, centre=True)                 # zone UK: jumpseats
    pen(cols[2], 438, 0, centre=True)
    pen(cols[0], 461, sum(adults), centre=True)
    pen(cols[1], 461, sum(children), centre=True)
    pen(cols[2], 461, total, centre=True)
    pen(cols[3], 461, infants, centre=True)
    pen(cols[2], 493, total, 26, True)
    pen(130, 537, 0, 18)
    c.save()
    return output.getvalue()
