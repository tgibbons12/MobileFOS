import io
import unittest
import xml.etree.ElementTree as ET
from pypdf import PdfReader
from cabin_zone_report import cabin_counts, baggage_counts, build_cabin_zone_report


class CabinZoneTests(unittest.TestCase):
    def root(self, total):
        return ET.fromstring(f'<OFP><weights><pax_count>{total}</pax_count></weights></OFP>')

    def test_zone_conservation_and_child_cap(self):
        for pax in range(401):
            total, children, zones = cabin_counts(self.root(pax))
            self.assertEqual(sum(zones), total)
            for count, child in zip(zones, children):
                self.assertLessEqual(child, count * .1)
                self.assertGreaterEqual(child, 0)
            self.assertEqual((total, children, zones), cabin_counts(self.root(pax)))

    def test_child_counts_vary_across_flights_and_zones(self):
        splits = set()
        for flight in range(100, 120):
            root = self.root(76)
            ET.SubElement(ET.SubElement(root, 'general'), 'flight_number').text = str(flight)
            _, children, _ = cabin_counts(root)
            splits.add(tuple(children))
        self.assertGreater(len(splits), 1)
        self.assertTrue(any(len(set(split)) > 1 for split in splits))

    def test_operator_logos_and_totals(self):
        for operator in ('EMY', 'RBD', 'DC', 'YC', 'NAC'):
            pdf = build_cabin_zone_report(self.root(76), operator)
            page = PdfReader(io.BytesIO(pdf)).pages[0]
            text = page.extract_text()
            self.assertEqual(tuple(float(v) for v in page.mediabox), (0, 0, 396, 612))
            total, children, _ = cabin_counts(self.root(76))
            self.assertEqual(text.split()[-7:-5], [str(total - sum(children)), str(sum(children))])
            self.assertEqual(len(page.images), 1 if operator == 'NAC' else 2)

    def test_negative_rejected(self):
        with self.assertRaises(ValueError):
            cabin_counts(self.root(-1))

    def test_baggage_matches_closeout_and_conserves_mass(self):
        from loadplan_payload import build_load_packet, identity_from_ofp
        for units, factor in [('lbs', 1), ('kg', 2.20462262)]:
            for cargo in (0, 1, 500, 1750, 3000):
                root = self.root(76)
                ET.SubElement(root, 'times').append(ET.fromstring('<sched_out>1794000000</sched_out>'))
                ET.SubElement(root, 'params').append(ET.fromstring(f'<units>{units}</units>'))
                ET.SubElement(root.find('weights'), 'cargo').text = str(cargo)
                counts, weights = baggage_counts(root)
                packet = build_load_packet(identity_from_ofp(root), cargo * factor, 76, 200, 70000)
                self.assertEqual(weights, [packet['actual']['forward_lbs'], packet['actual']['aft_lbs']])
                self.assertEqual(sum(weights), packet['actual']['cargo_lbs'])
                self.assertEqual((counts, weights), baggage_counts(root))
                self.assertTrue(all(n >= 0 for n in counts))
