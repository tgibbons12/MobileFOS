"""A failed cabin document must not suppress a valid release FMC snapshot."""
import ast
import base64
from datetime import datetime, timezone
from pathlib import Path
import types
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET


class ReleaseFMCIsolation(unittest.TestCase):
    def test_cabin_failure_keeps_release_identity_and_fmc(self):
        source = ast.parse((Path(__file__).resolve().parents[1] / 'server.py').read_text())
        generate = next(node for node in source.body if isinstance(node, ast.FunctionDef)
                        and node.name == 'generate_release')
        block = next(node for node in ast.walk(generate) if isinstance(node, ast.Try)
                     and any(isinstance(child, ast.Constant) and child.value == 'Aircraft release identity unavailable: %s'
                             for handler in node.handlers for child in ast.walk(handler)))
        stamp = int(datetime(2026,11,10,tzinfo=timezone.utc).timestamp())
        xml = f"""<OFP>
          <params><time_generated>123</time_generated><request_id>r1</request_id><units>lbs</units></params>
          <general><flight_number>12</flight_number><release>2</release><route>DCT TEST</route></general>
          <origin><icao_code>KJFK</icao_code></origin><destination><icao_code>KBOS</icao_code></destination>
          <times><sched_out>{stamp}</sched_out></times><fetch><userid>1234</userid></fetch>
          <weights><cargo>1000</cargo><pax_count>80</pax_count><pax_weight>180</pax_weight><est_zfw>100000</est_zfw></weights>
          <fuel><plan_ramp>10000</plan_ramp></fuel><aircraft><icaocode>E75L</icaocode></aircraft>
        </OFP>"""
        packet = {'ofp_time_generated':'123'}
        logger = Mock()
        frame = dict(payload=packet, loadplan_kwargs={'ofp_xml':xml}, ET=ET,
                     record={'flight_number':'12','origin':'KJFK','destination':'KBOS','dep_date':'2026-11-10'},
                     _airport_icao=lambda code:code, datetime=datetime, timezone=timezone,
                     _fleet_operator_code=lambda record:'EMY', base64=base64, LOG=logger, takeoff_output=None,
                     _fleet_type_icao=lambda code:code, _cabin_zone_allowed=Mock(return_value=True))
        # Run the actual release-cache snapshot block with a broken cabin renderer.
        cabin = types.ModuleType('cabin_zone_report')
        cabin.build_cabin_zone_report = Mock(side_effect=RuntimeError('missing cabin asset'))
        with patch.dict('sys.modules', {'cabin_zone_report':cabin}):
            exec(compile(ast.Module(body=[block],type_ignores=[]),'<release snapshot>','exec'),frame)
        self.assertEqual(packet['aircraft_release']['revision'],'2')
        self.assertEqual(packet['fmc_uplink']['route']['text'],'DCT TEST')
        self.assertNotIn('cabin_zone_pdf_b64',packet)
        self.assertEqual(packet['release_aircraft_icao'], 'E75L')
        cabin.build_cabin_zone_report.assert_called_once()
        logger.warning.assert_called_once_with('Cabin report unavailable: %s','RuntimeError')
