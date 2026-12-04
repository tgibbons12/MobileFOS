"""Repaired pairing retains original prefix flight records without copying events."""
from tests.test_simbrief_disruption_date import server
import copy
import unittest
from flask_login import login_user

class DisruptionOOOI(unittest.TestCase):
    def test_retained_prefix_and_mot_use_actual_block(self):
        with server.app.test_request_context('/'):
            user=server.User(username='repair_oooi',password_hash='test-only');server.db.session.add(user);server.db.session.flush();login_user(user)
            first=dict(flight_number='101',origin='PHL',destination='PLS',dep_local='1000',arr_local='1300')
            second=dict(flight_number='102',origin='PLS',destination='PHL',dep_local='1400',arr_local='1700')
            original=dict(seq='500',start_date='2026-10-29',duty_days=[dict(duty_day=1,report='0900',legs=[first,second])])
            repaired=copy.deepcopy(original);repaired['seq']='500*'
            repaired['duty_days'][0]['legs'][1]=dict(second,flight_number='999')
            pack=server.PbsImport(user_id=user.id,meta={'base':'PHL'},sequences=[original,repaired]);server.db.session.add(pack)
            events=dict(out='2026-10-29T14:00:00+00:00',off='2026-10-29T14:10:00+00:00',on='2026-10-29T15:50:00+00:00',**{'in':'2026-10-29T16:00:00+00:00'})
            data=dict(first,seq='500',pbs_duty_day=1,dep_date='10/29/26',actual_times=events,completed_flight=events,ffd_first_signed_at='2026-10-29T13:00:00+00:00',fit_for_duty=True)
            row=server.Leg(user_id=user.id,flight_number='101',dep_date='10/29/26',data=data)
            replacement=server.Leg(user_id=user.id,flight_number='102',data=dict(second,seq='500',pbs_duty_day=1))
            server.db.session.add_all([row,replacement]);server.db.session.commit()
            before=copy.deepcopy(row.data)
            groups=server._mot_rows_for_sequence(repaired)
            self.assertEqual(groups[(1,0)][0].id,row.id)
            self.assertNotIn((1,1),groups)
            self.assertEqual(server._find('101','10/29/26','PHL','PLS','500*',1).id,row.id)
            self.assertEqual(server._day_ffd_start(repaired['duty_days'][0],[row]).isoformat(),'2026-10-29T13:00:00+00:00')
            details=server._signed_mot_details(repaired,repaired['duty_days'][0],1,groups)
            self.assertEqual(details['planned_block_minutes'],300) # 120 recorded + 180 planned
            # Regeneration returns the same record, preserving every event.
            result=server._store_leg(dict(first,seq='500*',pbs_duty_day=1,dep_date='10/29/26'))
            self.assertEqual(result['id'],row.id)
            self.assertEqual(row.data['actual_times'],events)
            self.assertEqual(row.data['completed_flight'],events)
            self.assertEqual(row.data['seq'],'500')
            # A later matching route after the first changed flight cannot inherit events.
            other=copy.deepcopy(repaired);other['duty_days'][0]['legs'][0]['flight_number']='777'
            other['duty_days'][0]['legs'][1]=second
            self.assertFalse(server._sequence_keeps_row(other,replacement))
            outsider=server.Leg(user_id=user.id,flight_number='101',data=dict(before,seq='600'))
            self.assertFalse(server._sequence_keeps_row(repaired,outsider))

if __name__=='__main__':unittest.main()
