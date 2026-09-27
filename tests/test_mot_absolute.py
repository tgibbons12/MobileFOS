"""MOT counts back from a dated FFD deadline, with explicit station zones."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import test_mot_ffd as fixture
server = fixture.server


class AbsoluteMOT(unittest.TestCase):
    def test_mia_aus_mex_1607_eastern(self):
        day = dict(duty_day=1, report='1130', report_hbt='1030', duty='9.00',
                   ffd_started_at='2026-09-25T20:07:00Z', legs=[
            dict(origin='MIA',destination='AUS',dep_local='1230',arr_local='1439'),
            dict(origin='AUS',destination='MEX',dep_local='1509',arr_local='1624'),
            dict(origin='MEX',destination='AUS',dep_local='1715',arr_local='2028')])
        groups = {(1,0):[SimpleNamespace(data={'completed_flight':{'out':'2026-09-25T20:20:00Z','in':'2026-09-25T23:12:00Z'}})],
                  (1,1):[SimpleNamespace(data={'est_out':'18:50','est_in':'19:56'})]}
        with patch.object(server,'_seq_pack_meta',return_value={'base':'AUS'}):
            final = server._signed_mot_details({},day,2,groups)
            middle = server._signed_mot_details({},day,1,groups)
            self.assertEqual(final['fdp_deadline'],'2026-09-26T08:07:00+00:00')
            self.assertEqual(final['remaining_minutes'],133)
            self.assertEqual(final['mot_display'],'23:54 CST · Sep 25 / 05:54Z')
            self.assertEqual(middle['mot_display'],'22:18 CDT · Sep 25 / 03:18Z')
            self.assertIn('16:07 EDT',final['duty_start_display'])
            day['duty'] = '20.00'
            self.assertEqual(server._signed_mot_details({},day,2,groups)['mot_display'],final['mot_display'])


if __name__ == '__main__':
    unittest.main()
