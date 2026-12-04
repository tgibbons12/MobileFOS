"""Redispatch changes operational estimates while preserving schedule clocks."""
from unittest.mock import patch
import unittest
import test_mot_ffd as fixture

server = fixture.server


class DispatchSchedule(unittest.TestCase):
    def setUp(self):
        fixture.FirstFFD.setUp(self)
        with server.app.app_context():
            row = server.db.session.get(server.Leg, self.ids[1, 0])
            row.data = {**row.data, 'pairing_sched_out': '09:00',
                        'pairing_sched_in': '11:00', 'sched_in': '11:00',
                        'est_out': '09:00', 'est_in': '11:00'}
            server.db.session.commit()

    def test_simbrief_round_trip_preserves_schedule_and_uses_new_estimates(self):
        fields = dict(flight_number='101', origin='KSFO', destination='KLAX',
                      sched_out='12:00', sched_in='14:00', est_out='12:05', est_in='14:05')
        with patch.object(server.simbrief_ofp, 'fetch_ofp_leg_fields', return_value=fields):
            response = self.client.post('/generate', json={
                'simbrief_user': 'test', 'carry_gates_from': self.ids[1, 0]})
        self.assertEqual(response.status_code, 200)
        with server.app.app_context():
            data = server.db.session.get(server.Leg, response.json['id']).data
            self.assertEqual((data['sched_out'], data['sched_in']), ('09:00', '11:00'))
            self.assertEqual((data['est_out'], data['est_in']), ('12:05', '14:05'))
            self.assertEqual(data['pairing_sched_out'], '09:00')

    def test_ofp_without_estimates_uses_dispatch_schedule_as_estimate(self):
        record = dict(sched_out='12:00', sched_in='14:00')
        server._keep_published_schedule(record, dict(sched_out='09:00', sched_in='11:00'))
        self.assertEqual(record, dict(sched_out='09:00', sched_in='11:00',
                                      est_out='12:00', est_in='14:00'))

    def test_confirming_date_slip_keeps_published_schedule(self):
        with server.app.app_context():
            row = server.db.session.get(server.Leg, self.ids[1, 0])
            row.data = {**row.data, 'pending_date_slip': {
                'new_sched_out': '12:00', 'new_sched_in': '14:00'}}
            server.db.session.commit()
        response = self.client.post('/fos/%s/resolve-date-slip' % self.ids[1, 0],
                                    json={'action': 'confirm'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['pairing_sched_out'], '09:00')
        self.assertEqual(response.json['pairing_sched_in'], '11:00')


if __name__ == '__main__':
    unittest.main()
