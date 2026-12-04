"""Structured export must track rendered speeds and preserve source values."""
import json
import unittest
import xml.etree.ElementTree as ET
from takeoff_payload import collecting, capture
from test_tps_requested_fixes import RequestedTpsFixTests


class TakeoffPayloadTests(unittest.TestCase):
    def test_actual_renderer_export(self):
        packet = {}
        with collecting(packet):
            text, _ = RequestedTpsFixTests().render()
        self.assertEqual(packet['tps_text'], text)
        self.assertEqual(packet['source'], 'CCI TPS')
        self.assertTrue(packet['runways'])
        for row in packet['runways']:
            for key, speed in row['speeds'].items():
                if speed is not None:
                    self.assertEqual(str(speed), row['tps_values'][key])
        json.dumps(packet, allow_nan=False)

    def test_original_simbrief_and_invalid_rows(self):
        packet = {}
        root = ET.fromstring('<OFP><tlr><takeoff><runway><v1>131</v1></runway><runway><v1>132</v1></runway></takeoff></tlr></OFP>')
        with collecting(packet):
            capture(dict(xml_root=root, runway_rows=[dict(rwy='01', v1='XXX', vr='136', v2='141', rwy_message='WEIGHT LIMIT')]))
        self.assertFalse(packet['runways'][0]['valid'])
        self.assertIsNone(packet['runways'][0]['speeds']['v1'])
        self.assertEqual(packet['runways'][0]['invalid_reason'], 'WEIGHT LIMIT')
        self.assertEqual(len(packet['simbrief']['takeoff']['runway']), 2)
        self.assertEqual(packet['simbrief']['takeoff']['runway'][0]['v1'], '131')
        other = {}
        with collecting(other):
            pass
        capture(dict(xml_root=root))
        self.assertEqual(other, {})


class CollectionScopeTests(unittest.TestCase):
    def test_release_wrapper_and_exception_cleanup(self):
        from unittest.mock import patch
        import release_engine
        out = {}
        def generate(*args, **kwargs):
            capture({'runway_rows': [], 'output': 'rendered'})
            return (b'pdf', None, 'release.pdf')
        with patch.object(release_engine, '_generate_release_pdfs', side_effect=generate):
            result = release_engine.generate_release_pdfs('test', takeoff_output=out)
        self.assertEqual(result[0], b'pdf')
        self.assertEqual(out['tps_text'], 'rendered')
        with self.assertRaises(RuntimeError):
            with collecting(out):
                raise RuntimeError('failed generation')
        before = dict(out)
        capture({'output': 'other flight'})
        self.assertEqual(out, before)
