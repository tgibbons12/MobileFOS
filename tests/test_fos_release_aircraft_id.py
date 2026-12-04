"""An empty aircraft identifier must not turn an FOS release into an error PDF."""

from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from pypdf import PdfReader

import release_engine


FIXTURE = Path(__file__).parent / "fixtures" / "northjet.xml"


class FOSAircraftIdentityTests(unittest.TestCase):
    def test_empty_aircraft_identifiers_render_header_and_companion(self):
        fos = release_engine.load_format("fos")
        for fin, reg, expected in (("", "N100NJ", "N/A/N100NJ"),
                                   ("123", "", "123/N/A"),
                                   ("123", "N100NJ", "123/N100NJ")):
            with self.subTest(fin=fin, registration=reg):
                root = ET.parse(FIXTURE).getroot()
                aircraft = root.find("aircraft")
                ET.SubElement(aircraft, "fin").text = fin
                aircraft.find("reg").text = reg
                ET.SubElement(root.find("general"), "icao_airline").text = "TST"
                ET.SubElement(root.find("origin"), "iata_code").text = "BNA"
                ET.SubElement(root.find("destination"), "iata_code").text = "CXO"
                with patch.object(fos.subprocess, "run"):
                    release, companion, _ = release_engine.generate_release_pdfs(
                        "test", ofp_format="fos", ofp_xml=ET.tostring(root, encoding="unicode")
                    )
                first_page = PdfReader(BytesIO(release)).pages[0].extract_text()
                self.assertIn(expected, first_page)
                self.assertIn("MIN T/O FUEL", first_page)
                self.assertIsNotNone(companion)

    def test_renderer_error_does_not_create_release_or_companion(self):
        fos = release_engine.load_format("fos")
        error = "Error generating flight plan: test failure"
        with patch.object(fos, "parse_simbrief_data_to_howgozit_with_ofp",
                          return_value=(error, {}, [], False, [])), patch.object(fos, "save_as_pdf") as save:
            with self.assertRaisesRegex(RuntimeError, error):
                release_engine.generate_release_pdfs("test", ofp_format="fos", ofp_xml="<OFP/>")
        save.assert_not_called()
