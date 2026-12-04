"""Exercise North Jet through the same headless API as AA, FOS and JetPlan."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pypdf import PdfReader
import release_engine
import MASTERLOG_NorthJet as northjet

ROOT=Path(__file__).resolve().parents[1]

class NorthJetGeneratorTests(unittest.TestCase):
    def test_main_engine_full_packet_and_companion(self):
        self.assertEqual(release_engine.OFP_FORMATS['northjet'],'MASTERLOG_NorthJet')
        self.assertEqual(release_engine.format_status()['northjet']['label'],'North Jet')
        xml=(ROOT/'tests/fixtures/northjet.xml').read_text()
        old_fetch=northjet._base.fetch_simbrief_data
        old_save=northjet._base.save_as_pdf
        with patch.object(northjet._base.subprocess,'run'), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rls,wb,name=release_engine.generate_release_pdfs('local-test',ofp_format='northjet',ofp_xml=xml)
        pdf=PdfReader(io.BytesIO(rls))
        self.assertTrue(name.endswith('-RLS.pdf'))
        self.assertIn('Flight Release',pdf.pages[0].extract_text())
        self.assertIn('N100NJ',pdf.pages[0].extract_text())
        self.assertIn('WEIGHT & BALANCE DETAIL',pdf.pages[1].extract_text())
        text='\n'.join(p.extract_text() for p in pdf.pages)
        self.assertIn('NAVIGATION LOG',text)
        self.assertIn('FORECAST WINDS AND TEMP SUMMARY',text)
        self.assertIn('SYNTHETIC METAR',text)
        self.assertNotIn('ERRC',text)
        self.assertNotIn('AGENT DEREK',text)
        self.assertNotIn('LOCAL LAYOUT PREVIEW',text)
        self.assertTrue(wb)
        self.assertEqual(len(PdfReader(io.BytesIO(wb)).pages),2)
        self.assertIn('TAKEOFF & LANDING REPORT',PdfReader(io.BytesIO(wb)).pages[0].extract_text())
        self.assertIs(northjet._base.fetch_simbrief_data,old_fetch)
        self.assertIs(northjet._base.save_as_pdf,old_save)
        self.assertIs(northjet.fetch_simbrief_data,old_fetch)

    def test_engine_fetch_restores_after_failure(self):
        original = northjet.fetch_simbrief_data
        with patch.object(northjet, 'build_supporting_text', side_effect=RuntimeError('injected failure')):
            with self.assertRaisesRegex(RuntimeError, 'injected failure'):
                release_engine.generate_release_pdfs('test',ofp_format='northjet',ofp_xml='<OFP/>')
        self.assertIs(northjet.fetch_simbrief_data,original)

    def test_minimal_source_and_filename_safety(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(northjet,'fetch_simbrief_data',return_value='<OFP><general><flight_number>../../unsafe</flight_number></general></OFP>'), contextlib.redirect_stdout(io.StringIO()):
            northjet.generate_enhanced_howgozit('test',output_path=str(Path(tmp)/'placeholder.pdf'))
            self.assertEqual(len(list(Path(tmp).glob('*-RLS.pdf'))),1)
            self.assertEqual(len(list(Path(tmp).glob('*-TLR.pdf'))),1)
            self.assertTrue(all(p.parent==Path(tmp) for p in Path(tmp).iterdir()))

    def test_reference_navlog_fields_and_repeating_headers(self):
        import json
        data=json.loads(northjet.compose('<OFP/>'))
        data['ete_seconds']='7200'
        data['navlog']=[{'ident':f'FIX{i:03d}', 'pos_lat':'35.5', 'pos_long':'-87.25', 'frequency':'113.20', 'distance':'10', 'time_leg':'600', 'time_total':'1800', 'fuel_totalused':'419', 'fuel_plan_onboard':'4916','mora':'3200'} for i in range(80)]
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'nav.pdf';northjet.save_as_pdf(str(path),json.dumps(data))
            pdf=PdfReader(str(path));text='\n'.join(p.extract_text() for p in pdf.pages)
        for value in ['NAVIGATION LOG','FIR/FREQ','FIX079','N35300 W087150','000419','004916','00:10','00:30','01:30','MORA   3200 FT']:self.assertIn(value,text)
        self.assertGreater(text.count('FIR/FREQ'),2)

    def test_portrait_briefing_preserves_source_notams_and_atis(self):
        import json
        xml="""<OFP><origin><icao_code>KAAA</icao_code><metar>SOURCE METAR</metar><taf>SOURCE TAF</taf><atis><message>SOURCE ATIS</message></atis><notam><notam_id>A01</notam_id><date_effective>2026-01-01</date_effective><date_expire>PERM</date_expire><notam_schedule>DAILY 0100-0200</notam_schedule><notam_text>RWY 01 CLOSED &amp; &lt;LITERAL&gt;</notam_text></notam></origin><notams><notamdrec><icao_id>KAAA</icao_id><notam_id>A02</notam_id><notam_text>ILS OUT OF SERVICE</notam_text></notamdrec><notamdrec><icao_id>KZZZ</icao_id><notam_id>A03</notam_id><notam_text>OTHER TEXT</notam_text></notamdrec></notams><weather><sigmets><sigmet><fir>KZZZ</fir><id>01</id><hazard>TEST</hazard><text>SOURCE SIGMET</text></sigmet></sigmets></weather></OFP>"""
        data=json.loads(northjet.compose(xml))
        self.assertEqual(sum(len(s['notams']) for s in data['briefing']),3)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'briefing.pdf';northjet.save_briefing_pdf(str(path),data)
            pdf=PdfReader(str(path));text='\n'.join(p.extract_text() for p in pdf.pages)
            self.assertTrue(all(float(p.mediabox.height)>float(p.mediabox.width) for p in pdf.pages))
            fonts=pdf.pages[0]['/Resources']['/Font'].get_object()
            self.assertTrue(any(font.get_object().get('/BaseFont')=='/Helvetica' for font in fonts.values()))
        for value in ['WEATHER and NOTAMs','--- RUNWAY ---','--- NAV ---','--- MISC ---','A01','A02','A03','SOURCE METAR','SOURCE TAF','SOURCE ATIS','SOURCE SIGMET','2026-01-01','PERM','DAILY 0100-0200','<LITERAL>']:self.assertIn(value,text)
        self.assertNotIn('=====',text)

    def test_complete_tlr_retains_every_runway_field(self):
        import json
        root=__import__('xml.etree.ElementTree',fromlist=['ElementTree'])
        xml="""<OFP><params><units>lbs</units></params><tlr><takeoff><conditions><airport_icao>KAAA</airport_icao><planned_runway>02</planned_runway><planned_weight>16640</planned_weight></conditions><runway><identifier>01</identifier><speeds_v1>101</speeds_v1><max_weight>18551</max_weight><limit_code>A</limit_code><flex_temperature/><vendor_extension>EXTRA_FIELD_RETAINED</vendor_extension></runway><runway><identifier>02</identifier><speeds_v1>104</speeds_v1><distance_reject>3062</distance_reject><limit_obstacle>OBSTACLE_SOURCE_VALUE</limit_obstacle></runway></takeoff><landing><conditions><airport_icao>KBBB</airport_icao><planned_weight>14545</planned_weight></conditions><distance_dry><weight>14550</weight><actual_distance>2592</actual_distance></distance_dry><distance_wet><weight>14550</weight><factored_distance>4350</factored_distance></distance_wet><runway><identifier>14</identifier><length_lda>7501</length_lda><max_weight_wet>17272</max_weight_wet></runway></landing></tlr></OFP>"""
        data=json.loads(northjet.compose(xml))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'full.pdf';northjet.save_tlr_pdf(str(path),data,include_all_data=True)
            pdf=PdfReader(str(path));text='\n'.join(page.extract_text() for page in pdf.pages)
        for node in root.fromstring(xml).findall('.//tlr//*'):
            if not list(node):
                self.assertIn(node.tag,text)
                if node.text:self.assertIn(''.join(node.text.split()),''.join(text.split()))
        self.assertGreater(len(pdf.pages),2)
        self.assertIn('14545',text);self.assertIn('14550',text)
        self.assertIn('EXTRA_FIELD_RETAINED',text)

    def test_phenom_cg_target_and_source_override(self):
        import json
        base='<OFP><aircraft><icaocode>E55P</icaocode></aircraft>{}</OFP>'
        data=json.loads(northjet.compose(base.format('')))
        self.assertEqual(data['cg'],'25.0')
        self.assertEqual(data['cg_basis'],'selected_simulator_target')
        self.assertEqual(data['cg_forward'],'')
        self.assertEqual(data['cg_aft'],'')
        data=json.loads(northjet.compose(base.format('<northjet><cg>27.2</cg></northjet>')))
        self.assertEqual(data['cg'],'27.2')
        self.assertNotIn('cg_basis',data)

    def test_bow_oew_independent_and_fallback(self):
        import json
        for weights,oew,bow in [('<oew>12125</oew>','12125','12125'),('<bow>12000</bow>','12000','12000'),('<oew>11000</oew><bow>12000</bow>','11000','12000')]:
            data=json.loads(northjet.compose('<OFP><weights>'+weights+'</weights></OFP>'))
            self.assertEqual(data['oew'],oew)
            self.assertEqual(data['bow'],bow)

    def test_jetplan_source_columns_and_ladder(self):
        import json
        xml='<OFP><aircraft><icaocode>E55P</icaocode></aircraft><fuel><enroute_burn>1350</enroute_burn></fuel><navlog><fix><ident>TEST</ident><mach>0.65</mach><fuel_leg>123</fuel_leg><ind_airspeed>225</ind_airspeed></fix></navlog></OFP>'
        data=json.loads(northjet.compose(xml))
        self.assertEqual(data['navlog'][0]['fuel_leg'],'123')
        self.assertEqual(data['navlog'][0]['mach'],'0.65')
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'release.pdf';northjet.save_as_pdf(str(path),json.dumps(data))
            text='\n'.join(p.extract_text() for p in PdfReader(path).pages)
        for value in ['BRAKE RLS','RAMP FUEL','CONTNGNCY','SCORE','IAS','.65','123']:
            self.assertIn(value,text)

    def test_phenom_column_navlog_long_identifiers_and_pagination(self):
        import json
        data=json.loads(northjet.compose('<OFP><aircraft><icaocode>E55P</icaocode></aircraft><times><sched_off>1793448000</sched_off></times></OFP>'))
        data['navlog']=[{'ident':f'LONGFIX{i:03d}','pos_lat':'35.5','pos_long':'-87.25','ind_airspeed':'225','true_airspeed':'400','groundspeed':'380','heading_mag':'245','distance':'42','time_leg':'600','time_total':str(i*600),'fuel_plan_onboard':'2500','mora':'3200','via_airway':'LONGAIRWAY'} for i in range(40)]
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'nav.pdf';northjet.save_as_pdf(str(path),json.dumps(data))
            pdf=PdfReader(str(path));text='\n'.join(p.extract_text() for p in pdf.pages)
        compact=''.join(text.split())
        self.assertIn('LONGFIX039',compact)
        self.assertIn('LONGAIRWAY',compact)
        self.assertIn('IAS',text);self.assertIn('SCORE',text);self.assertIn('TIME/FUEL',text)
        self.assertGreater(text.count('NAVIGATION LOG'),1)
        self.assertNotIn('Source station arms',text)
        self.assertNotIn('simulator_target',text)

if __name__=='__main__':unittest.main()
