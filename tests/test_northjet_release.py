"""Local renderer data isolation, pagination and studio integration."""
import base64
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'release-builder'))
import northjet

class NorthJetTests(unittest.TestCase):
    def render(self,data):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'preview.pdf'
            northjet.save_as_pdf(str(path),json.dumps(data))
            return PdfReader(io.BytesIO(path.read_bytes()))

    def test_demo_sections_and_missing_limits(self):
        data=json.loads(northjet.compose((ROOT/'release-builder/northjet-demo.xml').read_text()))
        self.assertEqual(data['fuel_loaded'],'5000')
        self.assertEqual(data['minimum_takeoff_fuel'],'4200')
        self.assertEqual(data['cg'],'')
        self.assertEqual(data['max_tow'],'')
        pdf=self.render(data)
        self.assertEqual(len(pdf.pages),3)
        self.assertIn('CREW and PAYLOAD',pdf.pages[0].extract_text())
        self.assertIn('FUEL REQUIREMENT',pdf.pages[1].extract_text())
        self.assertIn('NAVIGATION LOG',pdf.pages[2].extract_text())
        self.assertIn('01:50',pdf.pages[2].extract_text())
        for page in pdf.pages:
            self.assertIn('NOT AN OPERATIONAL RELEASE',page.extract_text())
        self.assertIn('North Jet',pdf.metadata.title)

    def test_long_navlog_and_markup_are_preserved(self):
        data=json.loads(northjet.compose('<OFP/>'))
        data['route']='<b>literal</b> & '+'LONGROUTE '*90
        data['navlog']=[{'ident':f'FIX{i:03d}'} for i in range(160)]
        pdf=self.render(data)
        text='\n'.join(p.extract_text() for p in pdf.pages)
        self.assertIn('<b>literal</b>',text)
        self.assertIn('FIX159',text)
        self.assertGreater(len(pdf.pages),5)
        self.assertGreater(text.count('Leg NM'),2)
        self.assertNotIn('N100NJ',text)

    def test_preview_flag_required(self):
        with self.assertRaises(ValueError):self.render({'preview':False})

    def test_worker_xml_and_source_roundtrip(self):
        def run(payload):
            r=subprocess.run([sys.executable,str(ROOT/'release-builder/native_worker.py')],input=json.dumps(payload),capture_output=True,text=True,timeout=30)
            self.assertEqual(r.returncode,0,r.stdout)
            return json.loads(r.stdout)
        first=run({'format':'northjet','xml':'<OFP><aircraft><reg>N222XX</reg></aircraft></OFP>'})
        self.assertIn('N222XX',json.loads(first['source'])['registration'])
        second=run({'format':'northjet','source':first['source']})
        text='\n'.join(p.extract_text() for p in PdfReader(io.BytesIO(base64.b64decode(second['pdf']))).pages)
        self.assertIn('N222XX',text)
        self.assertNotIn('N100NJ',text)
        self.assertIn('local layout preview',second['notice'])

if __name__=='__main__':unittest.main()
