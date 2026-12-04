"""Offline published-clock precedence and release schedule isolation."""
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from release_schedule import published_timing, using_schedule, local_clock

ROW = ('Domestic', '320/D', '321E', '3200', '3201', 'PHL', 'PDX', 'PDX', 'PHL',
       '1031', '1329', '0558', '1419', '2226', '0507', 'NAC')


def fixture(flight='3200', orig='PHL', dest='PDX'):
    return ET.fromstring(f'''<OFP>
      <general><icao_airline>NAC</icao_airline><flight_number>{flight}</flight_number></general>
      <origin><iata_code>{orig}</iata_code><icao_code>K{orig}</icao_code></origin>
      <destination><iata_code>{dest}</iata_code><icao_code>K{dest}</icao_code></destination>
      <times><sched_out>6000</sched_out><sched_in>27900</sched_in><sched_block>21900</sched_block>
      <sched_time_enroute>20100</sched_time_enroute><est_out>6000</est_out><est_in>27060</est_in>
      <taxi_out>1200</taxi_out><taxi_in>600</taxi_in>
      <orig_timezone>-4</orig_timezone><dest_timezone>-7</dest_timezone></times>
    </OFP>''')


class ReleaseScheduleTests(unittest.TestCase):
    def setUp(self):
        self.rows = patch('release_schedule.schedule_rows', return_value=(ROW,))
        self.rows.start()
        self.addCleanup(self.rows.stop)

    def test_master_schedule_replaces_simbrief_block_and_clocks_only(self):
        root = fixture()
        before = ET.tostring(root)
        result = published_timing(root)
        self.assertEqual(result, dict(out=14*3600+31*60, into=20*3600+29*60,
                                     block=358*60, air=328*60, source='master schedule'))
        self.assertEqual(ET.tostring(root), before)

    def test_pairing_wins_and_midnight_crossing_is_positive(self):
        with using_schedule(dict(pairing_sched_out='21:40', pairing_sched_in='00:45')):
            result = published_timing(fixture())
        self.assertEqual(result['source'], 'pairing')
        self.assertEqual(result['block'], 365*60)

    def test_reverse_flight_uses_reverse_clocks_and_block(self):
        root = fixture('3201', 'PDX', 'PHL')
        root.find('times/orig_timezone').text = '-7'
        root.find('times/dest_timezone').text = '-4'
        result = published_timing(root)
        self.assertEqual((result['out'], result['into'], result['block']),
                         (21*3600+19*60, 2*3600+26*60, 307*60))

    def test_timetable_block_is_separate_from_arrival(self):
        row = list(ROW); row[11] = '0600'
        with patch('release_schedule.schedule_rows', return_value=(row,)):
            result = published_timing(fixture())
        self.assertEqual(result['block'], 21600)
        self.assertEqual(result['into'], 20*3600+29*60)

    def test_unknown_route_keeps_simbrief(self):
        result = published_timing(fixture('9999'))
        self.assertEqual(result['source'], 'SimBrief')
        self.assertEqual(result['block'], 21900)

    def test_ambiguous_schedule_does_not_guess(self):
        row = list(ROW); row[9] = '1131'
        with patch('release_schedule.schedule_rows', return_value=(ROW, row)):
            self.assertEqual(published_timing(fixture())['source'], 'SimBrief')

    def test_airline_mismatch_does_not_borrow_schedule(self):
        root = fixture(); root.find('general/icao_airline').text = 'OTHER'
        self.assertEqual(published_timing(root)['source'], 'SimBrief')

    def test_missing_offsets_keeps_simbrief(self):
        root = fixture(); root.find('times').remove(root.find('times/orig_timezone'))
        self.assertEqual(published_timing(root)['source'], 'SimBrief')

    def test_half_hour_offsets_and_stored_schedule_fallback(self):
        root = fixture('9999')
        root.find('times/orig_timezone').text = '5.5'
        root.find('times/dest_timezone').text = '5.5'
        with using_schedule(dict(sched_out='10:00', sched_in='12:00')):
            result = published_timing(root)
        self.assertEqual(result['out'], 4*3600+30*60)
        self.assertEqual(result['block'], 7200)

    def test_printed_local_clock_keeps_fractional_offset_and_rollover(self):
        self.assertEqual(local_clock('0430Z', '5.5'), '1000')
        self.assertEqual(local_clock('2345', '5.5'), '0515')

    def test_missing_master_still_uses_pairing(self):
        with patch('release_schedule.schedule_rows', side_effect=FileNotFoundError), \
                using_schedule(dict(pairing_sched_out='10:31', pairing_sched_in='13:29')):
            self.assertEqual(published_timing(fixture())['block'], 358*60)

    def test_generator_context_restores_after_failure(self):
        import release_engine
        def fail(*args, **kwargs):
            self.assertEqual(published_timing(fixture())['source'], 'pairing')
            raise RuntimeError('fixture failure')
        with patch.object(release_engine, '_generate_release_pdfs', side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, 'fixture failure'):
                release_engine.generate_release_pdfs('fixture', schedule=dict(
                    pairing_sched_out='10:31', pairing_sched_in='13:29'))
        self.assertEqual(published_timing(fixture())['source'], 'master schedule')

    def test_fi_sked_block_has_no_fabricated_extra_minute(self):
        from fos_pages import build_fi_page
        text = build_fi_page(fixture())
        row = next(line for line in text.splitlines() if line.startswith('SKDBLK'))
        self.assertIn('TOTAL  5.58', row)
        self.assertIn('1431', text)
        self.assertIn('2029', text)

    def test_reference_fi_uses_plan_times_fuel_and_unknown_actuals(self):
        from fos_pages import build_fi_page
        root = fixture('3936', 'ORF', 'ORD')
        for path, value in {'times/sched_block':8520, 'times/sched_time_enroute':6660,
                            'times/taxi_out':840, 'times/taxi_in':1020,
                            'times/est_time_enroute':6420, 'times/est_block':8280}.items():
            node = root.find(path)
            if node is None:
                parent, tag = path.split('/')
                node = ET.SubElement(root.find(parent), tag)
            node.text = str(value)
        ET.SubElement(root, 'fuel').append(ET.fromstring('<plan_landing>7000</plan_landing>'))
        text = build_fi_page(root)
        self.assertIn('SKDBLK - TXO  14--AIR  1.51--TXI  17----------TOTAL  2.22', text)
        self.assertIn('FLIPLN - TXO  14--AIR  1.47--TXI  17----------TOTAL  2.18', text)
        self.assertIn('7000 ----', text)
        self.assertIn('ACTUAL - TXO  ----', text)
        self.assertNotIn('PAX BOARDED', text)

    def test_fi_actuals_require_recorded_chronological_events(self):
        from fos_pages import build_fi_page
        events = dict(out='2024-09-25T18:27:00Z', off='2024-09-25T18:39:00Z',
                      on='2024-09-25T20:26:00Z', **{'in':'2024-09-25T20:36:00Z'})
        with using_schedule(dict(actual_times=events)):
            text = build_fi_page(fixture())
        self.assertIn('ACTUAL - TXO  12--AIR  1.47--TXI  10----------TOTAL  2.09', text)
        with using_schedule(dict(actual_times=dict(out=events['out']))):
            self.assertIn('ACTUAL - TXO  ----', build_fi_page(fixture()))


if __name__ == '__main__':
    unittest.main()
