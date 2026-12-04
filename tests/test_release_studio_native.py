"""Exercise original renderers through the standalone worker; never import CCI."""
import base64
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from pypdf import PdfReader

ROOT=Path(__file__).resolve().parents[1]
WORKER=ROOT/'release-builder/native_worker.py'

def run_worker(payload):
    result=subprocess.run([sys.executable,str(WORKER)],input=json.dumps(payload),text=True,capture_output=True,cwd=ROOT,timeout=60)
    return json.loads(result.stdout)

class NativeRendererTests(unittest.TestCase):
    def test_all_original_pdf_engines_preserve_fixed_width_source(self):
        for fmt in ['masterlog','jetplan','fos','hawaiian']:
            with self.subTest(format=fmt):
                source='ORIGINAL FORMAT TEST\nFUEL       TIME      DIST\n001200     01:45     00310\n[PAGEBREAK]\nSECOND PAGE'
                data=run_worker({'format':fmt,'source':source})
                self.assertNotIn('error',data)
                pdf=PdfReader(io.BytesIO(base64.b64decode(data['pdf'])))
                self.assertEqual(len(pdf.pages),2)
                self.assertIn('ORIGINAL FORMAT TEST',pdf.pages[0].extract_text())
                self.assertIn('SECOND PAGE',pdf.pages[1].extract_text())
                self.assertEqual(data['source'],source)

    def test_reusable_rules_compose_again_for_each_new_flight(self):
        for flight in ['123','456']:
            xml=f'<OFP><params><time_generated>1791939755</time_generated></params><general><icao_airline>NAC</icao_airline><flight_number>{flight}</flight_number></general><origin><icao_code>KLAX</icao_code></origin><destination><icao_code>PHLI</icao_code></destination></OFP>'
            data=run_worker({'format':'hawaiian','xml':xml,'replacements':[{'find':'RAMP FUEL','replace':'RAMP LOAD'}]})
            self.assertNotIn('error',data)
            self.assertIn('NAC0'+flight,data['source'])
            self.assertIn('RAMP LOAD',data['source'])
            self.assertNotIn('RAMP FUEL',data['source'])

    def test_invalid_formats_and_xml_fail_cleanly(self):
        for payload in [{'format':'../server'}, {'format':'fos','xml':'<bad/>'}, {'format':'fos','xml':'<!DOCTYPE OFP><OFP/>'}]:
            self.assertIn('error',run_worker(payload))

if __name__=='__main__':unittest.main()
