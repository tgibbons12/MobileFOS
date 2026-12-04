"""Semantic contracts for release-editor metadata; no external XML required."""
import importlib.util
from pathlib import Path
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('catalog_release_xml', SCRIPTS / 'catalog_release_xml.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class CatalogSemanticsTests(unittest.TestCase):
    def nodes(self, body):
        return {n['path']: n for n in module.catalog(('<OFP>' + body + '</OFP>').encode())['nodes']}

    def test_distinct_airport_aircraft_and_fuel_etops_meanings(self):
        n = self.nodes('<origin><icao_code>KLAX</icao_code></origin><aircraft><icao_code>A339</icao_code></aircraft><general><is_etops>1</is_etops></general><fuel><etops>0</etops></fuel>')
        self.assertIn('airport', n['/OFP/origin/icao_code']['label'])
        self.assertIn('aircraft', n['/OFP/aircraft/icao_code']['label'])
        self.assertEqual(n['/OFP/general/is_etops']['semantic_type'], 'boolean')
        self.assertEqual(n['/OFP/fuel/etops']['semantic_type'], 'mass')
        self.assertEqual(n['/OFP/fuel/etops']['unit_source'], '/OFP/params/units')

    def test_duration_timestamp_and_nested_record_context(self):
        n = self.nodes('<etops><equal_time_point><elapsed_time>90000</elapsed_time><div_airport><icao_code>KSFO</icao_code></div_airport><div_airport><icao_code>PHTO</icao_code></div_airport></equal_time_point></etops><times><sched_out>1791939755</sched_out></times>')
        self.assertEqual(n['/OFP/times/sched_out']['semantic_type'], 'timestamp')
        duration = n['/OFP/etops/equal_time_point/elapsed_time']
        self.assertEqual(duration['unit'], 's')
        self.assertIn('Do not wrap at 24 hours', duration['format_policy'])
        self.assertIn('/OFP/etops/equal_time_point/div_airport', n['/OFP/etops/equal_time_point/div_airport/icao_code']['collection_contexts'])

    def test_empty_unknown_markup_and_identifier_preservation(self):
        n = self.nodes('<takeoff_altn/><params><sequence_id>001</sequence_id></params><text><plan_html>&lt;script&gt;bad&lt;/script&gt;</plan_html></text>')
        self.assertEqual(n['/OFP/takeoff_altn']['semantic_status'], 'needs_confirmation')
        self.assertEqual(n['/OFP/params/sequence_id']['display_formats'], ['raw'])
        self.assertEqual(n['/OFP/text/plan_html']['semantic_type'], 'untrusted_markup')
        self.assertNotIn('bad', str(n))
        for node in n.values():
            self.assertFalse(node['editor']['source_editable'])


if __name__ == '__main__':
    unittest.main()
