"""Reference release geometry, column fidelity and repeated document labels."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import xml.etree.ElementTree as ET

from pypdf import PdfReader
import release_engine

M = release_engine.MASTERLOG


def fixture(count=2):
    root = ET.fromstring('''<OFP><params><time_generated>1727284800</time_generated></params>
      <general><icao_airline>ENY</icao_airline><flight_number>3936</flight_number></general>
      <origin><icao_code>KORF</icao_code></origin><destination><icao_code>KORD</icao_code></destination>
      <aircraft><reg>N772MR</reg></aircraft><times><sched_out>1727289300</sched_out></times>
      <navlog/></OFP>''')
    for index in range(count):
        fix = ET.SubElement(root.find('navlog'), 'fix')
        fields = dict(name='BOTTOM OF STEP DESCENT' if index == 0 else f'FIX {index}', ident='SD' if index == 0 else str(index),
                      pos_lat='39.5', pos_long='-81.9', mach='.698', groundspeed='402',
                      distance='13', time_leg='120', time_total='37260', fuel_leg='100',
                      fuel_totalused='12300', altitude_feet='28000', true_airspeed='382',
                      wind_dir='213', wind_spd='60', wind_component='-12', heading_mag='296',
                      mora='2800', tropopause_feet='40000')
        for key, value in fields.items():
            ET.SubElement(fix, key).text = value
    return root



class StepClimbTests(unittest.TestCase):
    def plan(self, steps="KORF/0330/FIX1/0350"):
        root = fixture(5)
        ET.SubElement(root.find("general"), "stepclimb_string").text = steps
        for i, f in enumerate(root.findall("navlog/fix")):
            for tag, value in dict(name=f"FIX{i}", ident=f"FIX{i}", altitude_feet=33000 if i < 2 else 35000,
                                   pos_lat=40, pos_long=-80+i, distance=40, time_leg=240,
                                   time_total=i*240, fuel_leg=400, fuel_totalused=i*400).items():
                f.find(tag).text = str(value)
        return root

    def test_split_and_preserve_original(self):
        root = self.plan()
        original = ET.tostring(root)
        rows = M._flightkeys_step_climbs(root)
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[1].findtext("ident"), "SC")
        self.assertEqual(rows[2].findtext("name"), "TOP OF STEP CLIMB")
        self.assertEqual(float(rows[2].findtext("pos_long")), -78.5)
        self.assertEqual(float(rows[2].findtext("time_total")), 360)
        self.assertEqual(float(rows[2].findtext("fuel_totalused")), 600)
        for key in ("distance", "time_leg", "fuel_leg"):
            self.assertEqual(sum(float(f.findtext(key)) for f in rows[2:4]),
                             float(root.findall("navlog/fix")[2].findtext(key)))
        self.assertEqual(ET.tostring(root), original)
        self.assertIn("TOP OF STEP CLIMB", M.write_navigation_log(root, {}, "1835"))

    def test_cross_fix_and_dateline(self):
        root = self.plan()
        fixes = root.findall("navlog/fix")
        fixes[2].find("time_leg").text = "60"
        fixes[2].find("pos_long").text = "179"
        fixes[3].find("pos_long").text = "-179"
        rows = M._flightkeys_step_climbs(root)
        self.assertEqual(rows[2].findtext("altitude_feet"), "34000")
        self.assertEqual(float(rows[3].findtext("time_leg")), 60)
        self.assertEqual(float(rows[3].findtext("pos_long")), 179.5)

    def test_adjacent_climbs_and_exact_boundary(self):
        root = self.plan("KORF/33000/FIX1/37000/FIX2/39000")
        rows = M._flightkeys_step_climbs(root)
        self.assertEqual([f.findtext("name") for f in rows[1:5]],
                         ["FIX1", "TOP OF STEP CLIMB", "FIX2", "TOP OF STEP CLIMB"])
        self.assertEqual(rows[3].findtext("ident"), "SC")
        self.assertEqual(float(rows[3].findtext("time_leg")), 0)

    def test_no_duplicate_or_unsupported_climbs(self):
        for steps in ("", "KORF/330/FIX1/310", "KORF/330/MISSING/350", "KORF/330/FIX4/350"):
            root = self.plan(steps)
            self.assertEqual(M._flightkeys_step_climbs(root), root.findall("navlog/fix"))
        for key, value in (("name", "TOP OF STEP CLIMB"), ("time_leg", ""), ("pos_lat", "")):
            root = self.plan()
            root.findall("navlog/fix")[2].find(key).text = value
            self.assertEqual(M._flightkeys_step_climbs(root), root.findall("navlog/fix"))


class ReferenceLayoutTests(unittest.TestCase):
    def test_step_points_and_navaids_wrap_within_their_rows(self):
        import pdfplumber
        from reportlab.pdfgen import canvas
        cases = [('BOTTOM OF STEP DESCENT', 'SD'), ('TOP OF STEP CLIMB', 'SC'),
                 ('DRYER (CLEVELAND)', 'DJB'), ('POTTSTOWN', 'PTW'),
                 ('TOP OF DESCENT', 'TOD'), ('A LONG FIX NAME WITHOUT AN IDENTIFIER', '')]
        root = fixture(len(cases))
        for fix, (name, ident) in zip(root.findall('navlog/fix'), cases):
            fix.find('name').text = name
            fix.find('ident').text = ident
        buf = io.BytesIO(); c = canvas.Canvas(buf)
        M._draw_navlog_table(c, M.write_navigation_log(root, {}, '1835').splitlines(),
                             'Courier', font_size=9)
        c.save()
        with pdfplumber.open(buf) as pdf:
            self.assertEqual(len(pdf.pages), 1)
            page = pdf.pages[0]
            frame = max((r for r in page.rects if r['width'] > 400), key=lambda r:r['height'])
            self.assertAlmostEqual(frame['height'], 9 * 2.1 * (1.8 + len(cases) * 2) + 24, places=2)
            names = page.crop((80, 60, 156, page.height)).extract_text()
            self.assertIn('BOTTOM OF\nSTEP DESCENT', names)
            self.assertIn('TOP OF\nSTEP CLIMB', names)
            self.assertIn('DRYER\n(CLEVELAND)\nDJB', names)
            self.assertIn('POTTSTOWN\nPTW', names)
            self.assertNotIn('\nSD\n', names)
            self.assertNotIn('\nSC\n', names)
            self.assertIn('TOP OF DESCENT\nTOD', names)
            self.assertIn('A LONG FIX\nNAME WITHOUT\nAN IDENTIFIER', names)

    def test_navlog_preserves_missing_course_long_name_and_ten_hour_time(self):
        text = M.write_navigation_log(fixture(), {}, '1835')
        first = json.loads(next(s[7:-1] for s in text.splitlines() if s.startswith('[NAV_A:')))
        second = json.loads(next(s[7:-1] for s in text.splitlines() if s.startswith('[NAV_B:')))
        self.assertEqual(first[0], 'BOTTOM OF STEP DESCENT')
        self.assertEqual(first[4:7], ['', '698', '402'])
        self.assertEqual(second[9], '1021')
        self.assertEqual(second[10], '0123')

    def test_continuation_pages_are_counted_and_metadata_does_not_print(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'navlog.pdf'
            content = '[PAGE_HEADER_L1:PAGE {PAGE} RELEASE]\nFRONT\n[NAVLOG_START]\n'
            content += M.write_navigation_log(fixture(45), {}, '1835') + '[NAVLOG_END]\n[PAGEBREAK]\nAFTER NAVLOG'
            with patch.object(M, 'ask_font_selection', return_value='1'):
                M.save_as_pdf(str(path), content)
            pages = PdfReader(path).pages
            self.assertGreaterEqual(len(pages), 4)
            for p in pages:
                self.assertNotIn('[NAV_A:', p.extract_text())
            self.assertIn(f'PAGE {len(pages)} RELEASE', pages[-1].extract_text())

    def test_notam_identity_page_total_and_a4_geometry(self):
        from reportlab.pdfgen import canvas
        buffer = io.BytesIO()
        c = canvas.Canvas(buffer)
        count = M._draw_notam_section(c, 'PLAIN COMPANY NOTICE\n', 'Courier',
                                     page_ident='ENY3936 / KORF - KORD / 2024-09-25 / N772MR',
                                     page_stamp='2024-Sep-25 20:56')
        c.save()
        p = PdfReader(buffer).pages[0]
        self.assertAlmostEqual(float(p.mediabox.width), 841.8898, places=2)
        self.assertIn('ENY3936 / KORF - KORD', p.extract_text())
        self.assertIn('Page 1 of', p.extract_text())
        self.assertEqual(count, 1)

    def test_map_has_flight_identity_and_reference_aspect(self):
        root = fixture()
        root.append(ET.fromstring('<images><map><name>Route map</name><link>https://example.invalid/map.png</link></map></images>'))
        images = M.write_forecast_winds(root)[2]
        self.assertIn('ROUTECHART - ENY3936 / KORF - KORD / 2024-09-25 / N772MR', images)
        from PIL import Image
        data = io.BytesIO(); Image.new('RGB', (1000, 600), 'white').save(data, format='PNG')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'map.pdf'
            response = SimpleNamespace(content=data.getvalue(), raise_for_status=lambda:None)
            with patch.object(M.requests, 'get', return_value=response), patch.object(M, 'ask_font_selection', return_value='1'):
                M.save_as_pdf(str(path), images)
            p = PdfReader(path).pages[0]
            self.assertAlmostEqual(float(p.mediabox.width), 841.8898, places=2)
            self.assertIn('N772MR', p.extract_text())

    def test_long_notice_continues_without_losing_text_or_page_identity(self):
        from reportlab.pdfgen import canvas
        buf = io.BytesIO(); c = canvas.Canvas(buf)
        notice = 'KORF ORF A0900/24 2024-Sep-25 00:00 - UFN\nCREATED:2024-Sep-24 12:00\n'
        notice += '\n'.join(f'NOTICE LINE {i:04d} MUST BE RETAINED' for i in range(180))
        M._draw_notam_section(c, notice, 'Courier', page_ident='ENY3936 / KORF - KORD')
        c.save(); pages = PdfReader(buf).pages
        self.assertGreater(len(pages), 1)
        text = '\n'.join(p.extract_text() for p in pages)
        self.assertIn('NOTICE LINE 0179 MUST BE RETAINED', text)
        self.assertNotIn('[...]', text)
        for page in pages:
            self.assertIn('ENY3936 / KORF - KORD', page.extract_text())


class OceanicLayoutTests(unittest.TestCase):
    def test_display_names(self):
        self.assertEqual(M._fky_label_lines("44N050W", "SC"), ["N44W050", "4450N SC"])
        self.assertEqual(M._fky_label_lines("4530N04000W", "4530N04000W"), ["N4530W04000", "H4540"])
        self.assertEqual(M._fky_label_lines("JOSEP TARRADELLAS/EL PRAT", "LEBL"), ["EL PRAT", "LEBL"])
        self.assertEqual(M._fky_label_lines("4545N04000W", "4545N04000W"), ["4545N04000W"])

    def test_inbound_orv_continuation_and_packet_index(self):
        root = fixture(19)
        ET.SubElement(root.find("general"), "fir_enroute").text = "EGGX"
        for i, fix in enumerate(root.findall("navlog/fix")):
            fix.find("ident").text = fix.find("name").text = "4630N02000W" if i == 1 else f"FIX{i}"
            ET.SubElement(fix, "fir").text = "EGGX"
            ET.SubElement(fix, "track_true").text = "108"
            ET.SubElement(fix, "track_mag").text = "112"
            ET.SubElement(fix, "wind_data")
        winds = M.write_forecast_winds(root)[0]
        self.assertIn("H4620    ---/------", winds)
        content = ("[INDEX_ROW:END|5]\n[PAGEBREAK]\n[PAGE_HEADER_L1:PAGE {PAGE}  RELEASE 1.1]\nSTART"
                   + M.write_oceanic_section(root) + "[PAGEBREAK]\n[INDEX_ENTRY:END]\nEND")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "packet.pdf"
            M.save_as_pdf(str(path), content)
            pdf = PdfReader(path)
            pages = [p.extract_text() for p in pdf.pages]
            self.assertEqual(len(pages), 5)
            self.assertEqual(M.LAST_INDEX_ENTRIES, [("END", 5)])
            target = pdf.pages[0]["/Annots"][0].get_object()["/Dest"][0]
            self.assertEqual(target.idnum, pdf.pages[4].indirect_reference.idnum)
            for number, page in enumerate(pages[1:], 1):
                self.assertIn(f"PAGE {number}  RELEASE 1.1", page)
            self.assertIn("H4620", pages[2])
            self.assertIn("--- --- --- ----", " ".join(pages[2].split()))
            self.assertIn("FIX18 N39300 W081540 108 112 296 0013", " ".join(pages[3].split()))


if __name__ == '__main__':
    unittest.main()
